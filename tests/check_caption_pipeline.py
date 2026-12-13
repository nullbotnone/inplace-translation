"""INT-3: committed text may leave ahead of TTS, but not ahead of response/cancel barriers."""
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline_captions import HANDSHAKE, CommittedCaption, install_on_unit
from speech_to_speech.api.openai_realtime.service import RealtimeService
from speech_to_speech.pipeline.cancel_scope import CancelScope
from speech_to_speech.pipeline.events import AssistantOutputEvent, SpeechStartedEvent, TranscriptionCompletedEvent
from speech_to_speech.pipeline.messages import AssistantTextPart
from speech_to_speech.pipeline.speculative_turns import SpeculativeTurnTracker

prompts = Queue()
service = RealtimeService(text_prompt_queue=prompts, speculative_turns=SpeculativeTurnTracker())
conn = service.register()
session = SimpleNamespace(session_id=conn, pending_text_output_items=[])
unit = SimpleNamespace(service=service, session=session, cancel_scope=CancelScope(), handlers=[])
install_on_unit(unit)

update = service.parse_client_event({"type": "session.update", "event_id": HANDSHAKE,
    "session": {"type": "realtime", "audio": {"input": {"turn_detection": {
        "type": "server_vad", "interrupt_response": False}}}}})
assert service.handle_session_update(conn, update) is None


def final(turn, text):
    service.dispatch_pipeline_event(conn, SpeechStartedEvent(turn_id=turn, turn_revision=0, audio_start_ms=0))
    [source] = service.dispatch_pipeline_event(conn, TranscriptionCompletedEvent(
        transcript=text, language_code="zh", turn_id=turn, turn_revision=0))
    request = prompts.get_nowait()
    assert request.turn_id == turn
    return source.item_id, request.response_key


def committed(turn, key, text):
    output = AssistantOutputEvent(parts=[AssistantTextPart(text=text)], response_key=key,
                                  turn_id=turn, turn_revision=0, output_sequence=0,
                                  cancel_generation=unit.cancel_scope.generation)
    return CommittedCaption(output=output, response_key=key)


first_item, first_key = final("turn_1", "太初有道。")
first = committed("turn_1", first_key, "In the beginning was the Word.")
assert service._state(conn).input_item_by_turn_revision == {}, "exercise the released upstream routing map"
assert service.dispatch_pipeline_event(conn, first)[0].item_id == first_item
standard = service.dispatch_pipeline_event(conn, first.output)
assert [s.type for s in standard][:2] == ["sermon.response.lineage", "response.created"]
assert standard[0].item_id == first_item and standard[0].response_id == standard[1].response.id

second_item, second_key = final("turn_2", "光照在黑暗裏。")
second = committed("turn_2", second_key, "The light shines in the darkness.")
st = service._state(conn)
st.response_created_pending_key = second_key
assert service.dispatch_pipeline_event(conn, second) == [], "early text overtook the response.created barrier"
service.response.mark_response_created_sent(conn, second_key)
[early] = service.dispatch_pipeline_event(conn, second)
assert early.item_id == second_item and early.text == "The light shines in the darkness."
assert st.current_response_key == first_key, "early text claimed the response still sending audio"

third_item, third_key = final("turn_3", "黑暗卻不接受光。")
third = committed("turn_3", third_key, "The darkness did not overcome it.")
# Cancel before the third caption dispatch and after the second one was already sent.
unit.cancel_scope.cancel()
terminal = service.handle_response_cancel(conn)
assert terminal[0].type == "sermon.caption.revoked" and terminal[0].response_key == first_key
assert service.dispatch_pipeline_event(conn, third) == [], "a cancelled queued generation exposed text"
[revoked] = session.pending_text_output_items
assert service.dispatch_pipeline_event(conn, revoked)[0].response_key == second_key
assert service.dispatch_pipeline_event(conn, second) == [], "queued cancellation was not final"

fresh_item, fresh_key = final("turn_4", "有一個人，是從神那裏差來的。")
fresh = committed("turn_4", fresh_key, "There was a man sent from God.")
assert service.dispatch_pipeline_event(conn, fresh)[0].item_id == fresh_item, "cancellation swallowed a new turn"
print("ok: overlap, expired transcription routing, response barriers, cancellation and fresh generation")
