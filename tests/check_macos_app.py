"""Replay speech through the built app's runtime with a local listener and no mic.

Run this with Python 3 after building. The first run downloads the default models.
"""
import array
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import urllib.request
from http.server import ThreadingHTTPServer

APP = Path(__file__).resolve().parents[1] / "build/In-place Translation.app"


class Recording:
    """Deliver the same PCM blocks as the Core Audio callback, including trailing silence."""

    def __init__(self, callback, blocksize, **kwargs):
        self.callback = callback
        self.blocksize = blocksize
        self.closed = threading.Event()

    def start(self):
        threading.Thread(target=self.play, daemon=True).start()

    def close(self):
        self.closed.set()

    def play(self):
        offset = 0
        size = 2 * self.blocksize
        while not self.closed.is_set():
            block = bytes(size)
            if ready.is_set():
                block = pcm[offset:offset + size].ljust(size, b"\0")
                offset += size
            self.callback(block, self.blocksize, None, None)
            self.closed.wait(self.blocksize / 16000)


def replay(source, target, fixture):
    global pcm
    ready.clear()
    pcm = subprocess.check_output([
        "ffmpeg", "-loglevel", "error", "-i", str(fixture),
        "-af", "silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.2",
        "-t", "8", "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"])
    bridge.pipeline.cfg.update(source=source, target=target, voice=bridge.DEFAULT_VOICE["kokoro"][target])
    bridge.recent.clear()
    bridge.pipeline.start()
    deadline = time.monotonic() + bridge.LOAD_TIMEOUT_S
    while bridge.pipeline.state != "running":
        if bridge.pipeline.state == "error" or time.monotonic() > deadline:
            raise RuntimeError(bridge.pipeline.detail)
        time.sleep(0.25)

    expected = "[一-龥]" if target == "zh" else "[A-Za-z]{3,}"
    output = Path.cwd() / (target + ".mp3")
    url = f"http://127.0.0.1:{bridge.HTTP_PORT}/stream.mp3"
    with urllib.request.urlopen(url, timeout=10) as response, output.open("wb") as audio:
        ready.set()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            audio.write(response.read(1024))
            line = next((line for line in bridge.recent if line["kind"] == "out"), None)
            if line:
                assert re.search(expected, line["text"]), line
                assert line["secs"] > 0 and "voice_at" in line, line
                audio.write(response.read(int((line["secs"] + 1) * bridge.BITRATE / 8)))
                break
        else:
            raise AssertionError("Timed out waiting for translation")
    bridge.pipeline.stop()
    decoded = subprocess.check_output(["ffmpeg", "-v", "error", "-i", output, "-f", "s16le", "pipe:1"])
    assert max(map(abs, array.array("h", decoded))) > 200, "Silent listener stream"
    print(f"Passed {source} → {target} with timed captions and decoded MP3 audio")
    return output


def check():
    assert bridge.BUNDLED and Path(sys.executable).is_relative_to(resources)
    assert not bridge.port_open(bridge.S2S_PORT), "Stop the running translator before this test"
    assert "ffmpeg version" in subprocess.check_output(["ffmpeg", "-version"], text=True)
    web = resources / "web"
    for asset in ("caption-style.css", "caption-style.js", "glossaries.json"):
        assert (web / asset).read_bytes() == (APP.parents[1] / "web" / asset).read_bytes()
    icon = (web / "app-icon.png").read_bytes()
    assert icon.startswith(b"\x89PNG") and int.from_bytes(icon[16:20], "big") == 128
    # Exercise both directions with an actual preset, using the isolated data directory.
    software = next(p for p in json.loads((web / "glossaries.json").read_text()) if p["en"] == "Software & AI")
    with bridge.GLOSSARY_PATH.open("x", encoding="utf-8") as glossary:
        glossary.write("\n".join(f"{en} ↔ {zh}" for en, zh in software["terms"].items()))
    fixture = Path(sys.prefix) / "lib/python3.12/site-packages/speech_to_speech/TTS/ref_audio.wav"
    sys.modules["sounddevice"] = SimpleNamespace(
        RawInputStream=Recording, _terminate=lambda: None, _initialize=lambda: None)
    bridge.lan_ip = lambda: "127.0.0.1"
    with ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler) as server:
        bridge.HTTP_PORT = server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            bridge.encoder.ensure()
            chinese = replay("en", "zh", fixture)
            replay("zh", "en", chinese)
        finally:
            bridge.pipeline.stop()
            bridge.encoder.close()
            server.shutdown()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory(prefix="Translation test ") as tmp:
            # Relocate the signed bundle. APFS clones avoid copying the full runtime.
            app = Path(tmp) / APP.name
            subprocess.run(["cp", "-cR", APP, app], check=True)
            resources = app / "Contents/Resources"
            weights = {".safetensors", ".onnx", ".gguf", ".pt", ".ckpt", ".mlmodel"}
            for path in resources.rglob("*"):
                assert path.suffix not in weights and path.name not in {
                    "lingua", "lac_small", "en_core_web_sm"}, f"Bundled model found: {path}"
            env = dict(os.environ, INPLACE_DATA_DIR=tmp, PATH="/usr/bin:/bin",
                       PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
            subprocess.run([resources / "runtime/bin/python", "-Bs", resources / "model_setup.py", "--default"],
                           env=env, cwd=tmp, check=True)
            env["HF_HUB_OFFLINE"] = "1"
            subprocess.run([resources / "runtime/bin/python", "-IB", Path(__file__).resolve(), resources],
                           env=env, cwd=tmp, check=True)
            subprocess.run(["codesign", "--verify", "--strict", app], check=True)
    else:
        resources = Path(sys.argv[1])
        sys.path.insert(0, str(resources))
        import bridge
        ready = threading.Event()
        check()
