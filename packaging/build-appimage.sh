#!/usr/bin/env bash
# Developer/CI build only. End users open the resulting AppImage.
set -euo pipefail
if [[ $# -gt 1 || ($# -eq 1 && $1 != --onedir-only) ]]; then
    echo 'Usage: build-appimage.sh [--onedir-only]' >&2
    exit 2
fi
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"
[[ $(uname -m) == x86_64 ]] || { echo 'Only Linux x86-64 is supported.' >&2; exit 1; }
for tool in python3 timeout desktop-file-validate; do
    command -v "$tool" >/dev/null || { echo "Missing build dependency: $tool" >&2; exit 1; }
done
# An explicit interpreter lets developers reuse an existing build environment.
# CI uses the pinned requirements, not the developer's system packages.
if [[ -z ${PYINSTALLER_PYTHON:-} ]]; then
    python3 -m venv .build-venv
    .build-venv/bin/python -m pip install -r packaging/requirements-build.txt
    PYINSTALLER_PYTHON="$project_dir/.build-venv/bin/python"
fi
export PYINSTALLER_CONFIG_DIR="$project_dir/build/pyinstaller-cache"
mkdir -p build/packaging dist
version="$("$PYINSTALLER_PYTHON" -c 'from app_version import __version__; print(__version__)')"
"$PYINSTALLER_PYTHON" -m PyInstaller --noconfirm --clean --onedir --name sins2-mp-fix \
    --paths "$project_dir" --specpath "$project_dir/build/packaging" \
    --distpath "$project_dir/dist" --workpath "$project_dir/build/pyinstaller" \
    --exclude-module tkinter --exclude-module PyQt5 --exclude-module PyQt6 \
    --add-data "$project_dir/assets/sins2-mp-fix-transparent.png:assets" \
    --add-data "$project_dir/LICENSE:licenses" \
    --add-data "$project_dir/packaging/THIRD-PARTY.md:licenses" \
    "$project_dir/packaging/entrypoint.py"
"$PYINSTALLER_PYTHON" packaging/collect-notices.py dist/sins2-mp-fix
appdir="$project_dir/build/Sins2-Patcher.AppDir"
if [[ -e "$appdir" ]]; then rm -rf -- "$appdir"; fi
mkdir -p "$appdir/usr/lib/sins2-mp-fix"
cp -a dist/sins2-mp-fix/. "$appdir/usr/lib/sins2-mp-fix/"
cp packaging/sins2-mp-fix.desktop "$appdir/"
install -m644 assets/sins2-mp-fix-transparent.png "$appdir/sins2-mp-fix.png"
install -m644 assets/sins2-mp-fix-transparent.png "$appdir/.DirIcon"
cat > "$appdir/AppRun" <<'RUN'
#!/bin/sh
app_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
exec "$app_dir/usr/lib/sins2-mp-fix/sins2-mp-fix" "$@"
RUN
chmod +x "$appdir/AppRun"
desktop-file-validate "$appdir/sins2-mp-fix.desktop"
smoke_test() {
    local smoke_dir
    smoke_dir="$(mktemp -d "$project_dir/build/smoke.XXXXXX")"
    QT_QPA_PLATFORM=offscreen XDG_DATA_HOME="$smoke_dir/data" \
        XDG_CONFIG_HOME="$smoke_dir/config" timeout --kill-after=5s 30s \
        "$@" --smoke-test > "$smoke_dir/output.log" 2>&1 || {
            cat "$smoke_dir/output.log" >&2
            return 1
        }
    cat "$smoke_dir/output.log"
    [[ $("$@" --version) == "$version" ]] || { echo 'Packaged version mismatch.' >&2; return 1; }
}
smoke_test "$appdir/AppRun"
# The frozen binary must not rely on a separately installed Python interpreter.
QT_QPA_PLATFORM=offscreen timeout --kill-after=5s 30s env PATH=/nonexistent \
    "$appdir/usr/lib/sins2-mp-fix/sins2-mp-fix" --smoke-test
if [[ ${1:-} == --onedir-only ]]; then exit 0; fi
command -v curl >/dev/null || { echo 'Missing build dependency: curl' >&2; exit 1; }
download_elf() {
    local url="$1" destination="$2" part
    if [[ -s "$destination" ]]; then return; fi
    part="$destination.part"
    curl --fail --location --proto '=https' --proto-redir '=https' --retry 4 \
        --connect-timeout 15 --max-time 300 --output "$part" "$url"
    [[ $(head -c 4 "$part") == $'\x7fELF' ]] || { echo "Invalid ELF download: $url" >&2; rm -f -- "$part"; return 1; }
    chmod +x "$part"
    mv -- "$part" "$destination"
}
appimage_tool="${APPIMAGETOOL:-$project_dir/build/appimagetool-x86_64.AppImage}"
runtime_file="${APPIMAGETOOL_RUNTIME_FILE:-$project_dir/build/runtime-x86_64}"
download_elf https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage "$appimage_tool"
download_elf https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 "$runtime_file"
output="$project_dir/dist/Sins2-Patcher-${version}-x86_64.AppImage"
ARCH=x86_64 "$appimage_tool" --appimage-extract-and-run --runtime-file "$runtime_file" "$appdir" "$output"
smoke_test "$output" --appimage-extract-and-run
(cd dist && sha256sum "$(basename -- "$output")" > "$(basename -- "$output").sha256")
printf 'Built: %s\n' "$output"
