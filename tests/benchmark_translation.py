"""Offline speech benchmark for the built app. Run after Download Essentials.

Use the same Mac and installed voices for comparisons. Timings use the last audible
input sample as zero. They exclude the receiving phone's network and playback delay.
"""
import argparse
import array
import json
import os
import random
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

APP = Path(__file__).resolve().parents[1] / "build/InplaceTranslation.app"
# Check key facts, not exact wording. Print the result as well for human review.
CASES = {
    "en": [
        ("What is the capital of France?", ["法国", "首都", "什么|哪|[?？]"]),
        ("Who are you?", ["你|您", "谁"]),
        ("Can you tell me a joke?", ["笑话", "吗|能否|[?？]"]),
        ("Please open the window.", ["开", "窗"]),
        ("The train leaves at nine thirty.", ["火车|列车", "出发|开车|发车|开出",
                                           r"(?<![\d十])(?:九点半|9[:：]30|九点三十|9点(半|30))(?!\d)"]),
        ("Can we move the meeting to Friday?", ["会", "周五|星期五|礼拜五", "吗|能否|[?？]"]),
        ("Do not turn off the power.", ["不|别|勿|禁止", "关|切断", "电"]),
        ("The battery weighs forty five grams.", ["电池", r"(?<![\d百])(?:45|四十五)\s*克"]),
        ("We will launch the new product in September.", ["九月|9月", "新产品", "推出|发布|上市"]),
    ],
    "zh": [
        ("法国的首都在哪里？", ["france|french", "capital", r"\b(where|what)\b", r"\?"]),
        ("你是谁？", [r"\bwho\b", r"\byou\b", r"\?"]),
        ("你能给我讲个笑话吗？", [r"\bjoke\b", r"\?"]),
        ("请把窗户打开。", ["open", "window"]),
        ("下一班火车将在十分钟后到站。", ["train", "arriv|due", r"\b(ten|10)[ -]minutes?\b"]),
        ("我们可以把会议改到星期五吗？", ["meeting", "friday", "[?？]"]),
        ("请不要关闭电源。", [r"\bnot\b|n['’]t\b|\bnever\b", "off|disconnect|cut", "power|electricity"]),
        ("这块电池重四十五克。", ["battery", r"\b(45|forty[ -]five)\s*grams?\b"]),
        ("我们计划在九月推出新产品。", ["september", "new product", "launch|release|introduce"]),
    ],
}


def speech(lang, text, *, noisy=False):
    voice = {"en": "Samantha", "zh": "Tingting"}[lang]
    subprocess.run(["say", "-v", voice, "-o", "fixture.aiff", text], check=True)
    raw = subprocess.check_output([os.environ["TEST_FFMPEG"], "-loglevel", "error", "-i", "fixture.aiff",
                                   "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"])
    samples = array.array("h", raw)
    last = max(i for i, sample in enumerate(samples) if abs(sample) >= 128)
    samples = samples[:last + 1]
    if noisy:
        # Add seeded white noise at 15 dB SNR, using the clean file to set the
        # speech boundary. This is a repeatable stressor, not a room recording.
        rng = random.Random(text)
        rms = (sum(x * x for x in samples) / len(samples)) ** .5
        sigma = rms / 10 ** (15 / 20)
        for i, x in enumerate(samples):
            samples[i] = min(32767, max(-32768, round(x + rng.gauss(0, sigma))))
    return samples.tobytes()


class Input:
    def __init__(self, callback, blocksize, **kwargs):
        self.callback, self.blocksize = callback, blocksize

    def start(self):
        pass

    def close(self):
        pass

    def feed(self, raw, complete):
        size = 2 * self.blocksize
        start = time.monotonic()
        end = start + len(raw) / (2 * bridge.RATE)
        for offset in range(0, len(raw) + 10 * bridge.RATE * 2, size):
            due = start + (offset + size) / (2 * bridge.RATE)
            time.sleep(max(0, due - time.monotonic()))
            self.callback(raw[offset:offset + size].ljust(size, b"\0"), self.blocksize, None, None)
            if time.monotonic() > end + 1.5 and complete():
                break
        return end


