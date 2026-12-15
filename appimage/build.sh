#!/bin/sh
# Build MirrorCloneDesktop-<version>-x86_64.AppImage (Linux desktop app, updates itself from GitHub releases).
#
#   sh appimage/build.sh            output in dist/
#
# Needs: curl, python3, network. Uses a relocatable Python from the python-appimage project,
# PySide6 and pyte from PyPI, and appimagetool. Nothing is installed on the build machine.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
V="${MCD_VERSION:-$(sed -n "s/^__version__ = '\(.*\)'/\1/p" "$ROOT/src/mcd_host/__init__.py")}"
PY=3.12
WORK="$ROOT/build/appimage"
OUT="$ROOT/dist"
rm -rf "$WORK"; mkdir -p "$WORK" "$OUT"
cd "$WORK"

echo "==> Python $PY (python-appimage, manylinux_2_28)"
api() { if [ -n "${GH_TOKEN:-}" ]; then curl -fsSL -H "Authorization: Bearer $GH_TOKEN" "$1"; else curl -fsSL "$1"; fi; }
PYURL=$(api "https://api.github.com/repos/niess/python-appimage/releases/tags/python$PY" |
  python3 -c 'import json,sys; print(next(a["browser_download_url"] for a in json.load(sys.stdin)["assets"] if a["name"].endswith("manylinux_2_28_x86_64.AppImage")))')
curl -fsSL -o python.AppImage "$PYURL"
chmod +x python.AppImage
./python.AppImage --appimage-extract >/dev/null
mv squashfs-root AppDir
PYDIR=$(ls -d AppDir/opt/python3.*)
mv "$PYDIR" AppDir/opt/python
ln -sf "python$PY" AppDir/opt/python/bin/python3 2>/dev/null || true
rm -f AppDir/AppRun AppDir/*.desktop AppDir/*.png AppDir/*.svg AppDir/.DirIcon
rm -rf AppDir/usr/share/applications AppDir/usr/share/metainfo AppDir/usr/bin

echo "==> PySide6 and pyte"
AppDir/opt/python/bin/python3 -m pip install -q --no-cache-dir --no-warn-script-location -r "$ROOT/appimage/requirements.txt"
# trim what the app never uses (Qt tools, translations, examples)
SP=$(AppDir/opt/python/bin/python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
rm -rf "$SP"/PySide6/Qt/translations "$SP"/PySide6/examples "$SP"/PySide6/include "$SP"/PySide6/typesystems \
       "$SP"/PySide6/glue "$SP"/PySide6/scripts "$SP"/PySide6/*.exe
find "$SP"/PySide6 -maxdepth 1 \( -name 'designer' -o -name 'assistant' -o -name 'linguist' -o -name 'lupdate' -o -name 'lrelease' \
  -o -name 'qmlls' -o -name 'qmllint' -o -name 'qmlformat' -o -name 'balsam*' -o -name 'rcc' -o -name 'uic' \) -exec rm -rf {} +

echo "==> Mirror Clone Desktop $V"
mkdir -p AppDir/opt/mcd
cp -r "$ROOT/src" "$ROOT/install.sh" "$ROOT/uninstall.sh" AppDir/opt/mcd/
find AppDir -name __pycache__ -prune -exec rm -rf {} +
AppDir/opt/python/bin/python3 -m compileall -q AppDir/opt/mcd/src >/dev/null || true
cp "$ROOT/appimage/AppRun" AppDir/AppRun
chmod 755 AppDir/AppRun
# the icon as PNG (appimagetool wants a PNG .DirIcon), drawn with the bundled Qt
QT_QPA_PLATFORM=offscreen AppDir/opt/python/bin/python3 -c '
import sys
from PySide6.QtGui import QGuiApplication, QIcon
app = QGuiApplication([])
pm = QIcon(sys.argv[1]).pixmap(256, 256)
assert not pm.isNull() and pm.save(sys.argv[2])' "$ROOT/src/mcd_client/mcd-client.svg" AppDir/mcd-client.png
cp AppDir/mcd-client.png AppDir/.DirIcon
mkdir -p AppDir/usr/share/applications
cat > AppDir/mcd-client.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Mirror Clone Desktop
GenericName=Host desktop
Comment=Open your servers as a native desktop, and host this computer (no screen streaming)
Exec=AppRun %U
Icon=mcd-client
Categories=Network;System;
StartupWMClass=mcd-client
X-AppImage-Version=$V
DESK
cp AppDir/mcd-client.desktop AppDir/usr/share/applications/

echo "==> Smoke test"
MCD_SMOKE_TEST="$WORK/smoke.txt" QT_QPA_PLATFORM=offscreen AppDir/AppRun || { cat "$WORK/smoke.txt"; exit 1; }
cat "$WORK/smoke.txt"

chmod -R a+rX,go-w AppDir
chmod 755 AppDir AppDir/AppRun

echo "==> appimagetool"
curl -fsSL -o appimagetool https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x appimagetool
NAME="MirrorCloneDesktop-$V-x86_64.AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 ./appimagetool --no-appstream AppDir "$OUT/$NAME" >/dev/null
ls -l "$OUT/$NAME"
echo "$NAME" > "$OUT/appimage-name.txt"
