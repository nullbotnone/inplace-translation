# In-place Translation

Live English ↔ Chinese sermon translation over church Wi-Fi. One Apple Silicon Mac
listens to the sound desk, translates locally, and sends synchronized voice and
subtitles to visitors' phones. Listeners scan a QR code and use their phone browser.
Speech stays on the local network.

## What you need

- An Apple Silicon Mac with at least 16 GB of unified memory (macOS 27.2 or later for this build)
- About 8 GB of free space for the app and default models
- Internet access during the first setup and when choosing new models
- A USB audio interface connected to the sound desk
- Church Wi-Fi that the Mac and listeners' phones can both join

Plug the Mac into power. A line feed from the sound desk will work much better than
the built-in microphone.

## Install the Mac app

Drag **In-place Translation.app** to Applications and open it. The app includes
the operator console, Python runtimes, and FFmpeg. Choose a download on first launch.

- **Download Essentials** needs about 4 GB and covers English ↔ Chinese translation
  with Whisper, Qwen3 4B, and all Kokoro voices. Other models download when selected.
- **Download All Models** needs about 90 GB and also prepares Qwen3 8B, Qwen3.6 35B,
  Omni, Qwen3-TTS, and every Piper voice for offline use.

The app checks existing caches and downloads missing files. You can cancel and retry.
To change the selection later, choose **Translation → Choose Models on Next Launch**
and reopen the app. Allow microphone and local network access when macOS asks.

The app saves settings, glossary, caption certificate, and `sermon.log` under
`~/Library/Application Support/In-place Translation/`. Use **Translation → Open Data
Folder** to find them. To bring settings over from the Terminal version, quit both
and copy `config.json` and `glossary.txt` there. The app reuses the standard model
caches. Run one translator at a time on the Mac.

To build the app from this repository, see the [Mac build instructions](macos/README.md).
The [technical guide](TECHNICAL_GUIDE.md) covers the Terminal and launchd options.

## Use it on Sunday

1. Connect the USB audio interface and join the church Wi-Fi.
2. Open **In-place Translation.app** in Finder.
3. Wait for the console to report that translation is running.
4. Choose the microphone, spoken language, listener language, model, and voice.
5. Speak into the input and confirm that the level meter and live transcript move.
6. Let listeners scan the QR code and press **Listen live** on their phones.

Keep the console open during the service. Closing its window or quitting the app
stops translation and releases the models.

## What listeners receive

The listener page provides translated MP3 audio and live subtitles. The bridge finds
the audible portion of every generated sentence and gives each phone its exact place
in the continuous audio stream. This keeps each translation with its voice even when
the phone buffers, catches up, or receives audio and subtitle packets at different
times.

Sentence timing is synchronized; word timing is approximate because the voice engines
do not provide phoneme timestamps. Chinese reveals by character and English by
approximate syllable timing. With audio off or paused, committed English from the local
cascade appears before voice synthesis. Resuming audio keeps the transcript and synchronizes
new translations to playback.

## Captions on the projector

The room can read along without a phone. In the console's Listeners card, **Pop out
captions** opens a strip that stays on top of a fullscreen slideshow and shows only the
newest translation, with the original above it if you tick **Show original**. The room
already hears the preacher, so committed English from the local cascade goes to the projector
before voice synthesis. The projector shows the current translation’s sentences in order.
A newer translation replaces older waiting pieces, not the phone transcript. A displayed piece
stays until five seconds on screen or 2.5 seconds after a newer translation arrives, whichever comes first.
Drag the strip onto the projector screen and size it there.

The Mac app has a floating captions window. On a separate presentation computer,
use Chrome or Edge to open the `https://` caption
address shown under the button. The [technical guide](TECHNICAL_GUIDE.md#captions-over-the-slides)
covers the certificate prompt.

## Settings that matter most

- **Microphone:** select the sound-desk input and confirm activity on the meter.
- **Languages:** name the spoken language when possible; automatic detection is useful
  only for genuinely bilingual speech.
- **Glossary:** add ministry names, people's names, and preferred Bible wording. Changes
  apply to the next sentence without restarting.
- **Model:** the default 4B model fits a 16 GB Mac. Larger models improve difficult names
  and Bible references but require more memory.
- **Voice engine:** Kokoro is the default. Piper uses the CPU and is useful when GPU
  contention causes gaps. Qwen3-TTS offers higher quality at lower speed.
- **Voice buffer:** start with 400 ms. The bridge automatically raises it after a voice
  underrun and gradually lowers the extra buffer after stable turns.

Most model or voice changes require a restart; the console tells you when. Microphone,
glossary, target language, and voice-buffer changes apply live where possible. If the
console shows **Text only**, captions still work. Use **Restart** to retry the audio encoder.

## Important limits

- Translation begins after the preacher pauses, so it is unsuitable for rapid dialogue.
- Small local models can mistranslate theological language. This is an accessibility aid,
  not the sermon of record.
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
open the [technical guide](TECHNICAL_GUIDE.md) and check `sermon.log`.

## Licence

[Apache License 2.0](LICENSE), copyright 2026 Jie Li. You may use, modify, and
redistribute this project, including in a commercial setting, provided you keep the
notice and state your changes. It comes with no warranty. The models,
`speech-to-speech`, and the voice engines carry their own licences; check those before
redistributing anything built on them.
