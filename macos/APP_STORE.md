# Mac App Store Submission Guide

This guide covers everything needed to sign, package, validate, and submit **Inplace Translation** to the Mac App Store.

## 1. What Is Already Prepared in This Repository

- **App Sandbox & entitlements:**
  - [App.entitlements](App.entitlements): `app-sandbox`, `device.audio-input`, `network.client`, `network.server`.
  - [Helper.entitlements](Helper.entitlements): `app-sandbox` + `inherit` applied to bundled helper executables (`Contents/Helpers/inplace-mp3`, `Contents/Resources/runtime/bin/python`, `Contents/Resources/omni/bin/python`).
- **Bundle structure & inside-out signing:** [build.py](build.py) places `libmp3lame.0.dylib` under `Contents/Frameworks/`, the audio encoder helper under `Contents/Helpers/`, and the Python runtimes and assets under `Contents/Resources/`, then signs every Mach-O binary inside-out.
- **Asset Catalog & Xcode metadata:** [build.py](build.py) compiles `Assets.car` + `AppIcon.icns` via `actool` and injects Xcode SDK `DT*` keys, `LSApplicationCategoryType`, `ITSAppUsesNonExemptEncryption`, and `LSArchitecturePriority` (`arm64`) into `Info.plist`.
- **Guideline 2.5.1 (No Private APIs):** Removed private `WKWebView` `drawsBackground` KVC usage in [App.swift](App.swift).
- **Guideline 2.5.2 (No Runtime Code Downloads):**
  - Removed `*.py` from Hugging Face download patterns in [model_setup.py](model_setup.py).
  - Replaced `torch.hub.load("snakers4/silero-vad:master", ...)` with SHA-256 verified `silero_vad.jit` data-file loading in [model_setup.py](model_setup.py) and [run_pipeline.py](../run_pipeline.py).
  - Replaced wheel extraction onto `PYTHONPATH` with data-only spaCy extraction (explicitly excluding `.py`/`.pyc`/`.so`/`.dylib`) loaded via `spacy.load(data_dir)` in [run_pipeline.py](../run_pipeline.py).
- **LGPL Audio Encoder (Replaced GPL FFmpeg):** [mp3_encoder.c](mp3_encoder.c) links dynamically against LGPL `libmp3lame.0.dylib` instead of bundling Homebrew's GPL FFmpeg and `libx264`/`libx265` codecs.
- **Standard macOS Menus & Storage Management:** [App.swift](App.swift) provides standard `About`, `Check for Updates…`, `Hide`, `Hide Others`, `Show All`, `Window`, and `Help` (Guide + Privacy Policy) menus, an in-window first-launch model download UI, and **Translation → Clear Downloaded Models…** for sandboxed storage cleanup.
- **Privacy Policy:** Ready at [docs/privacy.html](../docs/privacy.html) (publish to `https://slashai.app/inplace-translation/privacy.html`).

---

## 2. Apple Developer Portal Prerequisites

1. Enroll in the **Apple Developer Program**.
2. In **Certificates, Identifiers & Profiles**:
   - **Identifiers:** Register an explicit App ID for `app.slashai.inplace-translation` (Platform: macOS).
   - **Certificates:** Create and install in your Mac's login Keychain:
     - **Apple Distribution** (signs the `.app` and embedded binaries)
     - **Mac Installer Distribution** (or **3rd Party Mac Developer Installer**; signs the `.pkg`)
   - **Profiles:** Create a **Mac App Store** distribution provisioning profile for `app.slashai.inplace-translation` and download it (e.g. `~/Downloads/Inplace_Translation_MAS.provisionprofile`).
3. Verify your installed identities:
   ```bash
   security find-identity -v
   ```
4. In **App Store Connect**, create a new macOS app record with Bundle ID `app.slashai.inplace-translation`.

---

## 3. Build, Sign, and Package the `.pkg`

```bash
./macos/package_mas.sh \
  --app-sign "Apple Distribution: Your Name (TEAMID)" \
  --installer-sign "3rd Party Mac Developer Installer: Your Name (TEAMID)" \
  --profile ~/Downloads/Inplace_Translation_MAS.provisionprofile \
  --version 1.0 \
  --build-number 4
```

