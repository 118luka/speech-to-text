#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo "This app must be built on macOS." >&2
  exit 1
fi
APP="${1:-build/Speech to Text.app}"
mkdir -p "$APP/Contents/MacOS"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Speech to Text</string>
<key>CFBundleDisplayName</key><string>Speech to Text</string>
<key>CFBundleIdentifier</key><string>com.speechtotext.macos</string>
<key>CFBundleExecutable</key><string>SpeechToText</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSMicrophoneUsageDescription</key><string>Das Mikrofon wird für dein Diktat benötigt.</string>
<key>NSSpeechRecognitionUsageDescription</key><string>Die Spracherkennung wandelt dein Diktat auf diesem Mac in Text um.</string>
</dict></plist>
PLIST
swiftc -O -target "$(uname -m)-apple-macosx13.0" macos/SpeechToText.swift -o "$APP/Contents/MacOS/SpeechToText" -framework AppKit -framework AVFoundation -framework Speech
codesign --force --deep --sign - "$APP"
echo "Built: $APP"
