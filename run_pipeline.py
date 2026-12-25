#!/usr/bin/env python3
"""The speech-to-speech pipeline, with the voice we asked for and the two languages we serve.

Same arguments as the `speech-to-speech` command; bridge.py starts it through here instead.

Kokoro's handler chooses its language -- and with it, its voice -- from the language the
*microphone* heard, not the one it is speaking. Speech in English hands it "en",
so it loads the British phonemiser, and the Chinese translation comes back out as the
English words "Chinese letter", once per character, because English G2P has no phonemes for
神. --kokoro_lang_code cannot prevent it: the handler overwrites it on the first utterance.
So empty the table it looks the spoken language up in. Unknown language means "keep what you
have", and what it has is the voice bridge.py passed on the command line.

Second patch, for "Detect automatically": Whisper picks the spoken language from all 99 it
knows, and Mandarin over a room mic lands on Japanese often enough to matter -- a whole
utterance then gets decoded as kana and the translation is nonsense. This service only ever
translates between English and Chinese, so the detector only ever gets to answer "en" or
"zh": the most likely of those two, whatever the other 97 scored. Nothing to restart or
reconfigure when it is wrong about Japanese -- Japanese is not on the ballot.

Third patch, for what Whisper hears in a room that is not talking: handed a cough, an organ
chord or the PA's hum, it does not return nothing -- it loops one word for the length of the
clip ("wires, wires, wires, wires, ..."), and that gets translated and spoken over the
speaker. Whisper's own tell for this is how well the text compresses, and the pipeline throws
the transcription away before the translator ever sees it.

Fourth patch, for captions that lag or never come: bridge.py turns reopening off with
--speculative_reopen_ms 0 --unanswered_reopen_ms 0, but the VAD pads each segment, so the next
one starts at or before the last one's end, the gap measures 0 ms, and 0 <= 0 reopens anyway.
Every reopen cancels the translation being written and starts over on the longer sentence: on
13 Dec, 20 of 42 sentences were thrown away like that, and a caption came only once the
speaker paused longer than the translator took. A window of 0 now means never.

Piper is added here as a third voice, the same way: the registry, the parser's choices and
the handler module all live in this repo rather than in the installed package, so nothing
upstream has to know about it. piper_handler.py says why it is worth having.

# ponytail: patching dicts and a method in someone else's modules. If upstream lets the
# target language reach the TTS handler (a --kokoro_follow_output flag, say) and takes a
# candidate list for detection (--languages en,zh), delete this file and go back to calling
# `speech-to-speech` directly from bridge.py.
"""
import os, re, sys, types, unicodedata, zlib
from dataclasses import dataclass, field
from pathlib import Path

import spacy
import torch
from speech_to_speech.arguments_classes.module_arguments import ModuleArguments
from speech_to_speech.backend_registry import TTS_BACKENDS, BackendSpec, _simple_handler_factory
from speech_to_speech.STT.base_stt_handler import BaseSTTHandler
from speech_to_speech.VAD.vad_handler import VADHandler
from speech_to_speech.TTS import kokoro_handler
from speech_to_speech.cli import main
from mlx_audio.stt.models.whisper import whisper as mlx_whisper

kokoro_handler.WHISPER_LANGUAGE_TO_KOKORO_LANG.clear()
# The selected voice is already loaded. The upstream language switch also primes
# unrelated English, Spanish and French voices even when translating into Chinese.
kokoro_handler.KokoroTTSHandler._preload_multilingual_voices = lambda self: None

# The handler receives the *input* language with every TTS chunk. On an English output from a
# Chinese talk that is "zh", which is a fact about the microphone and not about the text now
# being synthesised. It also accepts an OpenAI-style response voice, which is unrelated to the
# Kokoro voice selected in the console. Both can replace the configured American phonemiser and
# voice after startup. Keep the loaded target-language pair authoritative at the final point
# before MLX generates audio.
_process_mlx = kokoro_handler.KokoroTTSHandler._process_mlx


def _process_mlx_in_configured_language(self, text, language_code=None):
    voice, lang = self._initial_voice, self._initial_lang_code
    if self.voice != voice or self.lang_code != lang:
        self.voice, self.lang_code = voice, lang
        self._pipeline = self.model._get_pipeline(lang)
        self._voice_tensor = self._pipeline.load_voice(voice)
    yield from _process_mlx(self, text, language_code=None)


kokoro_handler.KokoroTTSHandler._process_mlx = _process_mlx_in_configured_language

# The only two languages this service recognises, translates, or speaks. bridge.py's SPOKEN
# and TARGETS are the same two: a language listeners cannot be sent to is no use heard.
LANGUAGES = ("en", "zh")


def pick(probs):
    """The likeliest of our two languages. A code we never saw scores 0, so en wins a
    detection that was sure about something else entirely -- and en is Whisper's own
    fallback for audio it cannot place."""
    return max(LANGUAGES, key=lambda code: probs.get(code, 0.0))


def _detect_language(self, mel, language=None):
    """Replaces Model._detect_language, which is argmax over every language Whisper knows.

    Same shape as the original, including the two early returns: a language named on the
    command line is authoritative, and an English-only model has nothing to detect.
    """
    if language is not None:
        return language
    if not self.is_multilingual:
        return "en"
    mel_segment = mlx_whisper.pad_or_trim(
        mel, mlx_whisper.N_FRAMES, axis=-2).astype(self.dtype)
    _, probs = self.detect_language(mel_segment)
    return pick(probs)


mlx_whisper.Model._detect_language = _detect_language

