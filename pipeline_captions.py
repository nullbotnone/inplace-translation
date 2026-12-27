"""Bridge-only Realtime extensions for speech-to-speech 1.0.0.

The ordered AssistantOutputEvent still owns the standard response, transcript,
and audio. A copy of its committed text takes the existing text side channel;
it must never advance the ordered response or claim that response's wire ID.
"""
from dataclasses import dataclass, field

from pydantic import BaseModel, Field
from speech_to_speech.api.openai_realtime import websocket_router as router
from speech_to_speech.LLM.chat import make_system_message
from speech_to_speech.LLM.lm_output_processor import LMOutputProcessor
from speech_to_speech.STT.base_stt_handler import BaseSTTHandler
from speech_to_speech.VAD.vad_handler import VADHandler
from speech_to_speech.pipeline.events import AssistantOutputEvent, PipelineEvent, TranscriptionCompletedEvent
from speech_to_speech.pipeline.messages import AssistantTextPart, TTSInput, VADAudio

import latency_trace as trace

HANDSHAKE = "sermon-captions-v1"


class CommittedCaption(PipelineEvent):
    type: str = "sermon_caption"
    output: AssistantOutputEvent
    # The upstream side-channel hold (including response.created) reads this attribute.
    response_key: str = Field(exclude=True)


class CaptionRevoked(PipelineEvent):
    type: str = "sermon_caption_revoked"
    key: str  # Not response_key: a closed response must not block its own revocation.


class CaptionEvent(BaseModel):
    type: str
    response_key: str
    item_id: str | None = None
    response_id: str | None = None
    text: str | None = None
    sequence: int | None = None


@dataclass
class SessionCaptions:
    sources: dict = field(default_factory=dict)
    exposed: set = field(default_factory=set)
    announced: set = field(default_factory=set)


def turn_of(event):
    return event.turn_id, event.turn_revision


def tap_sentences(processor):
    process = processor.process

    def process_with_captions(chunk):
        for output in process(chunk):
            if (isinstance(output, AssistantOutputEvent) and output.response_key
                    and output.turn_id is not None and output.output_sequence is not None
                    and any(isinstance(part, AssistantTextPart) and part.text.strip()
                            for part in output.parts)):
                trace.mark("sentence_committed", turn=output.turn_id, revision=output.turn_revision,
                           response=output.response_key, sequence=output.output_sequence)
                if processor.text_output_queue is not None:
                    processor.text_output_queue.put(CommittedCaption(output=output, response_key=output.response_key))
            if isinstance(output, TTSInput):
                trace.mark("tts_enqueue", turn=output.turn_id, revision=output.turn_revision,
                           response=output.response_key)
            yield output
    processor.process = process_with_captions


def trace_vad(handler):
    process = handler.process

    def traced(chunk):
        for output in process(chunk):
            if isinstance(output, VADAudio) and output.mode == "final":
                trace.mark("vad_commit", turn=output.turn_id, revision=output.turn_revision)
                trace.mark("whisper_enqueue", turn=output.turn_id, revision=output.turn_revision)
            yield output
    handler.process = traced


def trace_whisper(handler):
    process = handler.process

    def traced(audio):
        if getattr(audio, "mode", None) != "final":
            yield from process(audio)
            return
        trace.mark("whisper_start", turn=audio.turn_id, revision=audio.turn_revision)
        for output in process(audio):
            trace.mark("whisper_end", turn=audio.turn_id, revision=audio.turn_revision)
            yield output
    handler.process = traced


def trace_tokens(handler):
    stream_tokens = handler._stream_tokens

    def traced(token_iter, gen, language_code, ctx, *args, **kwargs):
        # Upstream may raise queue.Empty while waiting for a token. A generator would
        # close on that exception; use an iterator that leaves those waits intact.
        class Tokens:
            first = True

            def __next__(self):
                token = next(token_iter)
                if self.first:
                    trace.mark("qwen_first_token", turn=ctx.turn_id, revision=ctx.turn_revision)
                    self.first = False
                return token
        return stream_tokens(Tokens(), gen, language_code, ctx, *args, **kwargs)
    handler._stream_tokens = traced


def install_interpreter_prompt(handler):
    """Keep the local model in translation mode even for direct questions."""
    original = handler._apply_instructions

    def apply(chat, instructions, *args, **kwargs):
        task, _, rules = (instructions or "").partition("\n")
        if not (task.startswith("Translate this speech into ") and
                rules.startswith("You are a simultaneous interpreter.\n")):
            return original(chat, instructions, *args, **kwargs)

        # The upstream voice and text templates both append assistant reply rules.
        # Use the interpreter rules directly, including the live topic and glossary.
        chat.add_item(make_system_message(rules))
        # This is the per-generation Chat.copy(). Its list is private, but the
        # messages are shared with the transcript, so only edit fresh copies.
        for i, item in enumerate(chat.buffer):
            if getattr(item, "role", None) != "user" or not item.content:
                continue
            if all(part.type == "input_text" for part in item.content):
                speech = item.model_copy(deep=True)
                speech.content[0].text = f"{task}\n{speech.content[0].text}"
                chat.buffer[i] = speech

    handler._apply_instructions = apply


