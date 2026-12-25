# In-place Translation: technical and operations guide

For the Mac app and first-run setup, start with the
[README](README.md). This guide keeps the implementation notes, projector captions, tuning
advice, benchmarks, troubleshooting, unattended operation, model storage, and test details.

One laptop listens to the speaker, translates EN↔ZH locally, and broadcasts the
translated voice as an MP3 stream with live subtitles. Phones join by scanning a QR code —
no app, just a browser tab. Speech processing stays on the Mac.

```
                   ┌─▶ ffmpeg ─▶ /stream.mp3 ─┐
mic ─▶ bridge.py ──┼─▶ /subs (subtitles) ─────┴─▶ phones on the local network
       │           └─▶ /admin ──────────────────▶ you, on this Mac only
       │
       └─ spawns: run_pipeline.py (speech-to-speech serve)
                    cascade:  VAD → Whisper → translator → Kokoro
                    omni:     VAD → Qwen3-Omni ─────────→ Kokoro
```

`bridge.py` starts the pipeline, so there is one thing to run and one page to drive it.

Both streams come off the same pipeline: the audio deltas become the MP3, the transcripts
become the subtitles. Listeners can use either — audio on headphones, or text only, which
also covers deaf listeners and anyone the TTS voice doesn't work for.

`speech-to-speech` is a *conversational* agent: VAD cuts the speech into turns, the LLM
"replies", TTS speaks the reply. We keep all of that and only change the system prompt so
the "reply" is a translation. `bridge.py` adds the part it has no concept of: one speaker,
many listeners.

The **omni** engine is the same pipeline with the recogniser removed: the turn's audio goes
straight into a model that hears, and the translation comes back as text for the same voice to
speak. It is opt-in and experimental — `experiments/README.md` has the measurements and the
three things that had to be worked around, including the small proxy `bridge.py` serves at
`/omni/v1` to make the pipeline and the audio model agree on where instructions go.

## Hardware

Apple Silicon only. Everything runs through MLX; there is no CUDA path here.

| | |
|---|---|
| Minimum | M1/M2 with **16 GB** unified memory — Whisper + Qwen3-4B + Kokoro is the default stack; its models download at ~4 GB, plus runtime caches |
| Comfortable | M2 Pro / M4 with **24–32 GB**, which buys you the 8 B translator |
| Larger models | **64 GB+** for the 35 B translator or the optional Omni engine |
| Disk | ~6 GB: 4 GB of models plus a 1.8 GB virtualenv. The 35 B translator adds 37.7 GB, and the omni engine another 38.8 GB |

Use power for sustained sessions. A nearby microphone works well for an individual
speaker. In a larger venue, use a close microphone or a USB interface connected
to a mixer to reduce background chatter, ventilation noise, and feedback.

## Setup

The [Mac app](macos/README.md) includes its runtimes. The following steps are for
running from source.

```bash
brew install ffmpeg python@3.12
cd ~                                    # not Documents, Desktop or Downloads — see below
git clone https://github.com/nullbotnone/inplace-translation
cd inplace-translation
python3.12 -m venv .venv && source .venv/bin/activate
pip install speech-to-speech==1.0.0 'misaki[zh]' segno piper-tts  # misaki[zh] is Kokoro's
                                                  # Chinese voices, piper-tts is the CPU
                                                  # voice engine; segno draws the QR code
```

The omni engine is optional and needs a second environment, because `mlx-vlm` pulls a newer
mlx than the pipeline is pinned to. Skip this unless you want it:

```bash
python3 -m venv .venv-omni
.venv-omni/bin/pip install mlx-vlm
.venv-omni/bin/hf download mlx-community/Qwen3-Omni-30B-A3B-Instruct-8bit   # 38.8 GB
```

**Prefer somewhere outside Documents, Desktop and Downloads.** macOS protects those three
folders, so the first run there triggers a permission prompt for Terminal that somebody has to
approve. Anywhere else in your home folder needs no permissions at all.

