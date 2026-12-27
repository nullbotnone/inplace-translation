#!/usr/bin/env python3
"""Assemble, sign, and optionally package In-place Translation for Apple Silicon / Mac App Store."""
import argparse
import json
import os
import plistlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
NAME = "InplaceTranslation.app"
PKG_NAME = "InplaceTranslation.pkg"
DMG_NAME = "InplaceTranslation.dmg"
XCODE_DEV = Path("/Applications/Xcode.app/Contents/Developer")
MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
}


def dev_env():
    env = dict(os.environ)
    if XCODE_DEV.is_dir():
        env["DEVELOPER_DIR"] = str(XCODE_DEV)
    return env


def run(*args, env=None):
    subprocess.run(args, check=True, env=env)


def macho_kind(path: Path) -> str | None:
    """Return 'exec' for MH_EXECUTE binaries, 'lib' for other Mach-O files, or None."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as f:
            hdr = f.read(16)
    except OSError:
        return None
    if len(hdr) < 4:
        return None
    magic = hdr[:4]
    if magic not in MACHO_MAGICS:
        return None
    if len(hdr) >= 16 and magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        return "exec" if struct.unpack("<I", hdr[12:16])[0] == 2 else "lib"
    if len(hdr) >= 16 and magic in (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"):
        return "exec" if struct.unpack(">I", hdr[12:16])[0] == 2 else "lib"
    return "lib"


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
            elif line.strip().startswith("name ") and command and command.endswith("DYLIB"):
                yield binary, command, line.strip()[5:].split(" (offset")[0]


def relocate(pending, lib, targets):
    """Copy transitive Homebrew libraries into lib and point each Mach-O binary at its bundled copy."""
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
        # Re-apply an ad-hoc signature immediately so Python can run during the build sanity check.
        run("codesign", "--force", "--sign", "-", binary)


def find_lame():
    """Locate Homebrew's LGPL libmp3lame headers and dylib."""
    for prefix in (Path("/opt/homebrew/opt/lame"), Path("/opt/homebrew"), Path("/usr/local/opt/lame")):
        inc = prefix / "include/lame/lame.h"
        lib = prefix / "lib/libmp3lame.0.dylib"
        if inc.is_file() and lib.is_file():
            return prefix / "include", lib.resolve(strict=True)
    raise FileNotFoundError("LGPL libmp3lame not found. Install it with: brew install lame")


def build_mp3_encoder(contents, targets):
    """Compile the tiny LGPL libmp3lame helper into Contents/Helpers and bundle libmp3lame."""
    helpers = contents / "Helpers"
    frameworks = contents / "Frameworks"
    helpers.mkdir(parents=True, exist_ok=True)
    frameworks.mkdir(parents=True, exist_ok=True)

    include_dir, lame_src = find_lame()
    lame_dst = frameworks / "libmp3lame.0.dylib"
    shutil.copyfile(lame_src, lame_dst)
    lame_dst.chmod(0o755)
    run("install_name_tool", "-id", "@rpath/libmp3lame.0.dylib", lame_dst)
    run("codesign", "--force", "--sign", "-", lame_dst)

    helper = helpers / "inplace-mp3"
    env = dev_env()
    sdk = subprocess.check_output(["xcrun", "--show-sdk-path", "--sdk", "macosx"],
                                  text=True, env=env).strip()
    run("xcrun", "clang", "-O2", "-Wall", "-Wextra",
        "-target", "arm64-apple-macos26.2",
        "-isysroot", sdk,
        f"-I{include_dir}",
        str(ROOT / "macos/mp3_encoder.c"), str(lame_dst),
        "-Wl,-rpath,@executable_path/../Frameworks",
        "-o", str(helper), env=env)

    # Homebrew's libmp3lame links libmpg123, which the App Sandbox cannot load from /opt/homebrew.
    relocate([helper, lame_dst], frameworks, targets)
    run("codesign", "--force", "--sign", "-", helper)
    return helper


