#!/bin/sh
# Source/developer launcher. End users should download the AppImage or DEB release.
cd -- "$(dirname -- "$0")" || exit 1
exec python3 ./sins2_fix.py "$@"
