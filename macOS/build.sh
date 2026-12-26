#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="build/Inko.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/Inko.iconset
cp ../shared/lab.txt "$app/Contents/Resources/lab.txt"
cp Info.plist "$app/Contents/"
plutil -lint "$app/Contents/Info.plist"
if [ -f brand.png ]; then
for n in 16 32 128 256 512; do
    sips -z "$n" "$n" brand.png --out "build/Inko.iconset/icon_${n}x${n}.png" >/dev/null
    sips -z "$((n*2))" "$((n*2))" brand.png --out "build/Inko.iconset/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns build/Inko.iconset -o "$app/Contents/Resources/Inko.icns"
fi
swiftc -swift-version 5 -target arm64-apple-macos14.0 -O Engine.swift Desktop.swift Setup.swift Paste.swift Hints.swift Corrections.swift App.swift main.swift -o "$app/Contents/MacOS/Inko"
codesign --force --sign - --identifier local.voiceink.mac "$app"
codesign --verify --strict "$app"
"$app/Contents/MacOS/Inko" --test-setup
"$app/Contents/MacOS/Inko" --test-model
"$app/Contents/MacOS/Inko" --test-recording-limit
"$app/Contents/MacOS/Inko" --test-hints
"$app/Contents/MacOS/Inko" --test-clipboard
if [ "${1:-}" = "--stage" ]; then exit 0; fi
# Avoid overwriting another app that happens to have the same display name.
target="$HOME/Applications/Inko.app"
if [[ -e "$target" && "$(plutil -extract CFBundleIdentifier raw "$target/Contents/Info.plist")" != local.voiceink.mac ]]; then
    echo 'Inko.app belongs to another application.' >&2
    exit 1
fi
ditto "$app" "$target"
codesign --verify --strict "$HOME/Applications/Inko.app"
