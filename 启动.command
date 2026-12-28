#!/bin/bash
set -e
cd "$(dirname "$0")"
if [[ ! -x engine || ! -s worker.js || ! -s cm.js ]]; then
  bash setup.sh
fi
exec /usr/bin/python3 server.py
