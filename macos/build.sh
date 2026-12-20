#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo "This app must be built on macOS." >&2
  exit 1
fi
PYTHON="${PYTHON:-python3}"
build_metadata="$(mktemp -d)"
trap 'rm -f "$build_metadata/BUILD_REVISION"; rmdir "$build_metadata"' EXIT
git rev-parse HEAD > "$build_metadata/BUILD_REVISION"
"$PYTHON" -m PyInstaller --noconfirm --windowed \
  --name 'Speech to Text' --osx-bundle-identifier 'com.speechtotext.desktop' \
  --add-data 'stt.qml:.' --add-data 'icons:icons' --add-data 'models:models' \
  --add-data 'stt-icon.png:.' --add-data 'VERSION:.' --add-data "$build_metadata/BUILD_REVISION:." \
  --collect-all whisper --collect-all tiktoken --collect-all sounddevice \
  --collect-all onnxruntime --hidden-import pynput.keyboard._darwin \
  stt_qt.py
APP='dist/Speech to Text.app'
/usr/libexec/PlistBuddy -c 'Add :NSMicrophoneUsageDescription string Speech to Text needs microphone access for dictation.' "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Add :NSAppleEventsUsageDescription string Speech to Text uses System Events to paste your dictation.' "$APP/Contents/Info.plist"
# Set a Developer ID Application identity to produce a distributable signature.
# Notarization still requires an Apple Developer account and a separate submission.
codesign --force --deep --sign "${MACOS_CODESIGN_IDENTITY:--}" "$APP"
codesign --verify --deep --strict "$APP"
echo "Built: $APP"
