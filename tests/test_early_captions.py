"""INT-3: projector and muted text precede TTS without mispairing or duplicating lines."""
import base64
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge

pipeline = bridge.Pipeline()
pipeline.cfg = {**bridge.DEFAULTS, "target": "en", "lead_ms": 20}
samples = b"\xd0\x07" * bridge.BLOCK
speech = base64.b64encode(samples).decode()
first, second, third = "In the beginning was the Word.", "The light shines in the darkness.", "The darkness did not overcome it."


def drain():
    lines = []
    while not listener.empty():
        frame = listener.get_nowait().decode().splitlines()
        lines.append((frame[0][7:] if frame[0].startswith("event: ") else "line",
                      json.loads(frame[-2][6:])))
    return lines


def source(item, text):
    return json.dumps({"type": "conversation.item.input_audio_transcription.completed", "item_id": item,
                       "transcript": text})


def early(key, item, text, seq=0):
    return json.dumps({"type": "sermon.caption.committed", "response_key": key, "item_id": item,
                       "sequence": seq, "text": text})


def lineage(key, item, wire):
    return json.dumps({"type": "sermon.response.lineage", "response_key": key, "item_id": item,
                       "response_id": wire})


def audio_event(name, wire, **fields):
    return json.dumps({"type": f"response.output_audio{name}", "response_id": wire, **fields})


def terminal(wire, status):
    return json.dumps({"type": "response.done", "response": {"id": wire, "status": status}})


def events():
    yield source("item_1", "太初有道。")
    yield early("one", "item_1", first)
    sent = drain()
    assert [kind for kind, _ in sent] == ["line", "caption", "caption-text"], "committed English did not reach both readers"
    heard, projector, muted = sent
    assert heard[1]["text"] == "太初有道。"
    first_id = heard[1]["id"]
    assert projector[0] == "caption" and projector[1]["text"] == first
    assert muted[0] == "caption-text" and muted[1]["reply_to"] == first_id
    assert bridge.out_q.empty() and not bridge.booked, "the early line waited on or booked voice"

    yield lineage("one", "item_1", "resp_1")
    yield audio_event(".delta", "resp_1", delta=speech)
    yield source("item_2", "光照在黑暗裏。")
    yield early("two", "item_2", second)
    yield early("two", "item_2", third, 1)
    yield early("two", "item_2", third, 1)
    heard, *early_events = drain()
    assert [kind for kind, _ in early_events] == ["caption", "caption-text", "caption", "caption-text"]
    assert early_events[-1][1]["text"] == second + " " + third
    assert early_events[-1][1]["reply_to"] == heard[1]["id"] != first_id

    yield audio_event(".done", "resp_1")
    yield audio_event("_transcript.done", "resp_1", transcript=first)
    yield terminal("resp_1", "completed")
    assert not drain(), "the serial transcript repeated the projector or ran ahead of audio"
    (_, booking), = bridge.booked
    assert booking[1] == first and booking[3:] == (first_id, "translation:one")

    yield lineage("two", "item_2", "resp_2")
    yield audio_event(".delta", "resp_2", delta=speech)
    yield json.dumps({"type": "sermon.caption.revoked", "response_key": "two"})
    yield audio_event(".done", "resp_2")
    yield audio_event("_transcript.done", "resp_2", transcript=second)
    yield terminal("resp_2", "cancelled")
    assert drain() == [("caption-revoked", {"id": "translation:two"})]
    assert "translation:two" not in bridge.early_recent and len(bridge.booked) == 1

    yield source("item_3", "Amen.")
    yield early("three", "item_3", "Amen.")
    heard, passthrough = drain()
    assert heard[0] == "line" and passthrough[0] == "caption" and passthrough[1]["text"] == "Amen."


failures = []


def read_events():
    try:
        yield from events()
    except AssertionError as error:
        failures.append(error)


with bridge.subs.subscribe() as listener:
    pipeline.ws = read_events()
    pipeline._read_ws()
if failures:
    raise failures[0]


class Sink:
    def __init__(self):
        self.blocks = []
        self.stop = threading.Event()

    def write(self, chunk):
        self.blocks.append(chunk)
        if len(self.blocks) == 2:
            self.stop.set()

    def flush(self):
        pass


sink = Sink()
bridge.pacer(sink, sink.stop)
assert sink.blocks == [samples, bytes(len(samples))], "queued cancellation erased its neighbor or leaked audio"
print("ok: early English, multiple sentences, overlap, final lineage, cancellation and passthrough")
