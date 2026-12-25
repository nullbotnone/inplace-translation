"""Prepare the selected models in the user's caches before opening the microphone."""
import hashlib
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


def english_model():
    # Misaki's automatic installer uses pip and would modify the signed runtime.
    # Install the data-only spaCy wheel in Application Support instead.
    folder = Path(os.environ["INPLACE_DATA_DIR"]) / "english-3.8.0"
    if folder.is_dir():
        return
    status("Downloading English pronunciation data")
    url = ("https://github.com/explosion/spacy-models/releases/download/"
           "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl")
    digest = "1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85"
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        wheel = Path(tmp) / "model.whl"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("English pronunciation data failed verification")
        wheel.write_bytes(data)
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(Path(tmp) / "package")
        (Path(tmp) / "package").rename(folder)


PATTERNS = ["*.json", "*.txt", "*.jinja", "*.safetensors", "*.model", "*.tiktoken",
            "*.yaml", "*.npz", "*.pth", "*.py", "*.jsonl"]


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
    # Use the same caches and versions as speech-to-speech.
    status("Checking speech detection and language data")
    import nltk
    import torch
    for group, name in (("tokenizers", "punkt_tab"), ("taggers", "averaged_perceptron_tagger_eng")):
        try:
            nltk.data.find(f"{group}/{name}")
        except LookupError:
            status(f"Downloading {name}")
            nltk.download(name, quiet=True, raise_on_error=True)
    torch.hub.load("snakers4/silero-vad:master", "silero_vad", trust_repo=True, skip_validation=True)


def first_launch(everything):
    from bridge import DEFAULTS, OMNI_MODEL, VOICES

    language_data()
    status("Checking default models")
    speech_recognition()
    translator(DEFAULTS["model"])
    kokoro(VOICES["kokoro"]["en"] + VOICES["kokoro"]["zh"])
    if everything:
        status("Checking additional voices and translation models")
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
