"""The README promises captions stay available and Restart retries the audio encoder."""
import array
import base64
import contextlib
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge


class SpeechSession(queue.Queue):
    """The bridge still reads the translation service's wire events, without models or a mic."""
    def __iter__(self):
        while (event := self.get()) is not None:
            yield json.dumps(event)

    def close(self):
        self.put(None)

    def turn(self, heard, translated, pcm):
        for event in (
            {"type": "conversation.item.input_audio_transcription.completed", "transcript": heard},
            {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm).decode()},
            {"type": "response.output_audio.done"},
            {"type": "response.output_audio_transcript.done", "transcript": translated},
        ):
            self.put(event)


def event_matching(stream, name, predicate):
    event = "message"
    while line := stream.readline():
        if line == b"\n":
            event = "message"
        elif line.startswith(b"event: "):
            event = line[7:].decode().strip()
        elif event == name and line.startswith(b"data: "):
            payload = json.loads(line[6:])
            if predicate(payload):
                return payload
    raise AssertionError(f"SSE ended while waiting for {name}")


def audio_fixture(text, path):
    subprocess.run(["say", "-o", str(path), text], check=True)
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                    "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"])


def check(scratch):
    stranded = "Let us pray together."
    fallback = "Peace be with you."
    restored = "Please turn to John chapter three."
    stranded_pcm = audio_fixture(stranded, scratch / "pray.aiff")
    fallback_pcm = audio_fixture(fallback, scratch / "peace.aiff")
    restored_pcm = audio_fixture(restored, scratch / "john.aiff")
    launches = []
    installed = True
    popen = subprocess.Popen

    def launch(command, *args, **kwargs):
        if command[0] != "ffmpeg":
            return popen(command, *args, **kwargs)
        if not installed:
            raise FileNotFoundError("ffmpeg unavailable")
        child = popen(command, *args, **kwargs)
        launches.append(child)
        return child

    def run_session(*_startup):
        bridge.pipeline.ws = SpeechSession()
        bridge.pipeline._set("running", "translating")
        bridge.pipeline._read_ws()

    with (contextlib.ExitStack() as stack,
          ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler) as server):
        port = server.server_port
        stack.enter_context(patch.object(bridge, "HTTP_PORT", port))
        stack.enter_context(patch.object(bridge, "lan_ip", return_value="127.0.0.1"))
        stack.enter_context(patch.object(bridge, "CONFIG_PATH", scratch / "config.json"))
        stack.enter_context(patch.object(bridge.pipeline, "cfg", dict(bridge.DEFAULTS, source="zh", target="en")))
        stack.enter_context(patch.object(bridge.pipeline, "_run", run_session))
        stack.enter_context(patch("bridge.subprocess.Popen", launch))
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        stack.callback(server_thread.join)
        stack.callback(server.shutdown)
        stack.callback(bridge.encoder.close)
        stack.callback(bridge.pipeline.stop)
        bridge.encoder.ensure()

        def request(path, method="GET", expected=200):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            stack.callback(conn.close)
            if method == "POST":
                conn.request(method, path, body="{}", headers={
                    "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"})
            else:
                conn.request(method, path)
            response = conn.getresponse()
            stack.callback(response.close)
            assert response.status == expected, f"{path}: HTTP {response.status}, expected {expected}"
            return response

        def state(want):
            return event_matching(console, "status", lambda status: status["state"] == want)

        def restart(want):
            request("/api/restart", "POST").read()
            state("starting")
            status = event_matching(console, "status", lambda status: status["state"] != "starting")
            assert status["state"] == want, status
            return status

        console = request("/api/events")
        state("stopped")
        request("/api/start", "POST").read()
        state("running")
        captions = request("/subs?client=phone")
        live = request("/subs?live=1")
        old_audio = request("/stream.mp3?client=phone&session=before")
        sync_before = event_matching(captions, "audio-sync", lambda sync: sync["session"] == "before")
        assert old_audio.read(256), "the listener stream never started"

        at = bridge.queue_audio(stranded_pcm)
        bridge.say_at(at + len(stranded_pcm) - 3200, "out", stranded)
        installed = False
        launches[-1].kill()
        status = state("degraded")
        assert status["stoppable"] and "encoder" in status["detail"], status
        released = event_matching(captions, "message", lambda line: line["text"] == stranded)
        assert released["text_only"] and "voice_at" not in released, released
        old_audio.read()  # Must reach EOF without waiting on the normal 15-second queue timeout.
        status = restart("degraded")
        assert "cannot start" in status["detail"], status
        request("/stream.mp3", expected=503).read()
        bridge.pipeline.ws.turn("愿和平与你同在。", fallback, fallback_pcm)
        event_matching(live, "caption", lambda line: line["text"] == fallback)
        plain = event_matching(captions, "message", lambda line: line["text"] == fallback)
        assert plain["text_only"] and "voice_at" not in plain, plain
        print(f"Encoder exit: old MP3 connection closed and listener received {stranded!r} as text")
        print(f"Failed Restart: audio HTTP 503; listener and projector received {fallback!r}")

        installed = True
        restart("running")
        fresh_audio = request("/stream.mp3?client=phone&session=after")
        sync_after = event_matching(captions, "audio-sync", lambda sync: sync["session"] == "after")
        assert sync_after["origin"] > sync_before["origin"], (sync_before, sync_after)
        prefix = fresh_audio.read(1536)
        bridge.pipeline.ws.turn("请翻到约翰福音第三章。", restored, restored_pcm)
        event_matching(live, "caption", lambda line: line["text"] == restored)
        spoken = event_matching(captions, "message", lambda line: line["text"] == restored)
        assert not spoken.get("text_only") and spoken["secs"] > 0, spoken
        media_time = spoken["voice_at"] - sync_after["origin"]
        mp3 = prefix + fresh_audio.read(12000)

        # Every listener joins on a complete frame, even after an encoder restart.
        assert bridge.MP3_CHUNK == 216
        assert all(mp3[i:i+2] == b"\xff\xf3" for i in range(0, len(mp3) - 1, bridge.MP3_CHUNK))
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "mp3", "-i", "pipe:0", "-f", "s16le", "pipe:1"],
            input=mp3, capture_output=True, check=True).stdout
        samples = array.array("h", decoded)
        first_speech = next((index / 16000 for index, sample in enumerate(samples) if abs(sample) > 512), None)
        assert first_speech is not None, "recovered MP3 contained only silence"
        # MP3 adds frame and codec delay; a timestamp on the dead encoder's clock misses by much more.
        assert media_time > 0 and abs(first_speech - media_time) < .05, (first_speech, media_time)
        print(f"Successful Restart: {len(mp3)} MP3 bytes; speech at {first_speech:.3f}s, "
              f"listener subtitle at {media_time:.3f}s; projector received {restored!r}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(temp))