def patch_sentence_splitting(packages: Path):
    """Patch the staged dependency only. Fail if its startup or backend code changes."""
    speech = packages / "speech_to_speech"
    pipeline = speech / "s2s_pipeline.py"
    text = pipeline.read_text()
    punkt = '''try:
    nltk.data.find("tokenizers/punkt_tab")
except (LookupError, OSError):
    nltk.download("punkt_tab")
'''
    if text.count(punkt) != 1 or "punkt" in text.replace(punkt, ""):
        raise RuntimeError("Unexpected speech-to-speech tokenizer initialization")
    # The upstream tagger lookup incorrectly uses the tokenizers directory.
    text = text.replace(punkt, "").replace("tokenizers/averaged_perceptron_tagger_eng",
                                            "taggers/averaged_perceptron_tagger_eng")
    pipeline.write_text(text)
    llm = speech / "LLM"
    shutil.copy2(ROOT / "macos/sentence_splitter.py", llm / "sentence_splitter.py")
    for name in ("language_model.py", "base_openai_compatible_language_model.py"):
        backend = llm / name
        text = backend.read_text()
        old = "from nltk import sent_tokenize"
        if text.count(old) != 1:
            raise RuntimeError(f"Unexpected sentence tokenizer in {name}")
        backend.write_text(text.replace(old, "from .sentence_splitter import sent_tokenize"))


def copy_runtime(venv, runtime, targets, *, patch_s2s=False):
    print("Bundling", runtime.name, flush=True)
    python = ROOT / venv / "bin/python"
    prefix = Path(subprocess.check_output([python, "-c", "import sys;print(sys.base_prefix)"],
                                          text=True).strip())
    version = "python" + prefix.name
    (runtime / "bin").mkdir(parents=True)
    # Homebrew's bin/python is a wrapper that launches Python.app by its absolute path.
    shutil.copy2(prefix / "Resources/Python.app/Contents/MacOS/Python", runtime / "bin/python")
    stdlib = runtime / "lib" / version
    shutil.copytree(prefix / "lib" / version, stdlib,
                    ignore=shutil.ignore_patterns("site-packages", "sitecustomize.py", "__pycache__",
                                                  "test", "idlelib", "ensurepip", "libpython*.a",
                                                  "*.a", ".DS_Store"))
    packages = stdlib / "site-packages"
    # Exclude bundled model weights, test suites, static archives, and GPL packages
    # (espeak-ng, phonemizer, piper-tts, and opencv-python's GPL libx264/libx265)
    # so the Mac App Store bundle contains only permissive / LGPL components.
    shutil.copytree(ROOT / venv / "lib" / version / "site-packages", packages,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "direct_url.json",
                                                  "tests", "pip", "pip-*.dist-info", "lingua",
                                                  "lingua_language_detector-*", "lac_small",
                                                  "en_core_web_sm*", "*.onnx", "*.safetensors",
                                                  "*.gguf", "*.ckpt", "*.pt", "toy.model", "*.a",
                                                  "espeakng_loader", "espeakng_loader-*.dist-info",
                                                  "phonemizer", "phonemizer-*.dist-info",
                                                  "phonemizer_fork-*.dist-info",
                                                  "piper", "piper_tts-*.dist-info",
                                                  "cv2", "opencv_python-*.dist-info",
                                                  "protoc", "protoc-*"))
    if patch_s2s:
        patch_sentence_splitting(packages)
        # MLX Audio defaults to a separate upstream repo for voice tensors.
        # The downloaded MLX checkpoint already contains the complete voice set.
        kokoro = packages / "mlx_audio/tts/models/kokoro/kokoro.py"
        kokoro.write_text(kokoro.read_text().replace("prince-canuma/Kokoro-82M",
                                                     "mlx-community/Kokoro-82M-bf16"))
        # Move _get_misaki_espeak() inside the try/except so Kokoro English runs cleanly
        # on Misaki's MIT lexicons when GPL espeakng_loader/phonemizer are excluded.
        kpipe = packages / "mlx_audio/tts/models/kokoro/pipeline.py"
        old = (
            "        if lang_code in \"ab\":\n"
            "            en = _get_misaki_en()\n"
            "            espeak = _get_misaki_espeak()\n"
            "            try:\n"
            "                fallback = espeak.EspeakFallback(british=lang_code == \"b\")"
        )
        new = (
            "        if lang_code in \"ab\":\n"
            "            en = _get_misaki_en()\n"
            "            try:\n"
            "                espeak = _get_misaki_espeak()\n"
            "                fallback = espeak.EspeakFallback(british=lang_code == \"b\")"
        )
        ktext = kpipe.read_text()
        assert old in ktext, "Unexpected kokoro/pipeline.py layout for espeak fallback patch"
        kpipe.write_text(ktext.replace(old, new, 1))
    lib = runtime / "lib"
    relocate([*(runtime / "bin").iterdir(),
              *(p for p in lib.rglob("*") if p.suffix in (".so", ".dylib") and not p.is_symlink())],
             lib, targets)
    run(runtime / "bin/python", "-I", "-B", "-c",
        "import sys, ssl, pathlib; assert all(pathlib.Path(p).is_relative_to(sys.argv[1]) for p in sys.path)", runtime)


