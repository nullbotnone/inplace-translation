#!/usr/bin/env python3
"""Assemble a relocatable Apple Silicon app from the installed translator."""
import os
import plistlib
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
NAME = "In-place Translation.app"


def run(*args):
    subprocess.run(args, check=True)


def dependencies(paths, targets):
    """Read arm64 load commands in batches, including those of native Python modules."""
    for i in range(0, len(paths), 150):
        lines = subprocess.check_output(["otool", "-arch", "arm64", "-l", *paths[i:i+150]], text=True)
        for line in lines.splitlines():
            if line.endswith(":") and not line.startswith(" "):
                binary = Path(line[:-1].removesuffix(" (architecture arm64)"))
                command = None
            elif line.strip().startswith("minos "):
                targets.add(tuple(map(int, line.split()[1].split("."))))
            elif line.strip().startswith("cmd "):
                command = line.split()[1]
            elif line.strip().startswith("name ") and command.endswith("DYLIB"):
                yield binary, command, line.strip()[5:].split(" (offset")[0]


def relocate(runtime, targets):
    """Copy the transitive Homebrew libraries and point each user at its bundled copy."""
    lib = runtime / "lib"
    pending = list((runtime / "bin").iterdir())
    pending.extend(p for p in lib.rglob("*") if p.suffix in (".so", ".dylib"))
    changes = {}
    originals = {}
    while pending:
        batch, pending = pending, []
        for binary, command, ref in dependencies(batch, targets):
            if ref.startswith(("@", "/usr/lib/", "/System/")):
                continue
            if command == "LC_ID_DYLIB":
                if binary in originals:
                    changes.setdefault(binary, []).extend(["-id", "@loader_path/" + binary.name])
                continue
            source = Path(ref).resolve(strict=True)
            dest = lib / Path(ref).name
            if dest not in originals:
                originals[dest] = source
                shutil.copyfile(source, dest)
                pending.append(dest)
            elif originals[dest] != source:
                raise ValueError(f"Conflicting libraries for {dest}")
            local = "@loader_path/" + os.path.relpath(dest, binary.parent)
            changes.setdefault(binary, []).extend(["-change", ref, local])
    for binary, args in changes.items():
        binary.chmod(0o755)
        run("install_name_tool", *args, binary)
        run("codesign", "--force", "--sign", "-", binary)


def copy_runtime(venv, runtime, targets, *, encoder=False):
    print("Bundling", runtime.name, flush=True)
    python = ROOT / venv / "bin/python"
    prefix = Path(subprocess.check_output([python, "-c", "import sys;print(sys.base_prefix)"],
                                          text=True).strip())
    version = "python" + prefix.name
    (runtime / "bin").mkdir(parents=True)
    # Homebrew's bin/python is a wrapper that launches Python.app by its absolute path.
    shutil.copy2(prefix / "Resources/Python.app/Contents/MacOS/Python", runtime / "bin/python")
    if encoder:
        shutil.copy2(shutil.which("ffmpeg"), runtime / "bin/ffmpeg")
    stdlib = runtime / "lib" / version
    shutil.copytree(prefix / "lib" / version, stdlib,
                    ignore=shutil.ignore_patterns("site-packages", "sitecustomize.py", "__pycache__",
                                                  "test", "idlelib", "ensurepip", "libpython*.a"))
    packages = stdlib / "site-packages"
    # Lingua embeds language models for Parakeet, which the console never uses.
    # Jieba's optional Paddle backend similarly includes its own neural weights.
    shutil.copytree(ROOT / venv / "lib" / version / "site-packages", packages,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "direct_url.json",
                                                  "tests", "pip", "pip-*.dist-info", "lingua",
                                                  "lingua_language_detector-*", "lac_small",
                                                  "en_core_web_sm*", "*.onnx", "*.safetensors",
                                                  "*.gguf", "*.ckpt", "*.pt", "toy.model"))
    if encoder:
        # Upstream looks for the POS tagger under tokenizers and tries to download
        # it at every startup, even when installed in the proper taggers directory.
        pipeline = packages / "speech_to_speech/s2s_pipeline.py"
        text = pipeline.read_text().replace("tokenizers/averaged_perceptron_tagger_eng",
                                            "taggers/averaged_perceptron_tagger_eng")
        pipeline.write_text(text)
        # MLX Audio defaults to a separate upstream repo for voice tensors.
        # The downloaded MLX checkpoint already contains the complete voice set.
        kokoro = packages / "mlx_audio/tts/models/kokoro/kokoro.py"
        kokoro.write_text(kokoro.read_text().replace("prince-canuma/Kokoro-82M",
                                                     "mlx-community/Kokoro-82M-bf16"))
    relocate(runtime, targets)
    run(runtime / "bin/python", "-I", "-B", "-c",
        "import sys, ssl, pathlib; assert all(pathlib.Path(p).is_relative_to(sys.argv[1]) for p in sys.path)", runtime)


def build_icon(resources):
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale, suffix in ((1, ""), (2, "@2x")):
                icon = iconset / f"icon_{size}x{size}{suffix}.png"
                run("sips", "-Z", str(size * scale), ROOT / "macos/AppIcon.png", "--out", icon)
        run("iconutil", "-c", "icns", iconset, "-o", resources / "AppIcon.icns")
        shutil.copy2(iconset / "icon_128x128.png", resources / "web/app-icon.png")


def build(app):
    contents = app / "Contents"
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    (contents / "MacOS").mkdir()
    info = plistlib.loads((ROOT / "macos/Info.plist").read_bytes())
    targets = {tuple(map(int, info["LSMinimumSystemVersion"].split(".")))}
    for name in ("bridge.py", "run_pipeline.py", "piper_handler.py", "pipeline_captions.py",
                 "latency_trace.py", "LICENSE"):
        shutil.copy2(ROOT / name, resources)
    shutil.copytree(ROOT / "web", resources / "web", ignore=shutil.ignore_patterns(".DS_Store"))
    build_icon(resources)
    copy_runtime(".venv", resources / "runtime", targets, encoder=True)
    copy_runtime(".venv-omni", resources / "omni", targets)
    shutil.copy2(ROOT / "macos/model_setup.py", resources)
    run("swiftc", "-parse-as-library", "-O", "-target", "arm64-apple-macos26.2",
        "-module-cache-path", BUILD / "swift-cache", ROOT / "macos/App.swift",
        "-o", contents / "MacOS/InplaceTranslation")
    # Homebrew bottles can require a newer OS than the Swift front end.
    info["LSMinimumSystemVersion"] = ".".join(map(str, max(targets)))
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    print("Signing and verifying", NAME, "for macOS", info["LSMinimumSystemVersion"], flush=True)
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--strict", app)


if __name__ == "__main__":
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as stage:
        app = Path(stage) / NAME
        build(app)
        output = BUILD / NAME
        if output.exists():
            output.rename(Path(stage) / "previous.app")
        app.rename(output)
        print("Built", output)