Use a new build number for each upload. The direct download uses a separate
marketing version so GitHub update checks can detect a newer release.

Then validate and upload `build/InplaceTranslation.pkg` using Apple's **Transporter** app (recommended) or `xcrun altool`:

```bash
xcrun altool --validate-package "build/InplaceTranslation.pkg" -t macos \
  -u "<APPLE_ID>" -p "<APP_SPECIFIC_PASSWORD>"
xcrun altool --upload-package "build/InplaceTranslation.pkg" -t macos \
  -u "<APPLE_ID>" -p "<APP_SPECIFIC_PASSWORD>"
```

---

## 4. Licensing Audit: 100% GPL-Free Mac App Store Bundle

All GPL components have been removed from the Mac App Store app bundle:
- **FFmpeg (GPL)** → replaced with LGPL `libmp3lame` (`Contents/Frameworks/libmp3lame.0.dylib` + `Contents/Helpers/inplace-mp3`).
- **`espeak-ng`, `phonemizer`, and `piper-tts` (GPLv3)** → excluded from the bundled Python runtime. Kokoro English uses Misaki's MIT lexicons directly, Kokoro Mandarin uses `misaki.zh`, and Qwen3-TTS (Apache-2.0) remains available; Piper is automatically hidden from the app UI while remaining available in Terminal mode.
- **`opencv-python` (`cv2`, bundling GPL `libx264` & `libx265`)** → excluded from the `omni` runtime (~119 MB saved; unused by `Qwen3-Omni` audio translation).

Model weights downloaded on demand by the user are permissive (Whisper MIT, Qwen3 Apache-2.0, Kokoro Apache-2.0, Silero VAD MIT, spaCy `en_core_web_sm` MIT).

---

## 5. Minimum macOS Version Note

`build.py` sets `LSMinimumSystemVersion` to the highest `minos` required by any bundled Mach-O library (currently `27.0` after removing Homebrew FFmpeg). That is valid for Mac App Store submission on current macOS, but limits installs to macOS 27.0+. To target older Apple Silicon Macs (e.g. macOS 15+), build Python and native wheels against an older `MACOSX_DEPLOYMENT_TARGET` (or use `python-build-standalone` + standard PyPI arm64 wheels targeting macOS 14/15).

---

## 6. App Store Connect Metadata Checklist

- **Primary Category:** Productivity (Secondary: Utilities or Education)
- **Privacy Policy URL:** `https://slashai.app/inplace-translation/privacy.html` (deploy [docs/privacy.html](../docs/privacy.html) first)
- **Support URL:** `https://slashai.app/inplace-translation/`
- **App Privacy ("Nutrition Labels"):** Select **"Data Not Collected"** (all audio/transcript processing is on-device; no developer telemetry).
- **Export Compliance:** `ITSAppUsesNonExemptEncryption` is set to `false` in `Info.plist` (only standard HTTPS model downloads and local LAN TLS). Confirm during submission if prompted.
- **Screenshots (16:10 required for macOS):** Capture at `2880×1800` or `2560×1600` (or `1440×900` / `1280×800`) showing:
  1. Operator console with live bilingual transcript & audio meter
  2. Borderless floating captions overlaid on presentation slides
  3. Listener QR code & mobile subtitle view
  4. Glossary presets & Caption appearance customization
- **App Review Notes (copy & adapt):**
  > Inplace Translation runs on-device live English ↔ Mandarin Chinese speech translation on Apple Silicon Macs (16 GB+ unified memory recommended).
  >
  > 1. On first launch, click **Download Essentials (~4 GB)** to download the local Whisper, Qwen3 4B, and Kokoro model weights into the app's sandboxed container (requires internet access for the initial download; translation then runs offline).
  > 2. Allow **Microphone** access when prompted.
  > 3. Speak an English or Mandarin Chinese sentence to observe live transcription, translation, and synchronized floating captions (**Pop out captions**).
  > 4. Optional local-network listener mode: click the QR code URL on another device on the same LAN to hear translated MP3 audio and view live synced subtitles (requires **Local Network** permission).
  > 5. Downloaded models can be removed at any time via **Translation → Clear Downloaded Models…**.