def build_icon(resources, min_os):
    """Compile AppIcon.appiconset with actool (Assets.car + AppIcon.icns) for Mac App Store."""
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        tmp_path = Path(tmp)
        xcassets = tmp_path / "Assets.xcassets"
        appiconset = xcassets / "AppIcon.appiconset"
        appiconset.mkdir(parents=True)
        (xcassets / "Contents.json").write_text(json.dumps({"info": {"author": "xcode", "version": 1}}))

        images = []
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = "@2x" if scale == 2 else ""
                filename = f"icon_{size}x{size}{suffix}.png"
                out = appiconset / filename
                run("sips", "-Z", str(size * scale), str(ROOT / "macos/AppIcon.png"), "--out", str(out))
                images.append({
                    "filename": filename,
                    "idiom": "mac",
                    "scale": f"{scale}x",
                    "size": f"{size}x{size}",
                })
        (appiconset / "Contents.json").write_text(json.dumps({
            "images": images,
            "info": {"author": "xcode", "version": 1},
        }, indent=2))
        shutil.copy2(appiconset / "icon_128x128.png", resources / "web/app-icon.png")

        env = dev_env()
        partial = tmp_path / "partial.plist"
        try:
            run("xcrun", "actool",
                "--compile", str(resources),
                "--platform", "macosx",
                "--minimum-deployment-target", min_os,
                "--app-icon", "AppIcon",
                "--output-partial-info-plist", str(partial),
                str(xcassets), env=env)
        except (FileNotFoundError, subprocess.CalledProcessError):
            # Fallback if full Xcode (actool) is unavailable on a CLT-only machine.
            iconset = tmp_path / "AppIcon.iconset"
            iconset.mkdir()
            for img in appiconset.glob("*.png"):
                shutil.copy2(img, iconset / img.name)
            run("iconutil", "-c", "icns", str(iconset), "-o", str(resources / "AppIcon.icns"))


