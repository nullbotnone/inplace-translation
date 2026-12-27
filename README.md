# Inplace Translation

Translate live speech between English and Mandarin Chinese on an Apple Silicon Mac.
Use it for a lecture, a team meeting, a conference, or a community event. The app
shows a bilingual transcript, floats captions over slides, and streams translated
audio and subtitles to listeners who scan a QR code. Speech processing stays on the Mac.

## What you need

- An Apple Silicon Mac with at least 16 GB of unified memory (macOS 27.0 or later for this build)
- About 8 GB of free space for the app and default models
- Internet access during the first setup and when choosing new models
- A microphone or audio interface
- A shared local network if you want listeners to join on their phones

Use the Mac microphone in a quiet space. For a large room, connect a close microphone
or take a direct feed from the venue's mixer. Plug the Mac into power for long sessions.

## Install the Mac app

**[Version 1.0.1](https://github.com/nullbotnone/inplace-translation/releases/tag/v1.0.1)**
fixes a problem where the interpreter sometimes answered a question instead of
translating it. It also uses spaCy's built-in sentence rules, so setup no longer
needs a separate NLTK `punkt_tab` download.

Download [**InplaceTranslation.dmg**](https://github.com/nullbotnone/inplace-translation/releases/latest/download/InplaceTranslation.dmg)
from the [project website](https://slashai.app/inplace-translation/) or
[GitHub Releases](https://github.com/nullbotnone/inplace-translation/releases) (signed and
notarized—no App Store required). Open the disk image, drag **InplaceTranslation.app** to
Applications, and open it. The app includes the operator console, Python runtimes, and an
MP3 encoder. Choose a download on first launch.

- **Download Essentials** needs about 4 GB and covers English ↔ Chinese translation
  with Whisper, Qwen3 4B, and all Kokoro voices. Other models download when selected.
- **Download All Models** needs about 90 GB and also prepares Qwen3 8B, Qwen3.6 35B,
  Omni, and Qwen3-TTS for offline use.

The app checks existing caches and downloads missing files. You can cancel and retry.
To change the selection later, choose **Translation → Choose Models on Next Launch**
and reopen the app. Allow microphone and local network access when macOS asks.

The app saves settings, glossary, caption certificate, and `translation.log` under
`~/Library/Containers/app.slashai.inplace-translation/Data/Library/Application Support/InplaceTranslation/`. Use **Translation → Open Data
Folder** to find them. To bring settings over from the Terminal version, quit both
and copy `config.json` and `glossary.txt` there. The sandboxed app stores downloaded
models inside its own container; use **Translation → Clear Downloaded Models…** to
remove them. Run one translator at a time on the Mac.

The app checks for a newer release at launch and from **Inplace Translation → Check for
Updates…**. Direct downloads check GitHub Releases and open the download page; the App Store
version opens the App Store to install updates.

To build the app from this repository, see the [Mac build instructions](macos/README.md).
The [technical guide](TECHNICAL_GUIDE.md) covers the Terminal and launchd options.

To support development, choose **Help → Support Inplace Translation** where available,
or visit [GitHub Sponsors](https://github.com/sponsors/Artlands) or
[PayPal](https://www.paypal.com/paypalme/lijie0416).

## Start a session

1. Open **InplaceTranslation.app** and allow microphone access.
2. Choose **Spoken language** and **Translate to** under **Languages**.
3. Optionally enter a **Topic**, such as `Battery design workshop`. Press Return or
   click outside the field to save it. The topic helps the model interpret words
   with several meanings, such as “cell”. Leave it blank for general translation.
4. Select the microphone and speak a sentence. Check the level meter and live transcript.
5. For a shared session, have listeners join the same network, scan the QR code,
   and tap **Listen live**. Headphones help prevent feedback.

Keep the console open while translating. Quitting stops the microphone and releases
the models. Anyone who can reach the listener address on the local network can hear
the stream and read the captions. The local log also contains transcripts.

## What listeners receive

The listener page provides translated MP3 audio and live subtitles. The bridge finds
the audible portion of every generated sentence and gives each phone its exact place
in the continuous audio stream. This keeps each translation with its voice even when
the phone buffers, catches up, or receives audio and subtitle packets at different
times.

Sentence timing is synchronized; word timing is approximate because the voice engines
do not provide phoneme timestamps. Chinese reveals by character and English by
approximate syllable timing. With audio off or paused, the local cascade shows both
English and Mandarin translations before voice synthesis. Resuming audio keeps the transcript and synchronizes
new translations to playback.

## Captions on the projector

In **Floating captions**, open **Caption appearance** to preview the text
size, weight, alignment, colors, and background opacity. **Show original**
adds the source sentence above its translation. Changes apply immediately,
including to an open window. **Reset appearance** restores the default style.

Click **Pop out captions**. In the Mac app, the strip floats above slides
without a title bar. Drag anywhere on the text to move it or drag an edge to
resize. Hover to reveal **×** in the upper right. **⌘W** and **Escape** also
close the active strip. The app remembers its size and position.

On a separate presentation computer, open the caption address in Chrome or Edge
and use **Appearance** in that tab. The [technical guide](TECHNICAL_GUIDE.md#captions-over-the-slides)
covers the certificate prompt, browser controls, and caption timing.

## Use a glossary

Choose a **Glossary preset** and click **Add terms**. Combine presets or
remove entries you don't need, then click **Save glossary**. Changes apply
from the next sentence. Adding a preset skips terms already in your draft.

The [nine included glossaries](web/glossaries.json) cover meetings and projects,
software and AI, academic research, school and campus, healthcare visits, finance
and accounting, travel and transit, manufacturing and engineering, and church
and Bible study. Each contains 12 English–Chinese pairs. None is active by default.

Write your own two-way pairs with English first, for example `pilot project ↔ 试点项目`.
The app reverses these pairs when translating into English. One-way entries
such as `pilot project -> 试点项目` stay as written. Lines beginning with `#` are
notes. Clear the editor and save to turn off the glossary.

## Settings that matter most

- **Microphone:** select the active input and confirm activity on the meter.
- **Languages** work best when you select the spoken language. Use **Swap languages**
  to reverse a fixed language pair. Automatic detection is useful for bilingual speech.
- **Topic and glossary** apply from the next sentence and persist between sessions.
  Clear them when switching subjects. You can also paste terms from the
  [general example](web/glossary.example.txt) and [optional Bible book names](examples/bible-books.txt).
- **Model** defaults to Qwen3 4B on a 16 GB Mac. Larger models require more memory.
- **Voice engine:** Kokoro is the default. Qwen3-TTS offers higher quality at lower
  speed. The Terminal version also supports Piper on the CPU when GPU contention causes gaps.
- **Voice buffer:** start with 400 ms. The bridge automatically raises it after a voice
  underrun and gradually lowers the extra buffer after stable turns.

The console tells you when a model change requires a restart.
Changing the target language reloads the voice automatically. If the console shows **Text only**, captions still work. Use **Restart** to retry the audio encoder.

## Important limits

- Translation begins after the speaker pauses, so it is unsuitable for rapid dialogue.
- Check names, figures, and technical terms before relying on the transcript.
- Very long speech without pauses increases delay. A backlog over 20 seconds is dropped
  from the queue and playback buffer so listeners can return to live audio. Captions for
  the dropped speech still appear, without audio timing.
- The experimental audio-in engine requires a 64 GB Mac and an additional large model.

## More documentation

- [Technical and operations guide](TECHNICAL_GUIDE.md)—hardware choices, advanced setup,
  unattended startup, every console setting, projector captions, tuning, troubleshooting,
  model cleanup, and implementation details
- [Audio-in engine experiments](experiments/README.md)—measurements and setup notes for
  Qwen3-Omni
- [Public project page](https://slashai.app/inplace-translation/)—a friendly overview in
  Simplified Chinese, Traditional Chinese, and English

## Check the installation

```bash
python3 tests/check_macos_app.py       # after building, replays speech in both directions
python3 tests/check_app_update.py      # App Store version check and update prompt logic
python3 tests/test_model_setup.py      # model download coverage without network access
python3 tests/benchmark_translation.py  # quit the app first, requires Essentials
python3 tests/benchmark_translation.py --noise  # repeat with background noise
python3.12 tests/check_launch_agent.py  # uses installed Homebrew FFmpeg; no agent or microphone
python3 tests/test_bridge.py
python3 tests/test_audio_backlog.py
python3 tests/test_subtitle_stream.py
python3 tests/check_operator_http.py
python3 tests/test_lifecycle.py
python3 tests/check_pages.py
node tests/check_listener.js
node tests/check_console.js
node tests/check_captions.js
python3 tests/test_early_captions.py
python3 tests/test_settings.py
python3 tests/check_encoder_recovery.py  # uses macOS speech and FFmpeg, not a microphone or models
python3 tests/check_caption_pipeline.py  # in the installed speech-to-speech virtualenv
```

For ordinary use, the operator console is the manual. If something unusual happens,
open the [technical guide](TECHNICAL_GUIDE.md) and check `translation.log`.

## Licence

[Apache License 2.0](LICENSE), copyright 2026 Jie Li. You may use, modify, and
redistribute this project, including in a commercial setting, provided you keep the
notice and state your changes. It comes with no warranty. The models,
`speech-to-speech`, and the voice engines carry their own licences; check those before
redistributing anything built on them.
