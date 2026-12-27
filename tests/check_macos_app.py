"""Replay speech through the built app's runtime with a local listener and no mic.

Run this with Python 3 after building. The first run downloads the default models.
"""
import array
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import urllib.request
from http.server import ThreadingHTTPServer

APP = Path(__file__).resolve().parents[1] / "build/InplaceTranslation.app"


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
        os.environ["TEST_FFMPEG"], "-loglevel", "error", "-i", str(fixture),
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
    decoded = subprocess.check_output([os.environ["TEST_FFMPEG"], "-v", "error", "-i", output, "-f", "s16le", "pipe:1"])
    assert max(map(abs, array.array("h", decoded))) > 200, "Silent listener stream"
    print(f"Passed {source} → {target} with timed captions and decoded MP3 audio")
    return output


def unsandbox(app, tmp):
    """Make a disposable copy of the app runnable from a shell, with its data in tmp."""
    contents = app / "Contents"
    resources = contents / "Resources"
    # Direct CLI execution of helpers with com.apple.security.inherit aborts outside
    # a sandboxed parent app. Strip entitlements on the disposable test copy only.
    for helper in (contents / "Helpers/inplace-mp3",
                   resources / "runtime/bin/python",
                   resources / "omni/bin/python"):
        subprocess.run(["codesign", "--force", "--sign", "-", helper], check=True)
    # The app limits PATH to its own tools, so hand the test its decoder by full path.
    env = dict(os.environ, TEST_FFMPEG=shutil.which("ffmpeg"), INPLACE_DATA_DIR=tmp, PATH="/usr/bin:/bin",
               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    subprocess.run([resources / "runtime/bin/python", "-Bs", resources / "model_setup.py", "--default"],
                   env=env, cwd=tmp, check=True)
    return env


def check():
    assert bridge.BUNDLED and Path(sys.executable).is_relative_to(resources)
    # Test the installed backends, even if the build Mac has Punkt cached.
    import nltk
    nltk.data.path = []
    from speech_to_speech.LLM import base_openai_compatible_language_model, language_model
    for backend in (language_model, base_openai_compatible_language_model):
        assert backend.sent_tokenize("Dr. Li is here. 你好。欢迎！") == [
            "Dr. Li is here.", "你好。", "欢迎！"]
    import speech_to_speech
    pipeline = Path(speech_to_speech.__file__).parent / "s2s_pipeline.py"
    assert "punkt" not in pipeline.read_text()
    print("Passed both sentence splitters without NLTK data")
    assert not bridge.port_open(bridge.S2S_PORT), "Stop the running translator before this test"
    encoder = bridge.encoder_command()
    assert Path(encoder[0]).name == "inplace-mp3" and Path(encoder[0]).is_file(), encoder
    assert "LAME" in subprocess.check_output([encoder[0], "--version"], text=True)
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
            # Verify the built app's real signature and App Sandbox entitlements first.
            subprocess.run(["codesign", "--verify", "--deep", "--strict", APP], check=True)
            app_ent = subprocess.check_output(["codesign", "-d", "--entitlements", ":-", APP],
                                              stderr=subprocess.DEVNULL, text=True)
            assert "com.apple.security.app-sandbox" in app_ent, "App Sandbox entitlement missing"
            helper_ent = subprocess.check_output(
                ["codesign", "-d", "--entitlements", ":-", APP / "Contents/Helpers/inplace-mp3"],
                stderr=subprocess.DEVNULL, text=True)
            assert "com.apple.security.inherit" in helper_ent, "Helper inherit entitlement missing"

            # Relocate the signed bundle. APFS clones avoid copying the full runtime.
            app = Path(tmp) / APP.name
            subprocess.run(["cp", "-cR", APP, app], check=True)
            contents = app / "Contents"
            resources = contents / "Resources"
            weights = {".safetensors", ".onnx", ".gguf", ".pt", ".ckpt", ".mlmodel"}
            for path in contents.rglob("*"):
                assert path.suffix not in weights and path.name not in {
                    "lingua", "lac_small", "en_core_web_sm", "ffmpeg",
                    "espeakng_loader", "phonemizer", "piper", "piper_handler.py", "cv2",
                }, f"Unexpected bundled file: {path}"
                assert not path.name.startswith(("libx264", "libx265", "libespeak")), (
                    f"GPL library found in bundle: {path}"
                )
            assert (resources / "Assets.car").is_file(), "Assets.car missing (actool)"
            assert (contents / "Helpers/inplace-mp3").is_file(), "LGPL mp3 helper missing"
            # The sandbox blocks Homebrew, but this unsandboxed test would load from it unnoticed.
            linked = subprocess.check_output(
                ["otool", "-L", contents / "Helpers/inplace-mp3", *(contents / "Frameworks").glob("*.dylib")], text=True)
            assert "/opt/homebrew" not in linked and "/usr/local" not in linked, linked
            env = unsandbox(app, tmp)
            assert (Path(tmp) / "silero_vad.jit").is_file(), "Verified Silero VAD data missing"
            assert not list((Path(tmp) / "english-3.8.0").rglob("*.py")), "Downloaded .py code found"
            env["HF_HUB_OFFLINE"] = "1"
            subprocess.run([resources / "runtime/bin/python", "-IB", Path(__file__).resolve(), resources],
                           env=env, cwd=tmp, check=True)
    else:
        resources = Path(sys.argv[1])
        sys.path.insert(0, str(resources))
        import bridge
        ready = threading.Event()
        check()