def xcode_sdk_metadata():
    """Read Xcode & macOS SDK DT* keys required by App Store Connect validation."""
    env = dev_env()
    meta = {}
    try:
        meta["BuildMachineOSBuild"] = subprocess.check_output(
            ["sw_vers", "-buildVersion"], text=True).strip()
    except subprocess.CalledProcessError:
        pass

    if not XCODE_DEV.is_dir():
        return meta

    xcode_app = XCODE_DEV.parents[1]
    xcode_info = xcode_app / "Contents/Info.plist"
    xcode_ver = xcode_app / "Contents/version.plist"
    if xcode_info.is_file():
        info = plistlib.loads(xcode_info.read_bytes())
        if "DTXcode" in info:
            meta["DTXcode"] = info["DTXcode"]
    if xcode_ver.is_file():
        ver = plistlib.loads(xcode_ver.read_bytes())
        if "ProductBuildVersion" in ver:
            meta["DTXcodeBuild"] = ver["ProductBuildVersion"]

    try:
        sdk_path = Path(subprocess.check_output(
            ["xcrun", "--show-sdk-path", "--sdk", "macosx"], text=True, env=env).strip())
        sdk_settings = sdk_path / "SDKSettings.plist"
        if sdk_settings.is_file():
            sdk = plistlib.loads(sdk_settings.read_bytes())
            meta["DTCompiler"] = "com.apple.compilers.llvm.clang.1_0"
            meta["DTPlatformName"] = "macosx"
            if "Version" in sdk:
                meta["DTPlatformVersion"] = sdk["Version"]
            if "CanonicalName" in sdk:
                meta["DTSDKName"] = sdk["CanonicalName"]
        sdk_ver = sdk_path / "System/Library/CoreServices/SystemVersion.plist"
        if sdk_ver.is_file():
            sv = plistlib.loads(sdk_ver.read_bytes())
            if "ProductBuildVersion" in sv:
                meta["DTSDKBuild"] = sv["ProductBuildVersion"]
                meta["DTPlatformBuild"] = sv["ProductBuildVersion"]
    except subprocess.CalledProcessError:
        pass
    return meta


def parse_provisioning_profile(profile_path: Path):
    """Extract plist payload from a CMS-signed .provisionprofile."""
    raw = subprocess.check_output(["security", "cms", "-D", "-i", str(profile_path)])
    return plistlib.loads(raw)


def effective_app_entitlements(tmp_dir: Path, sandbox: bool, profile_plist: dict | None, bundle_id: str):
    if not sandbox:
        return None
    ent = plistlib.loads((ROOT / "macos/App.entitlements").read_bytes())
    if profile_plist:
        prof_ent = profile_plist.get("Entitlements", {})
        team_ids = profile_plist.get("TeamIdentifier", [])
        if "com.apple.application-identifier" in prof_ent:
            ent["com.apple.application-identifier"] = prof_ent["com.apple.application-identifier"]
        elif team_ids:
            ent["com.apple.application-identifier"] = f"{team_ids[0]}.{bundle_id}"
        if "com.apple.developer.team-identifier" in prof_ent:
            ent["com.apple.developer.team-identifier"] = prof_ent["com.apple.developer.team-identifier"]
        elif team_ids:
            ent["com.apple.developer.team-identifier"] = team_ids[0]
    out = tmp_dir / "App.effective.entitlements"
    out.write_bytes(plistlib.dumps(ent))
    return out


def codesign_with_retry(cmd, paths, *, attempts=4):
    """Run codesign with backoff so Apple's timestamp server rate limits don't abort the build."""
    for attempt in range(1, attempts + 1):
        result = subprocess.run([*cmd, *map(str, paths)])
        if result.returncode == 0:
            return
        if attempt == attempts:
            raise subprocess.CalledProcessError(result.returncode, [*cmd, *map(str, paths)])
        delay = 2 ** (attempt - 1)
        print(f"codesign transient failure (attempt {attempt}/{attempts}); retrying in {delay}s…", flush=True)
        time.sleep(delay)


def effective_helper_entitlements(tmp_dir: Path, sandbox: bool, hardened_runtime: bool):
    ent = {}
    if sandbox:
        ent.update(plistlib.loads((ROOT / "macos/Helper.entitlements").read_bytes()))
    if hardened_runtime:
        # Python's ctypes/libffi and ML runtimes allocate JIT / executable trampolines under Hardened Runtime.
        ent["com.apple.security.cs.allow-jit"] = True
        ent["com.apple.security.cs.allow-unsigned-executable-memory"] = True
    if not ent:
        return None
    out = tmp_dir / "Helper.effective.entitlements"
    out.write_bytes(plistlib.dumps(ent))
    return out


