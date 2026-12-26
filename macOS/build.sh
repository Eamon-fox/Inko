#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="build/声笺.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/VoiceInk.iconset
cp Info.plist "$app/Contents/"
plutil -lint "$app/Contents/Info.plist"
if [ -f brand.png ]; then
for n in 16 32 128 256 512; do
    sips -z "$n" "$n" brand.png --out "build/VoiceInk.iconset/icon_${n}x${n}.png" >/dev/null
    sips -z "$((n*2))" "$((n*2))" brand.png --out "build/VoiceInk.iconset/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns build/VoiceInk.iconset -o "$app/Contents/Resources/VoiceInk.icns"
fi
swiftc -swift-version 5 -target arm64-apple-macos14.0 -O Engine.swift Desktop.swift Paste.swift Hints.swift Corrections.swift App.swift main.swift -o "$app/Contents/MacOS/VoiceInk"
codesign --force --sign - --identifier local.voiceink.mac "$app"
codesign --verify --strict "$app"
"$app/Contents/MacOS/VoiceInk" --test-recording-limit
"$app/Contents/MacOS/VoiceInk" --test-hints
"$app/Contents/MacOS/VoiceInk" --test-clipboard
if [ "${1:-}" = "--stage" ]; then exit 0; fi
ditto "$app" "$HOME/Applications/声笺.app"
codesign --verify --strict "$HOME/Applications/声笺.app"