To move an existing checkout, move the folder and rebuild the environment, since a virtualenv
hard-codes its own path:

```bash
mv ~/Documents/inplace-translation ~/inplace-translation && cd ~/inplace-translation
rm -rf .venv && python3.12 -m venv .venv && source .venv/bin/activate
pip install speech-to-speech==1.0.0 'misaki[zh]' segno piper-tts  # quick: wheels are cached
```

Approving the Terminal prompt works just as well; moving the folder simply means there is no
prompt to explain to whoever runs it next.

**Use Python 3.12, not whatever `python3` points at.** `misaki`, which Kokoro's text
processing pulls in, publishes nothing for 3.13 or newer. On a 3.13+ venv pip cannot resolve
it, backtracks through every `speech-to-speech` release looking for one that does not need it,
and finally prints a `ResolutionImpossible` wall of text that names fourteen versions and
never says the word "Python". The one line that matters in it is:

```
Additionally, some packages in these conflicts have no matching distributions
available for your environment:
    misaki
```

If you hit that, `rm -rf .venv` and rebuild it with `python3.12`. `start.sh` checks the
version at startup so it cannot bite you twice.

**One pipeline at a time.** The bridge starts `run_pipeline.py` only if nothing is already
listening on port 8765, and otherwise attaches to what is there — which is what lets you
restart the bridge without waiting for the models to load again. The cost is that a stray
pipeline from another window is the one your audio goes through, whatever it was configured
for. If that copy exits, the bridge now says `[error] the pipeline closed the connection`
rather than sitting there claiming to translate.

**Stop also cancels startup.** You can press it while the console says Starting, including
while the models load or the bridge connects. A late connection from that start cannot reopen
the microphone. Restart shuts down the previous session before starting a replacement; it
waits for shutdown, not for the new models to load.

macOS will ask Terminal for microphone permission the first time `bridge.py` runs. If the
prompt never appears, grant it by hand in System Settings → Privacy & Security → Microphone.

## Run

**Double-click `Start Translation.command` in Finder.** A Terminal window opens, everything
starts, and the console appears in your browser on its own. Leave the window open; closing it
stops the translation and frees the memory the models were holding. Nobody needs to type
anything.

macOS will ask for the microphone the first time, and for folder access if the project sits
somewhere protected. Both prompts come from Terminal, which can actually display them — an
app bundle cannot, which is why this is a `.command` and not a `.app`.

If the project arrived as a downloaded zip rather than a `git clone`, macOS may refuse it with
*"cannot be opened because it is from an unidentified developer"*. Right-click the file once
and choose **Open**, and it will not ask again.

From a terminal, the same thing:

```bash
./start.sh
```

That is the whole thing. It launches the pipeline, waits for the models to load, starts the
broadcast, and prints the listener URL and a QR code. Then open the console:

**http://localhost:8000/admin**

The console is where everything gets configured, so you should rarely need this guide again.
It reads 简 / 繁 / EN and has a day/night toggle in the corner, both remembered between
sessions:

- **Languages** sets the spoken language and the translation language. The 简/繁/EN
  switcher changes only the console's wording. Changing the spoken language requires
  restarting the recogniser. The target language and its voice restart together
  automatically. Select **Auto-detect English or Chinese** when the speaker switches
  languages. A fixed language works better for names and short phrases.
  Detection is limited to these
  two languages, so Mandarin that the recogniser would otherwise have called Japanese still
  comes through as Chinese. The recogniser can turn a cough or the PA's hum into a long
  repetition ("wires, wires, wires, ...") or a known short noise transcription ("你 erst",
  "várias"). The pipeline drops those before translation and logs `!! dropped a transcription
  of noise`. A dictionary miss alone no longer drops a turn, so short names and mixed-language
  phrases can reach the captions.
  There is no 简体/繁體 choice, because listeners are hearing audio and the distinction only
  exists in writing. It shows up in the subtitles, so request Traditional characters
  in the glossary with *Write all Chinese in Traditional characters (繁體).*
