#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app="build/Inko Dev.app"
binary="$app/Contents/MacOS/InkoPreview"
plist="$app/Contents/Info.plist"
sources=(Engine.swift Desktop.swift Setup.swift Paste.swift Hints.swift Corrections.swift App.swift main.swift)
for source in "${sources[@]}" dev.sh Info.plist ../shared/lab.txt; do
    if [[ ! -x "$binary" || ! -f "$plist" || "$source" -nt "$binary" ]]; then
        mkdir -p "$app/Contents/MacOS"
        mkdir -p "$app/Contents/Resources"
        cp ../shared/lab.txt "$app/Contents/Resources/lab.txt"
        cp Info.plist "$plist"
        plutil -replace CFBundleIdentifier -string local.voiceink.preview "$plist"
        plutil -replace CFBundleExecutable -string InkoPreview "$plist"
        plutil -replace CFBundleName -string "Inko 开发版" "$plist"
        plutil -replace CFBundleDisplayName -string "Inko 开发版" "$plist"
        plutil -remove CFBundleIconFile "$plist"
        swiftc -D VOICEINK_DEV -swift-version 5 -target arm64-apple-macos14.0 "${sources[@]}" -o "$binary"
        codesign --force --sign - --identifier local.voiceink.preview "$app"
        break
    fi
done
codesign --verify --strict "$app"
if [[ "${1:-}" == "--check" ]]; then
    "$binary" --test-development
    "$binary" --test-setup
    "$binary" --test-model
    "$binary" --test-recording-limit
    "$binary" --test-hints
    "$binary" --test-clipboard
else
    open "$app"
fi
