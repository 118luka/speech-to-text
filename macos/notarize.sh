#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

for name in MACOS_CERTIFICATE_BASE64 MACOS_CERTIFICATE_PASSWORD APPLE_ID APPLE_TEAM_ID APPLE_APP_PASSWORD; do
  if [[ -z "${!name:-}" ]]; then
    echo "::error::Missing GitHub Actions secret $name."
    exit 1
  fi
done

umask 077
work="$(mktemp -d)"
keychain="$work/signing.keychain-db"
cleanup() {
  security delete-keychain "$keychain" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

keychain_password="$(openssl rand -hex 32)"
security create-keychain -p "$keychain_password" "$keychain"
security set-keychain-settings -lut 7200 "$keychain"
security unlock-keychain -p "$keychain_password" "$keychain"
printf '%s' "$MACOS_CERTIFICATE_BASE64" | base64 --decode > "$work/certificate.p12"
security import "$work/certificate.p12" -k "$keychain" -P "$MACOS_CERTIFICATE_PASSWORD" -T /usr/bin/codesign
rm -f "$work/certificate.p12"
security set-key-partition-list -S apple-tool:,apple: -s -k "$keychain_password" "$keychain" >/dev/null
security list-keychains -d user -s "$keychain" "$HOME/Library/Keychains/login.keychain-db"

identity="$(security find-identity -v -p codesigning "$keychain" |
  awk '/"Developer ID Application:/ {print $2; exit}')"
if [[ -z "$identity" ]]; then
  echo "::error::The imported P12 does not contain a valid Developer ID Application identity."
  exit 1
fi

xcrun notarytool store-credentials speech-to-text --keychain "$keychain" \
  --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD"
unset MACOS_CERTIFICATE_BASE64 MACOS_CERTIFICATE_PASSWORD APPLE_ID APPLE_TEAM_ID APPLE_APP_PASSWORD keychain_password

MACOS_CODESIGN_IDENTITY="$identity" bash macos/build.sh
app='dist/Speech to Text.app'
ditto -c -k --sequesterRsrc --keepParent "$app" "$work/submission.zip"
if xcrun notarytool submit "$work/submission.zip" --keychain "$keychain" \
    --keychain-profile speech-to-text --wait --timeout 20m --output-format json > "$work/submission.json"; then
  status="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["status"])' "$work/submission.json")"
else
  status="Failed"
fi
if [[ "$status" != Accepted ]]; then
  submission="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("id", ""))' "$work/submission.json" 2>/dev/null || true)"
  if [[ -n "$submission" ]]; then
    xcrun notarytool log "$submission" --keychain "$keychain" --keychain-profile speech-to-text || true
  fi
  echo "::error::Apple notarization did not return Accepted."
  exit 1
fi
xcrun stapler staple "$app"
xcrun stapler validate "$app"
spctl --assess --type execute --verbose=2 "$app"