def install_on_unit(unit):
    service = unit.service
    sessions = {}
    handle_update = service.handle_session_update
    dispatch = service._dispatch_pipeline_event
    unregister = service.unregister
    close_key = service.close_response_key
    finish_response = service.response.finish_response

    def update(conn, event):
        error = handle_update(conn, event)
        if error is None and event.event_id == HANDSHAKE:
            sessions.setdefault(conn, SessionCaptions())
        return error

    def forget(conn):
        sessions.pop(conn, None)
        unregister(conn)

    def closed(conn, key):
        close_key(conn, key)
        if (captions := sessions.get(conn)) is None or key is None:
            return
        captions.announced.discard(key)
        if key in captions.exposed:
            captions.exposed.remove(key)
            session = unit.session
            if session is not None and session.session_id == conn:
                # The cancel path flushes the ordinary side-channel queue. Keep the
                # revocation in the router's connection-local pending list instead.
                session.pending_text_output_items.insert(0, CaptionRevoked(key=key))

    def finish(conn, status="completed", reason=None, *, response_key=None):
        st = service._state(conn)
        captions = sessions.get(conn)
        key = st.current_response_key
        if (captions is None or key is None or response_key not in (None, key)
                or (key not in captions.exposed and key not in captions.announced)):
            return finish_response(conn, status, reason, response_key=response_key)
        captions.exposed.discard(key)
        events = finish_response(conn, status, reason, response_key=response_key)
        if status != "completed" or any(e.type == "response.done" and e.response.status != "completed"
                                        for e in events):
            # Cancellation may emit a terminal transcript of *partial* audio. Revoke
            # before the bridge sees that transcript or flushes the last held PCM.
            return [CaptionEvent(type="sermon.caption.revoked", response_key=key), *events]
        return events

    def dispatch_with_captions(conn, event, *, wait_for_pending_reopen):
        captions = sessions.get(conn)
        if isinstance(event, CaptionRevoked):
            return [CaptionEvent(type="sermon.caption.revoked", response_key=event.key)] if captions else []
        if isinstance(event, CommittedCaption):
            if captions is None:
                return []
            output, key = event.output, event.response_key
            st = service._state(conn)
            if (router._generation_is_discardable(unit, output.cancel_generation)
                    or router._response_key_is_obsolete(unit, conn, key)
                    or router._response_key_output_is_blocked(unit, conn, key)
                    or key not in st.pending_response_keys and key != st.current_response_key
                    or st.response_failed and key == st.current_response_key):
                return []
            item = captions.sources.get(turn_of(output))
            tracker = service.speculative_turns
            if item is None or tracker is None or not tracker.try_commit_if_latest_after_reopen_grace(*turn_of(output)):
                return []
            captions.exposed.add(key)
            return [CaptionEvent(type="sermon.caption.committed", response_key=key, item_id=item,
                                 text=output.text, sequence=output.output_sequence)]

        routed = None
        if captions is not None and isinstance(event, TranscriptionCompletedEvent):
            routed = service._state(conn).input_item_by_turn_revision.get(turn_of(event))
        events = dispatch(conn, event, wait_for_pending_reopen=wait_for_pending_reopen)
        if not events or captions is None:
            return events
        if routed is not None and any(e.type == "conversation.item.input_audio_transcription.completed"
                                      and e.item_id == routed for e in events):
            captions.sources[turn_of(event)] = routed
            if len(captions.sources) > 256:
                del captions.sources[next(iter(captions.sources))]
            trace.mark("source_final", turn=event.turn_id, revision=event.turn_revision, source=routed)
        if isinstance(event, AssistantOutputEvent) and event.response_key not in captions.announced:
            item = captions.sources.get(turn_of(event))
            delta = next((e for e in events if e.type == "response.output_audio_transcript.delta"), None)
            if item is not None and delta is not None and event.response_key:
                captions.announced.add(event.response_key)
                return [CaptionEvent(type="sermon.response.lineage", response_key=event.response_key,
                                     response_id=delta.response_id, item_id=item), *events]
        return events

    service.handle_session_update = update
    service.unregister = forget
    service.close_response_key = closed
    service.response.finish_response = finish
    service._dispatch_pipeline_event = dispatch_with_captions
    for handler in unit.handlers:
        if hasattr(handler, "_apply_instructions"):
            install_interpreter_prompt(handler)
        if isinstance(handler, LMOutputProcessor):
            tap_sentences(handler)
        elif trace.ENABLED:
            if isinstance(handler, VADHandler):
                trace_vad(handler)
            elif isinstance(handler, BaseSTTHandler):
                trace_whisper(handler)
            elif hasattr(handler, "_stream_tokens"):
                trace_tokens(handler)


def install():
    from speech_to_speech import s2s_pipeline

    build = s2s_pipeline._build_pipeline_unit

    def build_with_captions(**kwargs):
        unit = build(**kwargs)
        install_on_unit(unit)
        return unit

    s2s_pipeline._build_pipeline_unit = build_with_captions
