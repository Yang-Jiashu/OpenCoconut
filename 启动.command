#!/bin/sh
set -eu
cd "$(dirname "$0")"

# Finder launches the Mac app. Arguments always go to the cross-platform CLI.
if [ "$#" -eq 0 ] && [ "$(uname -s)" = Darwin ] && [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 12 ]; then
    app="$PWD/OpenCoconut.app"
    binary="$app/Contents/MacOS/OpenCoconut"
    needs_build=false
    for part in desktop/macos/*.swift desktop/macos/Info.plist desktop/macos/build.sh frontend/assets/OpenCoconut.icns; do
        if [ ! -x "$binary" ] || [ "$part" -nt "$binary" ]; then needs_build=true; fi
    done
    if ! "$needs_build" || ( xcode-select -p >/dev/null 2>&1 && sh desktop/macos/build.sh ); then
        if open "$app"; then exit 0; fi
    fi
    printf '%s\n' '无法启动 Mac 窗口，改用浏览器打开。'
fi
exec sh start.sh "$@"
