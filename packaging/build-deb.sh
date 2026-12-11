#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"
[[ $(uname -m) == x86_64 ]] || { echo 'Only Linux x86-64 is supported.' >&2; exit 1; }
command -v dpkg-deb >/dev/null || { echo 'Missing build dependency: dpkg-deb' >&2; exit 1; }
[[ -x dist/sins2-mp-fix/sins2-mp-fix ]] || { echo 'Run packaging/build-appimage.sh first.' >&2; exit 1; }
version="$(python3 -c 'from app_version import __version__; print(__version__)')"
[[ $(dist/sins2-mp-fix/sins2-mp-fix --version) == "$version" ]] || { echo 'Rebuild the frozen application for this version.' >&2; exit 1; }
package_root="$project_dir/build/debroot"
if [[ -e "$package_root" ]]; then rm -rf -- "$package_root"; fi
install -dm755 "$package_root/DEBIAN" "$package_root/opt/sins2-mp-fix" \
    "$package_root/usr/bin" "$package_root/usr/share/applications" \
    "$package_root/usr/share/icons/hicolor/256x256/apps" "$package_root/usr/share/doc/sins2-mp-fix"
cp -a dist/sins2-mp-fix/. "$package_root/opt/sins2-mp-fix/"
cat > "$package_root/usr/bin/sins2-mp-fix" <<'RUN'
#!/bin/sh
exec /opt/sins2-mp-fix/sins2-mp-fix "$@"
RUN
chmod 755 "$package_root/usr/bin/sins2-mp-fix"
install -m644 packaging/sins2-mp-fix.desktop "$package_root/usr/share/applications/"
install -m644 assets/sins2-mp-fix-transparent.png "$package_root/usr/share/icons/hicolor/256x256/apps/sins2-mp-fix.png"
install -m644 README.md LICENSE packaging/THIRD-PARTY.md "$package_root/usr/share/doc/sins2-mp-fix/"
cat > "$package_root/DEBIAN/control" <<CONTROL
Package: sins2-mp-fix
Version: $version
Section: games
Priority: optional
Architecture: amd64
Maintainer: Sins II Multiplayer Patcher contributors
Homepage: https://github.com/maxiking445/sins2MP4Linux
Depends: libc6 (>= 2.35), libstdc++6, libgcc-s1, libglib2.0-0, libdbus-1-3, libfontconfig1, libfreetype6, libgl1, libegl1, libx11-6, libx11-xcb1, libxcb1, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xfixes0, libxcb-sync1, libxcb-xinerama0, libxext6, libxkbcommon0, libxkbcommon-x11-0, libxrender1, ca-certificates
Description: Sins II Steam/Proton multiplayer patcher
 Apply, inspect or restore the Linux multiplayer community workaround.
 Includes Python and Qt; no Python installation is required.
CONTROL
output="dist/Sins2-Patcher_${version}_amd64.deb"
dpkg-deb --root-owner-group --build "$package_root" "$output"
# Check the actual package contents and launch the extracted binary without installing it.
extract_dir="$project_dir/build/deb-smoke"
if [[ -e "$extract_dir" ]]; then rm -rf -- "$extract_dir"; fi
dpkg-deb --extract "$output" "$extract_dir"
[[ $(dpkg-deb --field "$output" Version) == "$version" ]]
QT_QPA_PLATFORM=offscreen timeout --kill-after=5s 30s "$extract_dir/opt/sins2-mp-fix/sins2-mp-fix" --smoke-test
(cd dist && sha256sum "$(basename -- "$output")" > "$(basename -- "$output").sha256")
printf 'Built: %s\n' "$output"