def sign_bundle(app: Path, identity: str, sandbox: bool, profile: Path | None, bundle_id: str,
                *, hardened_runtime: bool = False):
    """Sign all Mach-O binaries inside-out for App Sandbox / Mac App Store or Developer ID distribution."""
    contents = app / "Contents"
    use_timestamp = identity != "-"
    base_cmd = ["codesign", "--force", "--sign", identity]
    if use_timestamp:
        base_cmd.append("--timestamp")
    exec_cmd = list(base_cmd)
    if hardened_runtime and use_timestamp:
        exec_cmd.extend(["--options", "runtime"])

    profile_plist = None
    if profile:
        shutil.copy2(profile, contents / "embedded.provisionprofile")
        profile_plist = parse_provisioning_profile(profile)

    # Strip com.apple.quarantine (e.g. from browser-downloaded .provisionprofile) and other
    # extended attributes before signing — Apple ITMS-91109 rejects quarantined files.
    run("xattr", "-cr", str(app))

    main_bin = contents / "MacOS/InplaceTranslation"

    # Discover every Mach-O file inside the bundle (excluding the main executable, signed with the bundle).
    # Every MH_EXECUTE binary (python, inplace-mp3, torch_shm_manager, etc.) must carry
    # App Sandbox inherit entitlements to pass Apple ITMS-90296 validation.
    libraries = []
    helpers = []
    for path in sorted(contents.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path == main_bin:
            continue
        kind = macho_kind(path)
        if kind == "exec":
            helpers.append(path)
        elif kind == "lib":
            libraries.append(path)

    print(f"Signing {len(libraries)} native libraries and {len(helpers)} helper executables…", flush=True)
    for i in range(0, len(libraries), 40):
        codesign_with_retry(base_cmd, libraries[i:i + 40])

    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        tmp_path = Path(tmp)
        helper_ent = effective_helper_entitlements(tmp_path, sandbox, hardened_runtime and use_timestamp)
        for helper in helpers:
            cmd = list(exec_cmd)
            if helper_ent:
                cmd.extend(["--entitlements", str(helper_ent)])
            codesign_with_retry(cmd, [helper])

        app_ent = effective_app_entitlements(tmp_path, sandbox, profile_plist, bundle_id)
        cmd = list(exec_cmd)
        if app_ent:
            cmd.extend(["--entitlements", str(app_ent)])
        codesign_with_retry(cmd, [app])

    print("Verifying signature…", flush=True)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app))


def build(app: Path, args):
    contents = app / "Contents"
    resources = contents / "Resources"
    frameworks = contents / "Frameworks"
    resources.mkdir(parents=True)
    frameworks.mkdir(parents=True)
    (contents / "MacOS").mkdir()

    info = plistlib.loads((ROOT / "macos/Info.plist").read_bytes())
    if args.version:
        info["CFBundleShortVersionString"] = args.version
    if args.build_number:
        info["CFBundleVersion"] = args.build_number
    targets = {tuple(map(int, info["LSMinimumSystemVersion"].split(".")))}

    for name in ("bridge.py", "run_pipeline.py", "pipeline_captions.py",
                 "latency_trace.py", "LICENSE"):
        shutil.copy2(ROOT / name, resources)
    shutil.copytree(ROOT / "web", resources / "web", ignore=shutil.ignore_patterns(".DS_Store"))
    shutil.copy2(ROOT / "macos/model_setup.py", resources)

    build_mp3_encoder(contents, targets)
    copy_runtime(".venv", resources / "runtime", targets, patch_s2s=True)
    copy_runtime(".venv-omni", resources / "omni", targets)

    env = dev_env()
    sdk = subprocess.check_output(["xcrun", "--show-sdk-path", "--sdk", "macosx"],
                                  text=True, env=env).strip()
    swift_cache = BUILD / "swift-cache"
    if swift_cache.exists():
        shutil.rmtree(swift_cache)
    swift_flags = []
    if args.direct:
        swift_flags.append("-DDIRECT_DISTRIBUTION")
    run("xcrun", "swiftc", "-parse-as-library", "-O",
        *swift_flags,
        "-target", "arm64-apple-macos26.2",
        "-sdk", sdk,
        "-module-cache-path", str(swift_cache),
        str(ROOT / "macos/App.swift"),
        "-o", str(contents / "MacOS/InplaceTranslation"), env=env)

    # Homebrew bottles can require a newer OS than the Swift front end.
    min_os = ".".join(map(str, max(targets)))
    info["LSMinimumSystemVersion"] = min_os
    build_icon(resources, min_os)
    info.update(xcode_sdk_metadata())
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))

    hardened = args.direct or args.sign.startswith("Developer ID")
    mode = "direct / Hardened Runtime" if (hardened and args.sign != "-") else (
        "sandboxed" if args.sandbox else "unsandboxed"
    )
    print("Signing", NAME, "for macOS", min_os, f"({mode})", flush=True)
    sign_bundle(app, args.sign, args.sandbox, args.profile, info["CFBundleIdentifier"],
                hardened_runtime=hardened)


