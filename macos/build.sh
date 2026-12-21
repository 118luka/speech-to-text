#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo "This app must be built on macOS." >&2
  exit 1
fi
PYTHON="${PYTHON:-python3}"
build_metadata="$(mktemp -d)"
trap 'rm -rf "$build_metadata"' EXIT
git rev-parse HEAD > "$build_metadata/BUILD_REVISION"
gh_version=2.108.0
case "$(uname -m)" in
  arm64) gh_arch=arm64; gh_sha=1d64e18a3b08c9c22109179b4c7e71efee59851afdcf36a67f0dbedbb77dc509 ;;
  x86_64) gh_arch=amd64; gh_sha=6cbee34b495083414c5d24539741b1cd0628ac96f8ee1007ca205f1a4a3f50c4 ;;
  *) echo "Unsupported macOS architecture." >&2; exit 1 ;;
esac
gh_package="gh_${gh_version}_macOS_${gh_arch}"
gh_archive="$build_metadata/$gh_package.zip"
curl --silent --show-error --fail --location --retry 3 \
  "https://github.com/cli/cli/releases/download/v$gh_version/$gh_package.zip" --output "$gh_archive"
echo "$gh_sha  $gh_archive" | shasum -a 256 -c -
unzip -q "$gh_archive" -d "$build_metadata"
test -x "$build_metadata/$gh_package/bin/gh"
signing_options=()
if [[ -n "${MACOS_CODESIGN_IDENTITY:-}" ]]; then
  signing_options=(--codesign-identity "$MACOS_CODESIGN_IDENTITY")
fi
"$PYTHON" -m PyInstaller --noconfirm --windowed \
  --name 'Speech to Text' --osx-bundle-identifier 'com.speechtotext.desktop' \
  --add-data 'stt.qml:.' --add-data 'icons:icons' --add-data 'models:models' \
  --add-data 'stt-icon.png:.' --add-data 'VERSION:.' --add-data "$build_metadata/BUILD_REVISION:." \
  --add-binary "$build_metadata/$gh_package/bin/gh:tools" \
  --add-data "$build_metadata/$gh_package/LICENSE:tools" \
  --collect-all whisper --collect-all tiktoken --collect-all sounddevice \
  --collect-all onnxruntime --hidden-import pynput.keyboard._darwin \
  ${signing_options[@]+"${signing_options[@]}"} stt_qt.py
APP='dist/Speech to Text.app'
/usr/libexec/PlistBuddy -c 'Add :NSMicrophoneUsageDescription string Speech to Text needs microphone access for dictation.' "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Add :NSAppleEventsUsageDescription string Speech to Text uses System Events to paste your dictation.' "$APP/Contents/Info.plist"
# PyInstaller signs the nested code. Re-sign the outer bundle after editing its plist.
if [[ -n "${MACOS_CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --options runtime --timestamp --sign "$MACOS_CODESIGN_IDENTITY" "$APP"
else
  codesign --force --sign - "$APP"
fi
codesign --verify --deep --strict "$APP"
"$APP/Contents/Frameworks/tools/gh" --version
echo "Built: $APP"
