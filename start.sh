#!/bin/bash
# Starts everything. bridge.py owns the pipeline, the broadcast and the console.
# Run it by hand, or let launchd run it (see com.church.sermon-translate.plist).
set -eo pipefail
cd "$(dirname "$0")"

# Every line of translation.log carries the time it was written. launchd already points our output
# at that file; a run from Terminal or the .command shows it plain in the window and copies it
# there. Ctrl-C is ignored by tee and the stamper so they outlive the shutdown messages, and
# Python runs unbuffered, or lines reach the stamper -- and get its time -- minutes late.
stamp() { perl -MPOSIX -pe 'BEGIN { $| = 1; $SIG{INT} = "IGNORE" }
                            print strftime("%Y-%m-%d %H:%M:%S ", localtime)'; }
export PYTHONUNBUFFERED=1
if [ -t 1 ]; then
    exec > >(tee -ia >(stamp >> translation.log)) 2>&1
else
    exec > >(stamp) 2>&1
fi
echo "=== started ==="

# These two failures are otherwise a bash error or a Python traceback in translation.log,
# which is no help to whoever is standing at the Mac ten minutes before the event.
if [ ! -f .venv/bin/activate ]; then
    echo "No Python environment here yet. Set one up first:" >&2
    echo "    brew install python@3.12" >&2
    echo "    python3.12 -m venv .venv && source .venv/bin/activate" >&2
    echo "    pip install speech-to-speech==1.0.0 'misaki[zh]' segno piper-tts" >&2
    exit 1
fi
# misaki, which Kokoro's text processing needs, has no release for 3.13+. A venv built
# with a newer python fails at pip install with an unreadable ResolutionImpossible wall.
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] >= (3, 13))'; then
    echo "This environment is Python $(.venv/bin/python -V | cut -d' ' -f2); it has to be 3.12 or older." >&2
    echo "Rebuild it:  rm -rf .venv && python3.12 -m venv .venv" >&2
    exit 1
fi
# launchd does not load shell profiles. Export the fallback so the bridge sees it too.
if ! command -v ffmpeg >/dev/null && [ -x /opt/homebrew/bin/ffmpeg ]; then
    export PATH="$PATH:/opt/homebrew/bin"
fi
if ! command -v ffmpeg >/dev/null; then
    echo "ffmpeg is missing. Install it with:  brew install ffmpeg" >&2
    exit 1
fi

source .venv/bin/activate

# bridge.py has to run in the background: bash defers a trap until the current foreground
# command finishes, so with it in the foreground this cleanup could never run, and a TERM
# from launchd or the app left the models resident with the broadcast still live.
# `kill 0` is wrong here too - it would take our own parent down before it could report why.
child=""
cleanup() { [ -n "$child" ] && kill -TERM "$child" 2>/dev/null; }
trap cleanup EXIT INT TERM HUP      # HUP is what closing the Terminal window sends

caffeinate -i python3 bridge.py "$@" &
child=$!
wait "$child"