# How much better than its own bytes a transcription has to compress before it is a loop
# rather than a sentence. Whisper's own number, used inside its decoder for the same
# judgement. Measured on recorded speech: English prose 1.1, a Chinese verse 1.1, "Amen, amen,
# amen" 1.0 -- and 5.4 for the wires, 7.8 for a 谢谢观看 loop. Nothing real comes close.
LOOP_RATIO = 2.4


def looping(text):
    """True for the one word Whisper repeats to fill a clip that had no speech in it."""
    raw = text.strip().encode()
    return bool(raw) and len(raw) / len(zlib.compress(raw)) >= LOOP_RATIO


# These observed hallucinations are too short for the compression check. Match only
# the whole turn: an unfamiliar word in isolation could be a name or a language switch.
SHORT_NOISE = re.compile(r"(?:你 ?)?erst(?: erst)*|várias")


def stray(text):
    folded = unicodedata.normalize("NFC", text).casefold()
    words = "".join(" " if unicodedata.category(char).startswith("P") else char for char in folded)
    return SHORT_NOISE.fullmatch(" ".join(words.split())) is not None


_should_emit_output = BaseSTTHandler.should_emit_output


def should_emit_output(self, output):
    """Drop recognized noise where the pipeline already drops stale transcriptions.

    On the base class, so it covers whichever recogniser is configured. Dropping it here is
    what keeps it out of the translator, off the subtitles and out of the voice; the turn is
    still marked finished, or the next partial for it would be recognised all over again.
    """
    text = getattr(output, "text", "")
    if looping(text) or stray(text):
        print(f"!! dropped a transcription of noise: {text.strip()[:60]!r}", flush=True)
        self.before_emit_output(output)
        return False
    return _should_emit_output(self, output)


BaseSTTHandler.should_emit_output = should_emit_output


_should_reopen = VADHandler._should_reopen_current_turn


def should_reopen_current_turn(self, audio_start_ms):
    """No window, no reopening: see the fourth patch above."""
    return self.unanswered_reopen_ms > 0 and _should_reopen(self, audio_start_ms)


VADHandler._should_reopen_current_turn = should_reopen_current_turn


# Fifth patch, for Mac App Store Guideline 2.5.2 compliance: load verified local Silero VAD
# weights and spaCy pronunciation data directly instead of executing downloaded Python code
# via torch.hub or PYTHONPATH.
_DATA_DIR = Path(os.environ["INPLACE_DATA_DIR"]) if "INPLACE_DATA_DIR" in os.environ else None


def _english_data_dir():
    if _DATA_DIR is None:
        return None
    root = _DATA_DIR / "english-3.8.0"
    for candidate in (root, root / "en_core_web_sm/en_core_web_sm-3.8.0"):
        if (candidate / "config.cfg").is_file():
            return candidate
    return None


_torch_hub_load = torch.hub.load


def _load_silero_or_hub(repo_or_dir, model, *args, **kwargs):
    if _DATA_DIR is not None and model == "silero_vad" and "silero-vad" in str(repo_or_dir):
        vad_file = _DATA_DIR / "silero_vad.jit"
        if vad_file.is_file():
            torch.set_grad_enabled(False)
            loaded = torch.jit.load(str(vad_file), map_location=torch.device("cpu"))
            loaded.eval()
            return loaded, None
    return _torch_hub_load(repo_or_dir, model, *args, **kwargs)


torch.hub.load = _load_silero_or_hub

_spacy_is_package = spacy.util.is_package
_spacy_load = spacy.load


def _is_package_or_data(name):
    if name == "en_core_web_sm" and _english_data_dir() is not None:
        return True
    return _spacy_is_package(name)


def _load_spacy_or_data(name, *args, **kwargs):
    if name == "en_core_web_sm":
        data_dir = _english_data_dir()
        if data_dir is not None:
            return _spacy_load(data_dir, *args, **kwargs)
    return _spacy_load(name, *args, **kwargs)


spacy.util.is_package = _is_package_or_data
spacy.load = _load_spacy_or_data


@dataclass
class PiperTTSHandlerArguments:
    """What --tts piper accepts. Named like every other backend's flags, since the parser
    builds them from the field names and strips the prefix again on the way to setup()."""

    piper_voice: str = field(
        default="en_US-hfc_male-medium",
        metadata={"help": "Piper voice, e.g. 'en_US-hfc_male-medium' or 'zh_CN-huayan-medium'. "
                          "Downloaded on first use. A voice speaks the language in its name."},
    )
    piper_speed: float = field(
        default=1.0, metadata={"help": "Speech speed multiplier. Default is 1.0."})
    piper_blocksize: int = field(
        default=512, metadata={"help": "Audio chunk size in samples for streaming output."})
    piper_voices_dir: str = field(
        default="", metadata={"help": "Where voices are kept. Default is ~/.cache/piper-voices."})


if (Path(__file__).resolve().parent / "piper_handler.py").is_file():
    TTS_BACKENDS["piper"] = BackendSpec(
        "piper", "tts", PiperTTSHandlerArguments,
        # piper_handler.py sits next to this file, which is the script, so it is importable by
        # bare name from inside the pipeline.
        _simple_handler_factory("piper_handler", "PiperTTSHandler",
                                setup_should_listen=True, context_kwargs=True),
        config_prefix="piper",
    )
# --tts is checked against a tuple of the names that existed when the arguments module was
# imported, which was before the line above. Hand it the registry as it stands now.
_tts_field = ModuleArguments.__dataclass_fields__["tts"]
_tts_field.metadata = types.MappingProxyType({**_tts_field.metadata, "choices": tuple(TTS_BACKENDS)})

if __name__ == "__main__":
    from pipeline_captions import install

    install()
    sys.exit(main())