- **Microphone** — choose the input and watch the meter while someone talks.
  It shows the peak over approximately half a second. During pauses the console shows
  **Listening**. After ten quiet seconds, it suggests checking the selected input if
  someone is speaking. Switching inputs takes effect immediately. Use **Rescan devices**
  for a headset paired after opening the console. The app remembers devices by name.
  If a device disconnects the bridge tries to reopen it or use the system default.
- **Listeners** — the QR code to hold up or print, and a count of how many phones are actually
  connected right now.
- **Translation quality** — the engine, the language model, the voice, how much context to
  keep, how long a pause ends a sentence, and how much voice to buffer before playing. Most
  need a restart and the console says so when it matters; the voice buffer applies at once.
  The bridge tells each phone exactly where its MP3 connection began in the continuous audio
  stream, so uneven MP3 and subtitle delivery cannot move a pop-up away from its voice. It
  also excludes silent PCM at the head and tail of each generated utterance from subtitle
  timing. Within the audible sentence, Chinese is revealed by character and English by
  approximate syllable timing; exact phoneme timestamps are not available from the voices.
  Choosing the omni engine greys out the three settings it does not use — the spoken language,
  the language model and the sentence history. The optional topic works with both engines.
- **Glossary** — edit it in the browser. Saved changes apply to the very next sentence, no
  restart, because the prompt is rebuilt per session update.
- **Live transcript** — what was heard and what was said, as it happens.

If FFmpeg exits, the console shows **Text only** while translation continues. Listeners can
read captions without waiting for audio. Press **Restart** to retry FFmpeg and restart the
translation pipeline. If audio is still unavailable, check `translation.log` for the encoder error.
Once audio is back, listeners who see **Try audio again** can use it without reloading the page.

Open the operator console on the same Mac using the local HTTP address shown at startup.
The bridge rejects operator requests from the LAN, and browser writes must come from the same
local address and port as the console. The listener and projector pages still work over the LAN.
These checks protect against browser requests from other sites; they do not isolate untrusted
programs running on the Mac.

The bridge gives the Omni pipeline a separate, temporary credential when it launches the child.
That credential works only for the local Omni proxy, not for browser controls. The bridge starts
its model server on loopback. If you start that server separately, bind it to `127.0.0.1` too.
If an old Omni pipeline survives an unexpected bridge exit, stop it before restarting the bridge
so the new pipeline receives the new credential.

### Measuring caption latency

Set `SERMON_LATENCY_TRACE=1` on launch to add `latency` JSON records to `translation.log`. They contain
monotonic nanoseconds, stage names, and opaque turn, source, and response IDs, not transcripts.
This does not suppress existing transcript logging. Join steps by turn and revision through
Whisper and Qwen, then by response key through synthesis, lead release and the encoder. The
`translation:` prefix identifies that same response key in bridge and browser events. Add
`?timings=1` to the listener or projector URL to see browser-local presentation times in its
console. Browser milliseconds and the server's monotonic nanoseconds have different origins.