def package_pkg(app: Path, installer_sign: str, pkg_path: Path):
    cmd = ["productbuild", "--component", str(app), "/Applications"]
    if installer_sign:
        cmd.extend(["--sign", installer_sign])
    cmd.append(str(pkg_path))
    run(*cmd)
    print("Packaged", pkg_path, flush=True)


def package_dmg(app: Path, sign_identity: str, dmg_path: Path):
    if dmg_path.exists():
        dmg_path.unlink()
    with tempfile.TemporaryDirectory(dir=BUILD) as stage:
        stage_path = Path(stage)
        run("cp", "-cR", str(app), str(stage_path / app.name))
        (stage_path / "Applications").symlink_to("/Applications")
        run("hdiutil", "create",
            "-volname", "Inplace Translation",
            "-srcfolder", str(stage_path),
            "-ov",
            "-format", "ULMO",
            str(dmg_path))
    if sign_identity and sign_identity != "-":
        codesign_with_retry(["codesign", "--force", "--timestamp", "--sign", sign_identity], [dmg_path])
        run("codesign", "--verify", "--verbose=2", str(dmg_path))
    print("Packaged", dmg_path, flush=True)


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sign", default="-",
                    help="Codesigning identity (default: '-' ad-hoc; use 'Apple Distribution: ...' for MAS or 'Developer ID Application: ...' for direct)")
    ap.add_argument("--installer-sign", default="",
                    help="Installer signing identity ('3rd Party Mac Developer Installer: ...') to build a .pkg")
    ap.add_argument("--profile", type=Path, default=None,
                    help="Path to Mac App Store .provisionprofile to embed in Contents/embedded.provisionprofile")
    ap.add_argument("--version", default="", help="Override CFBundleShortVersionString (e.g. 1.0.0)")
    ap.add_argument("--build-number", default="", help="Override CFBundleVersion (e.g. 1)")
    ap.add_argument("--pkg", action="store_true", help="Also build build/InplaceTranslation.pkg")
    ap.add_argument("--dmg", action="store_true", help="Also build build/InplaceTranslation.dmg")
    ap.add_argument("--direct", action="store_true",
                    help="Build for direct website distribution (GitHub Releases update check + Hardened Runtime)")
    ap.add_argument("--no-sandbox", dest="sandbox", action="store_false",
                    help="Disable App Sandbox entitlements (local debugging only)")
    return ap.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.dmg and not args.profile:
        args.direct = True
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as stage:
        app = Path(stage) / NAME
        build(app, args)
        output = BUILD / NAME
        if output.exists():
            output.rename(Path(stage) / "previous.app")
        app.rename(output)
        print("Built", output)
    if args.pkg or args.installer_sign:
        package_pkg(output, args.installer_sign, BUILD / PKG_NAME)
    if args.dmg:
        package_dmg(output, args.sign, BUILD / DMG_NAME)
