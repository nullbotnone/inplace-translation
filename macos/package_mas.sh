#!/usr/bin/env bash
# Build, sign, and package In-place Translation as a Mac App Store .pkg.
#
# Usage:
#   ./macos/package_mas.sh \
#     --app-sign "Apple Distribution: Your Name (TEAMID)" \
#     --installer-sign "3rd Party Mac Developer Installer: Your Name (TEAMID)" \
#     --profile /path/to/Inplace_Translation_MAS.provisionprofile \
#     --version 1.0 --build-number 1
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_SIGN=""
INSTALLER_SIGN=""
PROFILE=""
VERSION=""
BUILD_NUMBER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app-sign)       APP_SIGN="$2"; shift 2 ;;
    --installer-sign) INSTALLER_SIGN="$2"; shift 2 ;;
    --profile)        PROFILE="$2"; shift 2 ;;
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

if [[ -z "$APP_SIGN" || -z "$INSTALLER_SIGN" || -z "$PROFILE" ]]; then
  echo "Error: --app-sign, --installer-sign, and --profile are required for Mac App Store packaging." >&2
  echo "Run 'security find-identity -v' to list installed Apple signing certificates." >&2
  exit 2
fi

if [[ ! -f "$PROFILE" ]]; then
  echo "Error: provisioning profile not found: $PROFILE" >&2
  exit 2
fi

ARGS=(--sign "$APP_SIGN" --installer-sign "$INSTALLER_SIGN" --profile "$PROFILE" --pkg)
[[ -n "$VERSION" ]] && ARGS+=(--version "$VERSION")
[[ -n "$BUILD_NUMBER" ]] && ARGS+=(--build-number "$BUILD_NUMBER")

"$ROOT/.venv/bin/python" "$ROOT/macos/build.py" "${ARGS[@]}"

PKG="$ROOT/build/InplaceTranslation.pkg"
echo ""
echo "Checking installer signature:"
pkgutil --check-signature "$PKG"
echo ""
echo "Next step: upload '$PKG' via Apple's Transporter app, or validate/upload via:"
echo "  xcrun altool --validate-package \"$PKG\" -t macos -u <APPLE_ID> -p <APP_SPECIFIC_PASSWORD>"
echo "  xcrun altool --upload-package \"$PKG\" -t macos -u <APPLE_ID> -p <APP_SPECIFIC_PASSWORD>"