In a warm offline loopback replay, the same 62 matched turns from the first 140 seconds of
[Mandarin John 3](https://publicdomainaudiobibles.com/content/mp3/WCB/JHN03.htm) used 80 ms PCM
packets with Whisper large-v3-turbo, Qwen3-4B and English Kokoro. Figures start from an acoustic-end
estimate near the VAD boundary, not from manual phoneme alignment:

| Endpoint | Before p50 / p95 | After p50 / p95 |
| --- | ---: | ---: |
| First English caption emitted by the bridge | 816 / 1,017 ms | 634 / 731 ms |
| First audible PCM received by the bridge | 718 / 913 ms | 702 / 839 ms |

Within the after replay, first English preceded its own serial transcript by 160 ms median
(303 ms p95). A separate 21-turn comparison used Mandarin John 3 mixed with
[recorded café ambience](https://commons.wikimedia.org/wiki/File:Cafe_ambiance.ogg) and
[ASCEND](https://huggingface.co/datasets/CAiRE/ASCEND) Mandarin and code-switched clips. In that
smaller replay, caption p50 improved from 803 to 651 ms, but p95 rose from 1,474 to 1,768 ms.
Every early caption still beat its own serial transcript by at least 67 ms in the after run.

Across both replays, caption p50/p95 went from 814/1,267 ms to 639/791 ms. All 83 final English
transcripts matched. No voice setting changed; PCM timing variation is not a measured playback
improvement. These loopback replays do not establish room acoustics, Wi-Fi, long uninterrupted
speech, or iPhone and Android playback.

### Testing the built app in both directions

Quit the app after downloading Essentials. Run `python3 tests/benchmark_translation.py`
from the project root on a Mac with the Samantha and Tingting voices. Add `--noise` to
mix in repeatable white noise at a 15 dB signal-to-noise ratio. The test feeds six English
and six Mandarin phrases through the microphone callback in real time, using the app's
local models. It checks for key facts, missing or duplicate turns, differences between
projector and final text, and audio underruns. Review the printed translations too.
These short examples cannot establish general translation accuracy.

On the same Mac with Qwen3 4B and Kokoro, a clean replay before and after switching to
32 ms capture blocks and sending early translations to both displays gave these medians.
Time starts at the last audible input sample. The measurements exclude model loading,
UI rendering, projector reading time, network buffering and device playback.

| Event at the bridge | Before | After |
| --- | ---: | ---: |
| First translation sent to the console | 766 ms | 527 ms |
| First translation sent to the projector | 636 ms | 527 ms |
| First audible synthesized samples received | 630 ms | 578.5 ms |

All 12 clean phrases and their noisy versions passed the key fact checks and produced
the same translations as the baseline. No audio underruns were detected. The slowest
first console translation in the final clean run took 695 ms. Test with recordings
from your own environment to assess accents, overlapping speech and room noise.

### Captions over the slides

`/captions` shows translations in large white type on black. The local cascade sends committed
sentences in either language before voice synthesis, even if earlier speech is queued.
Pieces of the same translation advance every five seconds. A new translation replaces
waiting pieces once the current piece has appeared for 2.5 seconds. If that time has
already elapsed it appears immediately. The phone transcript keeps every line. With audio
on, new translations still follow the MP3 playhead.
The projector clears after 20 seconds of silence. It starts empty, and stays empty after a reconnect, until
the next sentence: earlier lines are never replayed onto the slides. Tick **Show original** to put the sentence it translates
above it in smaller grey type; the browser remembers the choice. **Float captions** opens it in a Document
Picture-in-Picture window, which stays above everything, a fullscreen PowerPoint slideshow
included, on macOS and Windows. It opens as a strip 80% of the width of the screen it starts on, the widest Chrome allows,
and every time at that size rather than wherever it was last dragged to. Drag it onto the
projector screen and widen it there if needed;
the text keeps one steady size, set by the window's height (two lines of translation, plus the
original's line when shown). Only a sentence too long to fit at that size shrinks, rather than
losing its beginning.

1. In **Chrome or Edge** on the presentation computer, open the caption page *before* starting
   the slideshow:
   - on this Mac: skip the page and click **Pop out captions** under *Projector captions* in the console's
     Listeners card, which floats the captions straight away (its **Show original** box
     applies to them too). That window closes with the console tab, so leave the console open.
     The card also shows the caption address for another computer.
   - on another computer: **https://&lt;this Mac's address&gt;:8443/captions**, the address the
     console shows under the button. Floating windows need a secure origin, so the bridge
     serves the captions over HTTPS on port 8443 as well, with a certificate it makes for
     itself in `tls/` on first start (phones stay on plain HTTP). The browser warns about the
     certificate the first time: choose **Advanced**, then **Proceed**. That is all it needs;
     nothing has to be installed. The `chrome://flags` insecure-origin
     exception does not work for this: Chrome opens the window and shuts it at once.
2. Click **Float captions** and drag the strip to the bottom of the projector screen.
3. Start the slideshow. The window stays on top. Closing it puts the captions back in the tab.

The certificate is made again if this Mac's address changes, and the other computer then has
to click **Proceed** again; reserving the address in the router avoids that. The
floating window is opaque and has a thin title bar; that is the
browser's, not this page's. Firefox and Safari do not support it.

Settings are stored in `config.json` next to the script. You can edit that file instead if you
prefer. If it cannot be read as a JSON object, the console starts with defaults. When only
individual settings are invalid, the console keeps the valid values and uses defaults for the
rest. The console warns you to review the settings before starting, and `translation.log` gives the
reason or names the affected settings. Startup leaves the original file untouched. If you want
to keep it after saving a setting in the console, make a copy first: saving replaces the file
with a complete, validated version.

## Running it without you

To have it come up by itself, install the **LaunchAgent** — an agent, not a daemon, because
microphone access is granted per logged-in user and a root daemon can never get it:

```bash
sed "s|__DIR__|$PWD|g" com.church.sermon-translate.plist \
    > ~/Library/LaunchAgents/com.church.sermon-translate.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.church.sermon-translate.plist
```

The agent does not read your shell profiles. If FFmpeg is not already on `PATH`,
`start.sh` finds it in `/opt/homebrew/bin`, the default Homebrew location on Apple
Silicon. An existing agent uses the same `start.sh` on its next start; you do not
need to reinstall its plist for this fallback.

```bash
tail -f translation.log                                               # what it's doing
launchctl kickstart -k gui/$(id -u)/com.church.sermon-translate  # restart it
launchctl bootout gui/$(id -u)/com.church.sermon-translate       # stop it for good
```

Four things to get right on a Mac that nobody logs into before an event:

- **Run `./start.sh` by hand once first** and grant the microphone prompt. Under launchd the
  prompt is easy to miss, and a denied mic looks exactly like silence in the room.
- **Turn on automatic login** (System Settings → Users & Groups). A LaunchAgent starts at
  login, so a Mac sitting at the login screen is running nothing.
- **Stop it sleeping** (System Settings → Lock Screen → never; Displays → prevent sleep when
  the display is off). `caffeinate -i` covers idle sleep, not a scheduled or lid-close sleep.
- **It stays loaded between sessions.** `KeepAlive` keeps the models in memory all week so
  the event needs no warm-up. If that Mac has other jobs, drop `KeepAlive` and `RunAtLoad` and start it
  with `launchctl kickstart` instead.

## Tuning that actually matters

All of this lives in the console; the notes below are why each one is there.

- **Engine** defaults to Whisper, a translator, and a voice engine. The experimental
  Omni engine translates directly from audio. It needs a 64 GB+ Mac and, for source
  installations, the second environment described above. See
  [the measurements](experiments/README.md).
- **Topic** gives both engines a short description of the subject. Clear the field for
  general translation. The console saves up to 160 characters in `config.json` when
  you press Return or leave the field. Changes apply to the next utterance.
- **Glossary** supplies preferred names and terms. Paste the terms you need into the
  console and save. A line starting with `#` is a private note. Each utterance includes
  the other lines, so long lists slow translation and can distract the audio model.
  The [general example](web/glossary.example.txt) and [optional list of Bible book names](examples/bible-books.txt)
  are starting points. The app uses no specialized vocabulary by default.
- **Direction** is fixed for all listeners. Automatic recognition can identify speech in
  either language. The cascade skips passages already in the target language.
- **Language model** applies to the cascade. Start with Qwen3 4B. Try 8B with 24 GB
  of memory or Qwen3.6 35B-A3B with 64 GB if you need more accurate terminology.
  Check for backlog warnings after switching models.
- **Context** — cascade only. 2 sentences keeps pronouns and topic consistent without letting
  an hour of speech fill the context window. Drop to 0 if the model starts chatting back. The
  omni engine always runs at 0: given previous turns it starts answering the conversation
  rather than translating it.
- **Pause before translating** — if the speaker pauses mid-sentence and gets chopped, raise it
  to around 300 ms so clauses stay together.
- **Voice engine** — Kokoro is the default: eight Mandarin voices, twenty American English
  ones, and it keeps up with the speaker as long as the translator leaves it room. Piper is
  the one to switch to when it does not. Piper runs on the CPU, so unlike the other two it
  never waits for the translator to let go — and during translation the translator often has it.
  One sentence of English, on this Mac:

  | | Piper | Kokoro |
  |---|---|---|
  | GPU idle | 0.049 s | 0.077 s |
  | GPU busy | 0.051 s | 0.553 s |

  Idle they are the same engine; busy is the one that matters. It costs quality: Piper's
  Chinese is flatter than Kokoro's and its English is a shade more mechanical. It also costs
  the least memory of the three, and its voices are ~60 MB each rather than a model in the
  Hugging Face cache.

  Five English voices, and one Chinese one — 华言, female. Piper's other two Mandarin voices
  read pinyin through g2pW, which is `pip install 'piper-tts[zh]'` and a 113 MB download on
  top, so they are not offered.

  Qwen3-TTS sounds better than either and is the slowest; switch to it if the room can spare
  the speed, and back if `!! backlog, dropping audio` appears.
- **Voice** — Kokoro and Piper; Qwen3-TTS has one voice of its own and the setting greys out.
  Kokoro offers eight Mandarin voices and twenty American English ones, female and male;
  Piper five English and one Chinese. The list follows what
  listeners hear, because a voice comes with the phonemiser for its own language and an
  American voice handed Chinese text reads it as the words "Chinese letter", once per
  character. Changing what listeners hear therefore changes the voice too, and needs a
  restart — the prompt can change mid-session, a loaded voice cannot.
- **Voice buffer** — an MLX voice and the translator take turns on the one GPU, so the voice
  arrives in gusts. The bridge buffers this much of it before playing, which is heard as
  delay rather than as stuttering. It is also pure delay on every turn, so the default is
  400 ms, which is a floor rather than an estimate: a session that never needs more never
  pays for it, and one that does is given it. Raise it if the audio chops, lower it if the
  voice lags behind the speaker; tune it by ear.
  You do not have to catch it by ear, and you do not have to fix it by hand. A turn is
  several sentences, and the translator writes each one only as the one before it is being
  spoken; when it takes longer than the buffer holds, the voice runs out in the middle of the
  utterance. The bridge notices, says `!! the voice ran out mid-sentence; buffering 650 ms`,
  and keeps the extra buffer until a run of turns shows it is no longer needed. Your setting
  is the floor it starts from, so lowering it stays worth doing — it just cannot cost you a
  stuttering voice for the rest of the session.

  Listeners' phones add a delay of their own — a browser buffers a second or two while it
  joins the stream. The listener page keeps at least 1.25 s of that audio as protection
  against uneven wifi, and only speeds up when it has more than that to spare — 6% fast, or
  10% when it is more than two seconds clear of the reserve. If playback ever does run dry,
  the reserve grows by half a second (up to 3 s) for the rest of the session.
  Below half a second it plays 3% slower to bridge a short delivery gap without stopping in
  the middle of a sentence. Subtitle reveal follows the audio clock, so the cushion does not
  put the words ahead of the voice.

  The translation is written far faster than it can be spoken — a sentence that takes five
  seconds to say is generated in a fraction of one — so a subtitle published the moment it
  existed runs seconds ahead of the voice reading it. Each line is therefore booked against
  the position in the audio stream where its own sentence begins, and published when the
  voice reaches it: measured against a live pipeline, that is between 3 and 11 seconds
  earlier in the stream than the moment the text arrived, plus the tenth of a second the
  encoder and the socket take to hand those bytes to a listener. Nothing queued means nothing
  to wait for, so the first sentence after a pause is not held back at all.

  What the speaker said is not held at all — nothing is reading it out, and it is the first
  sign on screen that the room is being heard. Only the translation waits for its voice, and
  by the time it arrives the speaker is a sentence or two further on. Each line therefore
  carries the heard line it translates, and the page files it directly under that line rather
  than at the bottom: the pair stays together, and the newest heard sentence keeps the three
  dots until its own translation lands. A turn spoken as several sentences stacks them under
  it in the order they were said.

  A heard line also grows. Whisper does not transcribe a turn once: it transcribes what it
  has so far, then the whole thing again as the speaker keeps going, correcting earlier
  words on the way. Each pass arrives as a finished transcription of its own, so a single
  sentence would fill the transcript four times over. For both directions of cascade
  captions, each input item keeps its own heard-line ID so its translation cannot attach to
  a different turn. Other flows reuse the ID for recognisable revisions of the same turn.

  Three dots pulse below the latest heard line while the phone waits for its translation.
  When the speaker is already using the target language, the bridge marks the line
  so the phone skips the waiting indicator.

  The phone holds each line until playback reaches the point where that line is audible.
  This is not inferred from packet arrival: the MP3 handler records the global CBR stream
  position of the first bytes sent to each audio connection and sends that origin privately
  to the matching subtitle connection. Each translated line carries its position on the
  bridge's continuous PCM clock, including silence between turns and a measured 69 ms
  MP3 codec delay. Connections start on complete 216-byte frames. The difference maps it
  directly into `audio.currentTime`, so separate MP3/SSE network bursts, a rebuffer, catch-up
  playback, startup, and reconnects cannot move one line independently of its voice.
  If a subtitle reader falls behind enough to fill its queue, the bridge closes that
  response instead of draining stale messages. A blocked socket write times out after
  five seconds. The browser reconnects automatically and receives new captions.

  TTS engines can also put silent PCM around a sentence. The bridge finds the first and last
  audible samples and uses those bounds for the line's start and reveal duration; generated
  silence therefore cannot put the pop-up ahead of speech or stretch its words. The phone
  reveals Chinese by character and English by approximate syllable, including punctuation
  pauses, clocked by the audio rather than the wall. These are still not phoneme timestamps,
  so timing inside a sentence is approximate. With audio off, text and recent backlog appear
  whole as soon as they arrive.

## What this is not

- **It lags about a second, plus the phone.** Turn-based: nothing is translated until the
  speaker pauses, then recognition, translation, the voice, and the voice buffer all stack
  up. Measured on a recorded talk from last speech to the first audio leaving the pipeline:
  about 1 s on the cascade, 0.4–0.7 s on omni. The phone's own MP3 buffer adds more on top and
  is not included in those numbers. Allow extra time for questions and answers. Tell
  listeners to use headphones and not to expect lip-sync.
- **Word-level subtitle timing is approximate.** Sentence onset is tied to audible PCM and
  the phone's exact MP3 stream origin. Inside the sentence, Chinese is spread by character
  and English by approximate syllable. Those are not phoneme timestamps, so an individual
  word may still appear slightly early or late. With audio off, each subtitle is shown in
  full as soon as it arrives.
- **A speaker who never pauses will drift.** Nothing is translated until a pause, so a run of
  speech with no gaps in it is held whole: measured on 18 s of continuous speech, the first
  translated word reached the listener at 20 s. Normal speech pauses between sentences and
  costs about a second; this is the tail, not the common case.

  The pipeline's `--max_speech_ms` looks like the fix and is not. It does split a long run, but
  each forced split supersedes the one before it, and the earlier fragments are dropped as
  stale: on that same 18 s sample it produced 1.9 s of audio for 20 s of speech — one sentence
  out of six. Leave it at its default. Past 20 s of backlog `bridge.py` drops audio and resyncs
  to live, so a listener hears a gap rather than an ever-growing delay.
- **Accuracy varies.** Check names, quantities, and specialized terminology before
  quoting the transcript. Review glossary entries when switching subjects.
- **Omni is experimental.** Recorded tests have exposed problems such as answering
  a question, repeating a long glossary, and adding a role label. Keep the default
  cascade available as a fallback.

## Where the models live

The first run downloads about 4 GB into your home directory, not into the project folder,
so deleting the repo reclaims none of it. Switching the translator in the console downloads
that model too, the first time you select it: the 8B is 4.6 GB, the 35B is 37.7 GB and the omni
engine's model is 38.8 GB, and none of them replaces what is already there. The omni model lands
in the same cache even though it runs from `.venv-omni`.

| | |
|---|---|
| `~/.cache/huggingface/hub` | recognition, translation and voice models, ~4 GB, plus any translator or voice engine you switched to |
| `~/.cache/torch/hub` | Silero voice activity detection, a few MB |
| `~/.cache/piper-voices` | Piper's voices, ~60 MB each, downloaded the first time one is selected |

To clear them, activate this project's environment and remove them by name:

```bash
source .venv/bin/activate
hf cache ls                    # what is cached, and how big

hf cache rm model/mlx-community/Qwen3-4B-Instruct-2507-4bit \
            model/mlx-community/whisper-large-v3-turbo \
            model/mlx-community/Kokoro-82M-bf16

# only if you switched the translator or the voice engine in the console, or ran
# a version that used Smart Turn; hf cache ls above shows which you actually have
hf cache rm model/mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-6bit \
            model/mlx-community/Qwen3-8B-4bit \
            model/mlx-community/Qwen3.6-35B-A3B-8bit \
            model/mlx-community/Qwen3-Omni-30B-A3B-Instruct-8bit \
            model/pipecat-ai/smart-turn-v3

hf cache prune                 # half-finished downloads

# remove one Piper voice and its required config, if you switched to Piper and back
rm -f ~/.cache/piper-voices/zh_CN-huayan-medium.onnx \
      ~/.cache/piper-voices/zh_CN-huayan-medium.onnx.json
```

**Do not just `rm -rf ~/.cache/huggingface`.** That directory is shared by every Hugging Face
tool on the Mac and very likely holds models belonging to your other work. Run `hf cache ls`
first, and add `--dry-run` to preview what a removal would take. Once removed, the next start
downloads them again and the console sits on "starting" until it finishes.

## Self-check

```bash
python3 tests/test_bridge.py   # pacing, listener eviction, subtitle fan-out, config validation,
                               # clean shutdown on TERM/HUP, console refuses the LAN, the mic
                               # watchdog, and the prompt and proxy the omni engine needs
python3 tests/test_audio_backlog.py  # first fresh PCM block and subtitle timing after a drop
python3 tests/test_subtitle_stream.py  # HTTP subtitle eviction, reconnect, and blocked writes
python3 tests/check_operator_http.py  # browser writes, LAN restrictions and Omni authorization
python3 tests/test_lifecycle.py        # stop during load and connect; overlapping restarts
python3 tests/check_pages.py   # every label in 简/繁/EN, both themes complete, no dead ids, the
                               # theme toggle always flips, and the console script runs against both
                               # engines (needs node)
```

The lifecycle check uses a loopback console and stand-ins for model readiness, the
WebSocket, and the microphone. To check actual translation, start the pipeline and read
`translation.log`, where every transcript and its translation is printed as it happens.
