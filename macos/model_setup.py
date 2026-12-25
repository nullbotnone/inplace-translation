"""Prepare the selected models in the user's caches before opening the microphone."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request
import zipfile

import certifi
from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError
from tqdm import tqdm

os.environ["SSL_CERT_FILE"] = certifi.where()

WHISPER = "mlx-community/whisper-large-v3-turbo"
PROCESSOR = "openai/whisper-large-v3"
KOKORO = "mlx-community/Kokoro-82M-bf16"
QWEN_VOICE = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-6bit"


def status(message):
    print("status:" + message, flush=True)


def cached(path, required):
    def present(name):
        file = path / name
        return file.is_file() and file.stat().st_size > 0

    if not all(map(present, required)):
        return False
    index = path / "model.safetensors.index.json"
    if index.exists():
        shards = set(json.loads(index.read_text())["weight_map"].values())
        return bool(shards) and all(map(present, shards))
    return True


def download(repo, required, patterns):
    # A cancelled snapshot can have a valid refs/main and still lack weights.
    try:
        if cached(Path(snapshot_download(repo, local_files_only=True, allow_patterns=patterns)), required):
            return
    except LocalEntryNotFoundError:
        pass

    name = repo.split("/")[-1]
    status(f"Downloading {name}")

    class Progress(tqdm):
        def display(self, *args, **kwargs):
            if self.unit == "B" and self.desc.startswith("Downloading") and self.n:
                status(f"Downloading {name} · {self.n / 1e6:,.0f} MB")

    path = Path(snapshot_download(repo, allow_patterns=patterns, tqdm_class=Progress))
    if not cached(path, required):
        raise RuntimeError(f"Incomplete download for {repo}")


def _data_dir():
    return Path(os.environ.get("INPLACE_DATA_DIR", Path.home() / "Library/Application Support/InplaceTranslation"))


def _has_english_data(folder):
    return (
        (folder / "config.cfg").is_file()
        or (folder / "en_core_web_sm/en_core_web_sm-3.8.0/config.cfg").is_file()
    )


def english_model():
    # Misaki's automatic installer uses pip and would modify the signed runtime.
    # Extract only the non-executable spaCy data files (no .py code) into Application Support.
    folder = _data_dir() / "english-3.8.0"
    if _has_english_data(folder):
        return
    status("Downloading English pronunciation data")
    url = ("https://github.com/explosion/spacy-models/releases/download/"
           "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl")
    digest = "1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85"
    prefix = "en_core_web_sm/en_core_web_sm-3.8.0/"
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        wheel = Path(tmp) / "model.whl"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("English pronunciation data failed verification")
        wheel.write_bytes(data)
        target = Path(tmp) / "data"
        target.mkdir()
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.infolist():
                if member.is_dir() or not member.filename.startswith(prefix):
                    continue
                rel = Path(member.filename[len(prefix):])
                if rel.is_absolute() or ".." in rel.parts or rel.suffix in (".py", ".pyc", ".so", ".dylib"):
                    continue
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(archive.read(member))
        if not (target / "config.cfg").is_file():
            raise ValueError("English pronunciation data archive is missing config.cfg")
        if folder.exists():
            import shutil
            shutil.rmtree(folder)
        target.rename(folder)


# Never download executable Python files from remote model repositories (App Store Guideline 2.5.2).
PATTERNS = ["*.json", "*.txt", "*.jinja", "*.safetensors", "*.model", "*.tiktoken",
            "*.yaml", "*.npz", "*.pth", "*.jsonl"]

SILERO_VAD_URL = "https://github.com/snakers4/silero-vad/raw/v6.2.1/src/silero_vad/data/silero_vad.jit"
SILERO_VAD_SHA256 = "e1122837f4154c511485fe0b9c64455f7b929c96fbb8d79fbdb336383ebd3720"


def silero_vad_model():
    """Prepare the verified Silero VAD TorchScript weights without downloading remote Python code."""
    dest = _data_dir() / "silero_vad.jit"
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == SILERO_VAD_SHA256:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    legacy = Path.home() / ".cache/torch/hub/snakers4_silero-vad_master/src/silero_vad/data/silero_vad.jit"
    if legacy.is_file():
        data = legacy.read_bytes()
        if hashlib.sha256(data).hexdigest() == SILERO_VAD_SHA256:
            dest.write_bytes(data)
            return
    status("Downloading Silero voice activity detector")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        with urllib.request.urlopen(SILERO_VAD_URL, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SILERO_VAD_SHA256:
            raise ValueError("Silero VAD model failed verification")
        staged = Path(tmp) / "silero_vad.jit"
        staged.write_bytes(data)
        staged.replace(dest)


def speech_recognition():
    download(WHISPER, ["config.json", "weights.safetensors"], PATTERNS)
    download(PROCESSOR, ["tokenizer.json", "preprocessor_config.json", "tokenizer_config.json"],
             ["*.json", "merges.txt"])


def translator(model):
    if not Path(model).is_dir():
        required = ["config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors.index.json"]
        if "Qwen3-Omni" in model:
            required.extend(["preprocessor_config.json", "processor_config.json", "chat_template.jinja"])
        download(model, required, PATTERNS)


def kokoro(voices):
    required = ["config.json", "kokoro-v1_0.safetensors"]
    required.extend(f"voices/{voice}.safetensors" for voice in voices)
    download(KOKORO, required, PATTERNS)
    english_model()


def qwen_voice():
    download(QWEN_VOICE, ["config.json", "model.safetensors", "tokenizer_config.json", "merges.txt",
                          "vocab.json", "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors"],
             PATTERNS)


def piper_voice(voice):
    from piper.download_voices import download_voice
    directory = Path.home() / ".cache/piper-voices"
    directory.mkdir(parents=True, exist_ok=True)
    if all((directory / (voice + ext)).is_file() for ext in (".onnx", ".onnx.json")):
        return
    status(f"Downloading {voice}")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        download_voice(voice, Path(tmp))
        for file in Path(tmp).iterdir():
            file.replace(directory / file.name)


def prepare(model, tts, voice):
    if "Qwen3-Omni" not in model:
        speech_recognition()
    translator(model)
    if tts == "kokoro":
        kokoro([voice])
    elif tts == "qwen3":
        qwen_voice()
    elif tts == "piper":
        piper_voice(voice)


def language_data():
    # Prepare speech detection weights and NLTK language data without executing remote code.
    status("Checking speech detection and language data")
    import nltk
    for group, name in (("tokenizers", "punkt_tab"), ("taggers", "averaged_perceptron_tagger_eng")):
        try:
            nltk.data.find(f"{group}/{name}")
        except LookupError:
            status(f"Downloading {name}")
            nltk.download(name, quiet=True, raise_on_error=True)
    silero_vad_model()


def first_launch(everything):
    from bridge import DEFAULTS, OMNI_MODEL, VOICES

    language_data()
    status("Checking default models")
    speech_recognition()
    translator(DEFAULTS["model"])
    kokoro(VOICES["kokoro"]["en"] + VOICES["kokoro"]["zh"])
    if everything:
        status("Checking additional voices and translation models")
        if importlib.util.find_spec("piper") is not None:
            for voices in VOICES["piper"].values():
                for voice in voices:
                    piper_voice(voice)
        qwen_voice()
        translator("mlx-community/Qwen3-8B-4bit")
        translator("mlx-community/Qwen3.6-35B-A3B-8bit")
        translator(OMNI_MODEL)
    status("Models ready")


if __name__ == "__main__":
    if sys.argv[1] in ("--default", "--all"):
        first_launch(sys.argv[1] == "--all")
    else:
        prepare(*sys.argv[1:])
