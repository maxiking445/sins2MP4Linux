#!/bin/sh
# Portable launcher: works from directories containing spaces.
cd -- "$(dirname -- "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    message='Python 3 fehlt. Bitte python3 über die Softwareverwaltung installieren.'
    if command -v zenity >/dev/null 2>&1; then zenity --error --text="$message"
    elif command -v kdialog >/dev/null 2>&1; then kdialog --error "$message"
    else printf '%s\n' "$message"; fi
    exit 1
fi
if [ "$#" -gt 0 ]; then
    exec python3 ./sins2_fix.py "$@"
fi
exec python3 ./sins2_fix.py --gui
