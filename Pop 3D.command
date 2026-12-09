#!/bin/bash
# Mac: double-click to open Pop 3D (keeps the Mac awake while it runs).
cd "$(dirname "$0")"
exec caffeinate -i python3 pop3d_app.py "$@"
