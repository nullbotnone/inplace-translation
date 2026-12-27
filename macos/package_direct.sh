#!/usr/bin/env bash
# Build, sign (Developer ID + Hardened Runtime), package (.dmg), and optionally notarize
# Inplace Translation for direct distribution outside the Mac App Store.
#
# Usage:
#   ./macos/package_direct.sh \
#     --sign "Developer ID Application: Your Name (TEAMID)" \
#     [--notary-profile "notary-inplace"] \
#     [--version 1.0.1] [--build-number 4]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SIGN=""
NOTARY_PROFILE=""
VERSION=""
BUILD_NUMBER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --sign)           SIGN="$2"; shift 2 ;;
    --notary-profile) NOTARY_PROFILE="$2"; shift 2 ;;
    --version)        VERSION="$2"; shift 2 ;;
    --build-number)   BUILD_NUMBER="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -z "$SIGN" ]]; then
  echo "Error: --sign 'Developer ID Application: ...' is required." >&2
  echo "Run 'security find-identity -v -p codesigning' to list installed Apple signing certificates." >&2
  exit 2
fi

ARGS=(--direct --dmg --sign "$SIGN")
[[ -n "$VERSION" ]] && ARGS+=(--version "$VERSION")
[[ -n "$BUILD_NUMBER" ]] && ARGS+=(--build-number "$BUILD_NUMBER")

"$ROOT/.venv/bin/python" "$ROOT/macos/build.py" "${ARGS[@]}"

DMG="$ROOT/build/InplaceTranslation.dmg"
echo ""
if [[ -n "$NOTARY_PROFILE" ]]; then
  echo "Submitting $DMG for Apple notarization (profile: $NOTARY_PROFILE)…"
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  echo "Stapling notarization ticket…"
  xcrun stapler staple "$DMG"
  xcrun stapler validate "$DMG"
  echo "Checking Gatekeeper assessment:"
  spctl -a -t open --context context:primary-signature -v "$DMG"
else
  echo "Skipping notarization (no --notary-profile given)."
  echo "To notarize later:"
  echo "  xcrun notarytool submit \"$DMG\" --keychain-profile <PROFILE> --wait"
  echo "  xcrun stapler staple \"$DMG\""
fi

echo ""
echo "SHA-256:"
shasum -a 256 "$DMG"
