#!/bin/bash
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fetch(){ curl -fL --retry 3 "$1" -o "$tmp/pkg.tgz"; tar xzf "$tmp/pkg.tgz" -C "$tmp"; }
fetch https://registry.npmjs.org/codemirror/-/codemirror-5.65.16.tgz
cp "$tmp/package/lib/codemirror.js" cm.js
cp "$tmp/package/lib/codemirror.css" codemirror.min.css
cp "$tmp/package/mode/stex/stex.js" stex.js
fetch https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-3.11.174.tgz
cp "$tmp/package/build/pdf.min.js" .
cp "$tmp/package/build/pdf.worker.min.js" worker.js
arch=$(uname -m)
if [[ "$arch" == arm64 ]]; then arch=aarch64; fi
fetch "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-${arch}-apple-darwin.tar.gz"
cp "$tmp/tectonic" engine
chmod +x engine
