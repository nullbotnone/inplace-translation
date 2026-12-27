# Build Inplace Translation for Apple Silicon

Install Xcode Command Line Tools and Homebrew on the build Mac. From the repository root,
create the two environments below. The audio-in engine uses a different MLX version.
Skip those installation steps if both environments already have the packages.

```bash
brew install python@3.12 python@3.14 lame
python3.12 -m venv .venv
.venv/bin/python -m pip install speech-to-speech==1.0.0 'misaki[en,zh]' segno piper-tts
python3.14 -m venv .venv-omni
.venv-omni/bin/python -m pip install mlx-vlm==0.7.0
.venv/bin/python macos/build.py
```

The build creates `build/InplaceTranslation.app` with App Sandbox entitlements,
an LGPL `libmp3lame` audio encoder (`Contents/Helpers/inplace-mp3`), and signed
nested binaries. For direct website distribution (Developer ID + Hardened Runtime
`.dmg` and notarization), see [package_direct.sh](package_direct.sh). For Mac App Store
signing and `.pkg` packaging, see [APP_STORE.md](APP_STORE.md) and
[package_mas.sh](package_mas.sh).

To reproduce build 4, pass `--version 1.0.1 --build-number 4` to the direct
packaging script or `--version 1.0 --build-number 4` to the App Store script.
The direct app compares its version with the latest GitHub release tag.

Copy just that bundle to the destination Mac. The build prints the minimum macOS
version required by its native libraries. This build requires macOS 27.0 or newer.

On first launch, **Download Essentials** prepares speech detection, language data,
Whisper, Qwen3 4B, and all English and Mandarin Kokoro voices (about 4 GB).
**Download All Models** also fetches both larger translators, Omni, and Qwen3-TTS
(about 90 GB total). With Essentials, optional models
download when selected. To return to setup, choose **Translation → Choose Models
on Next Launch** and reopen the app.

Both translation backends in the Mac bundle split sentences locally using
spaCy's MIT-licensed rule-based sentencizer. They do not download or load
NLTK's pretrained Punkt models. The sandboxed app stores downloaded models,
the NLTK English tagger, Silero VAD, and English
pronunciation data inside its own container. Use **Translation → Clear Downloaded
Models…** to remove them, and check **Translation → Show Log** if a download fails.

**Help → Support Inplace Translation** opens GitHub Sponsors or PayPal in the
default browser. Contributions are optional and do not unlock app features.
The menu is available in direct builds and on the U.S. Mac App Store storefront.
App Store builds hide it when StoreKit cannot determine the storefront.

## Test

Run `.venv/bin/python tests/test_model_setup.py` to check download coverage and
incomplete model handling without network access.

With the app closed, run `python3 tests/check_macos_app.py` to test a relocated
copy with recorded speech. It checks for bundled weights, runs first-launch setup
for the default models, uses the bundled
runtime and a local listener, checks translated captions and audio in both
directions with the Software & AI glossary, and verifies the signature afterward.

## Icon

The build generates the Finder and Dock sizes from [AppIcon.png](AppIcon.png).
The console, listener page and browser tabs use the same 128-pixel icon from that set.
The original was created with the built-in ImageGen tool using this prompt.

> An elegant, minimal macOS app icon for live speech translation. One dark midnight teal squircle with smooth continuous rounded corners, floating on a transparent square canvas with equal 9% transparent margins. Straight-on, centered. Two offset overlapping, beautifully simple rounded speech bubbles, a cool glacier blue one behind at upper left, warm porcelain ivory in front at lower right, tails facing opposite sides. In the ivory bubble a tiny bold voice waveform of exactly five thick vertical midnight teal strokes with round caps, short-tall-tallest-medium-short. Crisp iconic silhouettes. Very subtle dimensionality of layered satin enamel, soft top-edge glint, delicate contact shadow, rich restrained color, legible at 32px. No text, letters, arrows, borders, badges, extra decorations or surrounding scene. A single square 1024x1024 app asset.
