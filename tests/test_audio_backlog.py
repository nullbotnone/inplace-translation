"""Overflow keeps the first fresh PCM block and subtitle on the same clock."""
import json
import sys
import threading
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bridge


def check_audio_backlog():
    # README backlog recovery: queued and already-buffered speech is dropped, not its text.
    # The fixture keeps 40 ms of “The light shines in the darkness” and the first
    # 10 ms of “The Word became flesh” after a 10 ms lead-in, captured from macOS say.
    with wave.open(str(HERE / "fixtures" / "overflow-turns.wav")) as wav:
        old = wav.readframes(2 * bridge.BLOCK)
        fresh = wav.readframes(bridge.BLOCK)
    size = bridge.BLOCK * 2
    limit = bridge.MAX_LAG_S * bridge.RATE * 2
    backlog = (old * (limit // len(old) + 1))[:limit]
    boundary = len(old) + len(backlog)
    stop = threading.Event()
    blocks, clocks, captions = [], [], []
    bridge.queue_audio(old)

    with bridge.subs.subscribe() as listener:
        class EncoderInput:
            def write(self, block):
                blocks.append(block)
                clocks.append((bridge.played_bytes, bridge.queued_bytes, bridge.stream_pcm_bytes))
                frames = []
                while not listener.empty():
                    line = json.loads(listener.get_nowait().removeprefix(b"data: "))
                    frames.append((line["text"], line.get("voice_at")))
                captions.append(frames)
                if len(blocks) == 1:
                    # The queue is exactly at the limit; only the unread local block puts it over.
                    at = bridge.queue_audio(backlog)
                    bridge.say_at(at + size, "out", "The light shines in the darkness.")
                elif len(blocks) == 2:
                    at = bridge.queue_audio(fresh)
                    bridge.say_at(at + size // 2, "out", "The Word became flesh.")
                else:
                    stop.set()

            def flush(self):
                pass

        bridge.pacer(EncoderInput(), stop)

    assert blocks[0] == old[:size], "the initial translated PCM was not played"
    assert blocks[1] == bytes(size), "stale PCM reached the encoder on the overflow tick"
    assert clocks[1] == (boundary, boundary, 2 * size), f"overflow clocks: {clocks[1]}"
    assert blocks[2] == fresh, "the first block after the drop was not the fresh PCM"
    assert clocks[2] == (boundary + size, boundary + size, 3 * size), f"fresh clocks: {clocks[2]}"
    assert bridge.out_q.empty(), "stale backlogged PCM was left queued"
    assert captions == [[], [("The light shines in the darkness.", None)],
                        [("The Word became flesh.", 0.050)]], f"subtitle frames by block: {captions}"


def check_stop_and_partial_block():
    size = bridge.BLOCK * 2
    stale, tail = b"\x01" * size, b"\x02" * 100
    stop = threading.Event()
    actual = []
    bridge.queue_audio(stale * 2)
    bridge.queue_audio(stale)

    class Sink:
        def write(self, chunk):
            actual.append(chunk)
            if len(actual) == 1:
                bridge.pipeline.stop()
                bridge.queue_audio(tail)
            elif len(actual) == 3:
                stop.set()

        def flush(self):
            pass

    before = bridge.stream_pcm_bytes
    bridge.pacer(Sink(), stop)
    assert actual == [stale, tail.ljust(size, b"\0"), bytes(size)], "stale PCM or missing tail after Stop"
    assert bridge.played_bytes == bridge.queued_bytes
    assert bridge.stream_pcm_bytes == before + 3 * size


if __name__ == "__main__":
    check_audio_backlog()
    check_stop_and_partial_block()
    print("ok: overflow discards stale PCM and aligns the first fresh block and subtitle")
