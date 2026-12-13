#!/bin/sh
# Install (or update) the Mirror Clone Desktop client for the current user on CachyOS / Arch (works on other distros too).
#   ./install.sh            (do not run as root; it asks sudo for packages only)
set -eu
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user, not root."; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/mcd-client"
BIN="$HOME/.local/bin"

echo "==> Installing PySide6 (Qt 6) from the distribution"
if command -v pacman >/dev/null; then
  sudo pacman -S --needed --noconfirm pyside6 python-pip >/dev/null || sudo pacman -S --needed pyside6
  sudo pacman -S --needed --noconfirm python-pyte >/dev/null 2>&1 || true
elif command -v apt-get >/dev/null; then
  sudo apt-get install -y python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-venv python3-pip >/dev/null || true
fi

echo "==> Copying the client to $DEST"
mkdir -p "$DEST" "$BIN"
rm -rf "$DEST/mcd_client"
cp -r "$HERE/mcd_client" "$DEST/"
find "$DEST" -name __pycache__ -prune -exec rm -rf {} +

PY=python3
if ! $PY -c 'import PySide6.QtWidgets, pyte' 2>/dev/null; then
  echo "==> Making a small Python environment for missing modules"
  $PY -m venv --system-site-packages "$DEST/venv"
  PY="$DEST/venv/bin/python"
  $PY -c 'import pyte' 2>/dev/null || "$DEST/venv/bin/pip" install -q pyte
  $PY -c 'import PySide6.QtWidgets' 2>/dev/null || "$DEST/venv/bin/pip" install -q PySide6
fi

cat > "$BIN/mcd-client" <<WRAP
#!/bin/sh
export PYTHONPATH="$DEST" MCD_CLIENT_EXEC="$BIN/mcd-client"
exec $PY -m mcd_client "\$@"
WRAP
chmod 755 "$BIN/mcd-client"

mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
cp "$HERE/mcd_client/mcd-client.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/mcd-client.svg"
cat > "$HOME/.local/share/applications/mcd-client.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Mirror Clone Desktop
GenericName=Host desktop
Comment=Open your servers as a native desktop (no screen streaming)
Exec=$BIN/mcd-client
Icon=mcd-client
Categories=Network;System;
Keywords=server;desktop;debian;docker;remote;
StartupWMClass=mcd-client
Actions=Background;

[Desktop Action Background]
Name=Start in the system tray
Exec=$BIN/mcd-client --background
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo
echo "Done. Start it from the app menu (Mirror Clone Desktop) or run: mcd-client"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "(Add $BIN to your PATH to run mcd-client from a terminal.)" ;; esac
