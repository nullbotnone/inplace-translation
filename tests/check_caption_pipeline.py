"""Committed text can bypass TTS but not response ordering or cancellation barriers."""
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bridge
from pipeline_captions import HANDSHAKE, CommittedCaption, install_on_unit
from speech_to_speech.LLM.chat import Chat, make_assistant_message, make_user_message
from speech_to_speech.LLM.language_model import LanguageModelHandler
from speech_to_speech.api.openai_realtime.service import RealtimeService
from speech_to_speech.pipeline.cancel_scope import CancelScope
from speech_to_speech.pipeline.events import AssistantOutputEvent, SpeechStartedEvent, TranscriptionCompletedEvent
from speech_to_speech.pipeline.messages import AssistantTextPart
from speech_to_speech.pipeline.speculative_turns import SpeculativeTurnTracker

prompts = Queue()
service = RealtimeService(text_prompt_queue=prompts, speculative_turns=SpeculativeTurnTracker())
conn = service.register()
session = SimpleNamespace(session_id=conn, pending_text_output_items=[])
local = LanguageModelHandler.__new__(LanguageModelHandler)
unit = SimpleNamespace(service=service, session=session, cancel_scope=CancelScope(), handlers=[local])
install_on_unit(unit)

# Test the messages consumed by the actual local chat template, including history.
for source, target, question in [("en", "zh", "Who are you?"), ("zh", "en", "你是谁？")]:
    history = Chat(2)
    history.add_item(make_user_message("Hello" if source == "en" else "你好"))
    history.add_item(make_assistant_message("你好" if target == "zh" else "Hello"))
    history.add_item(make_user_message(question))
    original = history.to_transformers_chat()
    for audio in (True, False):
        chat = history.copy()
        rules = bridge.base_prompt(dict(source=source, target=target)) + "\n\nTopic: Batteries\ncell -> 电芯"
        local._apply_instructions(chat, rules, [], None, wants_audio=audio)
        messages = chat.to_transformers_chat()
        task = f"Translate this speech into {bridge.TARGETS[target]}:\n"
        assert messages[0]["content"] == rules.removeprefix(task)
        assert messages[1]["content"] == task + original[0]["content"]
        assert messages[2] == original[1]
        assert messages[3]["content"] == task + question
        assert history.to_transformers_chat() == original
ordinary = Chat(2)
local._apply_instructions(ordinary, "Unrelated session", [], None)
assert "## Voice Rules" in ordinary.to_transformers_chat()[0]["content"]
print("ok: interpreter-only prompts, question framing and unchanged transcript history")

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
