#!/bin/sh
# Usage: sh desktop/macos/build.sh [output directory]
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out=$root
if [ "$#" -gt 0 ]; then
    mkdir -p "$1"
    out=$(cd "$1" && pwd)
fi
dest="$out/OpenCoconut.app"
work=$(mktemp -d "$out/.opencoconut.XXXXXX")
trap 'rm -rf "$work"' EXIT
app="$work/OpenCoconut.app"
bundle="$app/Contents"
mkdir -p "$bundle/MacOS" "$bundle/Resources"
cp -X "$here/Info.plist" "$bundle/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $(cat "$root/VERSION")" "$bundle/Info.plist"
icon="$root/frontend/assets/OpenCoconut.icns"
if [ -f "$icon" ]; then
    cp -X "$icon" "$bundle/Resources/"
    /usr/libexec/PlistBuddy -c 'Add :CFBundleIconFile string OpenCoconut.icns' "$bundle/Info.plist"
fi

xcrun swiftc -O -swift-version 5 -parse-as-library -target "$(uname -m)-apple-macosx12.0" \
    -framework AppKit -framework WebKit "$here/App.swift" "$here/LocalService.swift" \
    -o "$bundle/MacOS/OpenCoconut"
/usr/bin/codesign --force --sign - --timestamp=none "$app"
/usr/bin/codesign --verify --strict "$app"

# Do not replace an unrelated app or leave a partial bundle on compiler failure.
if [ -e "$dest" ]; then
    id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist" || true)
    if [ "$id" != "io.github.yang-jiashu.opencoconut" ] || [ -L "$dest" ]; then
        printf '已有同名文件，未覆盖 %s\n' "$dest" >&2
        exit 1
    fi
    mv "$dest" "$work/previous.app"
fi
if ! mv "$app" "$dest"; then
    if [ -e "$work/previous.app" ]; then mv "$work/previous.app" "$dest"; fi
    exit 1
fi
printf '%s\n' "$dest"
