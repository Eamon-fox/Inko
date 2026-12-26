#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="build/声笺开发预览.app"
preview="$app/Contents/MacOS/VoiceInkPreview"
plist="$app/Contents/Info.plist"
sources=(Engine.swift Desktop.swift Paste.swift Hints.swift Corrections.swift App.swift Dev.swift)
for source in "${sources[@]}" dev.sh; do
    if [[ ! -x "$preview" || ! -f "$plist" || "$source" -nt "$preview" ]]; then
        mkdir -p "$app/Contents/MacOS"
        plutil -create xml1 "$plist"
        plutil -insert CFBundleIdentifier -string local.voiceink.preview "$plist"
        plutil -insert CFBundleExecutable -string VoiceInkPreview "$plist"
        plutil -insert CFBundleName -string 声笺开发预览 "$plist"
        plutil -insert CFBundlePackageType -string APPL "$plist"
        swiftc -swift-version 5 -target arm64-apple-macos14.0 "${sources[@]}" -o "$preview"
        break
    fi
done
open "$app"