def run(lang, noisy):
    pipeline = bridge.pipeline
    target = "zh" if lang == "en" else "en"
    pipeline.cfg.update(source=lang, target=target, voice=bridge.DEFAULT_VOICE["kokoro"][target])
    clips = [speech(lang, text, noisy=noisy) for text, _ in CASES[lang]]
    pipeline.start()
    timeout = time.monotonic() + 180
    while pipeline.state != "running":
        if pipeline.state == "error" or time.monotonic() > timeout:
            raise RuntimeError(pipeline.detail)
        time.sleep(.1)

    # Capture when each output is published, independent of how often we poll.
    marks, heard, translated, results = {}, [], [], []
    captions = []
    publish, notify = bridge.subs.publish, bridge.events.publish

    def mark(stage, **kwargs):
        marks.setdefault(stage, time.monotonic())

    def observe(frame):
        if frame.startswith(b"event: caption\n"):
            mark("caption")
            captions.append(json.loads(frame.split(b"data: ", 1)[1])["text"])
        publish(frame)

    def console(event):
        if event[0] == "caption-text":
            mark("console")
        if event[0] == "line":
            line = event[1]
            if line["kind"] == "src":
                heard.append(line["text"])
            else:
                mark("console")
                translated.append(line["text"])
        notify(event)

    bridge.trace.ENABLED = True
    bridge.trace.mark = mark
    bridge.subs.publish, bridge.events.publish = observe, console
    try:
        for (text, checks), clip in zip(CASES[lang], clips):
            marks.clear()
            heard.clear()
            captions.clear()
            translated.clear()

            def done():
                return (translated and "encoder_output" in marks and not bridge.speaking.is_set()
                        and bridge.queued_bytes - bridge.played_bytes < bridge.BLOCK * 2)

            end = pipeline.mic.feed(bytes(bridge.RATE // 2) + clip, done)
            output = " ".join(translated)
            times = {key: round(1000 * (marks[key] - end)) for key in
                     ("caption", "console", "first_audible_pcm", "encoder_output") if key in marks}
            missing = [term for term in checks if not re.search(term, output, re.I)]
            if "".join(captions).replace(" ", "") != output.replace(" ", ""):
                missing.append("projector text differs from final translation")
            row = dict(source=lang, input=text, heard=" ".join(heard), output=output, missing=missing,
                       ms=times, underrun="audio_underrun" in marks, turns=len(translated))
            results.append(row)
            print("sample", json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        bridge.subs.publish, bridge.events.publish = publish, notify
        pipeline.stop()
    summarize(f"{lang} → {target}", results)
    return results


def summarize(label, results):
    for key in ("caption", "console", "first_audible_pcm", "encoder_output"):
        values = [row["ms"][key] for row in results if key in row["ms"]]
        if values:
            print(f"{label} {key} n={len(values)} median={statistics.median(values):g} ms max={max(values)} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--noise", action="store_true", help="mix white noise at 15 dB SNR")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker:
        with tempfile.TemporaryDirectory(prefix="translation-benchmark-") as tmp:
            from check_macos_app import unsandbox
            app = Path(tmp) / APP.name
            subprocess.run(["cp", "-cR", APP, app], check=True)
            env = dict(unsandbox(app, tmp), HF_HUB_OFFLINE="1")
            result = subprocess.run([app / "Contents/Resources/runtime/bin/python", "-IB", Path(__file__).resolve(),
                                     "--worker", *sys.argv[1:]], cwd=tmp, env=env)
            sys.exit(result.returncode)
    else:
        sys.path.insert(0, str(Path(sys.prefix).parent))
        import bridge
        assert bridge.BUNDLED and not bridge.port_open(bridge.S2S_PORT), "Quit the translator before testing"
        sys.modules["sounddevice"] = SimpleNamespace(RawInputStream=Input, _terminate=lambda: None,
                                                      _initialize=lambda: None)
        bridge.lan_ip = lambda: "127.0.0.1"
        try:
            bridge.encoder.ensure()
            rows = run("en", args.noise) + run("zh", args.noise)
        finally:
            bridge.pipeline.stop()
            bridge.encoder.close()
        failures = [row for row in rows if row["missing"] or len(row["ms"]) < 4
                    or row["turns"] != 1 or row["underrun"]]
        summarize("overall", rows)
        print(f"{len(rows) - len(failures)}/{len(rows)} passed. Review flagged translations for paraphrases.")
        sys.exit(bool(failures))
