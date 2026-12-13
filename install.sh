#!/bin/sh
# Install or update Mirror Clone Desktop: one program, `mcd`, that is both the host agent and the client.
#
#   sudo ./install.sh                  desktop (CachyOS, Debian with a desktop...): client app + hosting
#   sudo ./install.sh --headless       server without a screen: hosting only, no Qt
#
# Options:
#   --headless | --desktop   force the kind of install (default: desktop when the system boots to graphical.target)
#   --user NAME              the account devices act as by default (default: the user who ran sudo)
#   --port 7420              port the host agent listens on
#   --no-hosting             install hosting but leave it turned off (turn on later: mcd hosting on, or in the app)
#   --auto-update yes|no     install updates by itself (default: yes on desktops, no on headless servers)
#   --update                 used by `mcd update`: keep the current kind of install and settings, ask nothing
#
# Re-run the same command to update. Existing pairings and settings are kept.
set -eu

MODE=auto
PORT=
RUN_USER="${SUDO_USER:-}"
HOSTING=on
AUTO=
UPDATE=no
while [ $# -gt 0 ]; do
  case "$1" in
    --headless) MODE=headless; shift ;;
    --desktop) MODE=desktop; shift ;;
    --user) RUN_USER="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --no-hosting) HOSTING=off; shift ;;
    --auto-update) AUTO="$2"; shift 2 ;;
    --update) UPDATE=yes; shift ;;
    --admin) shift 2 ;;  # old option, no longer needed (the agent runs as root now)
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "Unknown option $1 (try --help)"; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo $0 $*"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/src"
[ -d "$SRC/mcd_host" ] || { echo "Run this from the mcd folder (src/ is missing)."; exit 1; }

# Old installs kept their settings in /etc/default/mcd-host: reuse them.
if [ -f /etc/default/mcd-host ]; then
  OLD_USER=$(sed -n 's/^MCD_USER=//p' /etc/default/mcd-host)
  OLD_PORT=$(sed -n 's/^MCD_LISTEN=.*://p' /etc/default/mcd-host)
  [ -n "$RUN_USER" ] && [ "$RUN_USER" != root ] || RUN_USER="${OLD_USER:-$RUN_USER}"
  [ -n "$PORT" ] || PORT="$OLD_PORT"
  [ -n "$AUTO" ] || AUTO=$(sed -n 's/^MCD_AUTO_UPDATE=//p' /etc/default/mcd-host)
fi
if [ $UPDATE = yes ] && [ $MODE = auto ]; then
  if [ -d /opt/mcd/mcd_client ]; then MODE=desktop; else MODE=headless; fi
fi
PORT="${PORT:-7420}"
if [ -z "$RUN_USER" ]; then
  echo "Which account should devices act as by default? (they can switch to others, e.g. root, if allowed)"
  printf "User name: "; read -r RUN_USER
fi
id "$RUN_USER" >/dev/null 2>&1 || { echo "No user called $RUN_USER"; exit 1; }

if [ "$MODE" = auto ]; then
  if [ "$(systemctl get-default 2>/dev/null)" = graphical.target ]; then MODE=desktop; else MODE=headless; fi
fi
[ -n "$AUTO" ] || { [ $MODE = desktop ] && AUTO=yes || AUTO=no; }
echo "==> Installing Mirror Clone Desktop ($MODE), default account $RUN_USER, port $PORT"

echo "==> Installing dependencies"
if command -v apt-get >/dev/null; then
  apt-get install -y -q python3 openssl iproute2 >/dev/null
  if [ $MODE = desktop ]; then
    apt-get install -y -q python3-venv python3-pip >/dev/null || true
    apt-get install -y -q python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-pyside6.qtsvg >/dev/null 2>&1 || true
    apt-get install -y -q python3-pyte >/dev/null 2>&1 || true
  fi
elif command -v pacman >/dev/null; then
  pacman -S --needed --noconfirm python openssl iproute2 >/dev/null
  [ $MODE = desktop ] && pacman -S --needed --noconfirm pyside6 python-pyte >/dev/null || true
fi

echo "==> Copying the program to /opt/mcd"
mkdir -p /opt/mcd
rm -rf /opt/mcd/mcd /opt/mcd/mcd_host /opt/mcd/mcd_client
cp -r "$SRC/mcd" "$SRC/mcd_host" /opt/mcd/
cp "$HERE/uninstall.sh" /opt/mcd/
[ $MODE = desktop ] && cp -r "$SRC/mcd_client" /opt/mcd/
find /opt/mcd -name __pycache__ -prune -exec rm -rf {} +

PY=/usr/bin/python3
if [ $MODE = desktop ] && ! $PY -c 'import PySide6.QtWidgets, pyte' 2>/dev/null; then
  echo "==> Making a small Python environment for the missing desktop modules"
  [ -x /opt/mcd/venv/bin/python ] || $PY -m venv --system-site-packages /opt/mcd/venv
  /opt/mcd/venv/bin/python -c 'import pyte' 2>/dev/null || /opt/mcd/venv/bin/pip install -q pyte
  /opt/mcd/venv/bin/python -c 'import PySide6.QtWidgets' 2>/dev/null || /opt/mcd/venv/bin/pip install -q PySide6
fi
APP_PY=$PY
[ -x /opt/mcd/venv/bin/python ] && APP_PY=/opt/mcd/venv/bin/python

cat > /usr/local/bin/mcd <<WRAP
#!/bin/sh
# Mirror Clone Desktop: \`mcd\` opens the client, \`mcd host ...\` / \`mcd hosting on|off\` manage hosting.
[ -f /etc/default/mcd-host ] && . /etc/default/mcd-host && export MCD_USER MCD_STATE_DIR MCD_LISTEN
export PYTHONPATH=/opt/mcd MCD_CLIENT_EXEC=/usr/local/bin/mcd
case "\${1:-}" in host|hosting|serve|update) exec $PY -m mcd "\$@" ;; esac
exec $APP_PY -m mcd "\$@"
WRAP
chmod 755 /usr/local/bin/mcd
printf '#!/bin/sh\nexec /usr/local/bin/mcd host "$@"\n' > /usr/local/bin/mcd-host
chmod 755 /usr/local/bin/mcd-host
if [ $MODE = desktop ]; then
  printf '#!/bin/sh\nexec /usr/local/bin/mcd "$@"\n' > /usr/local/bin/mcd-client
  chmod 755 /usr/local/bin/mcd-client
fi

echo "==> Setting up hosting (the mcd-host service)"
cat > /etc/default/mcd-host <<CONF
# Settings for hosting (read by the mcd-host service and the mcd command)
# MCD_USER: the account devices act as unless they pick another one in the top bar.
MCD_USER=$RUN_USER
MCD_STATE_DIR=/var/lib/mcd-host
MCD_LISTEN=0.0.0.0:$PORT
# Install new releases by themselves (mcd update --auto on|off)
MCD_AUTO_UPDATE=$AUTO
CONF
mkdir -p /var/lib/mcd-host
chown -R root:root /var/lib/mcd-host
chmod 700 /var/lib/mcd-host
rm -f /etc/sudoers.d/mcd-host  # older versions ran as a user with a sudo rule; root needs none

cat > /etc/systemd/system/mcd-host.service <<UNIT
[Unit]
Description=Mirror Clone Desktop hosting (host agent)
After=network-online.target docker.service
Wants=network-online.target

[Service]
# Runs as root so each device can act as the account it picked (your user, root, ...),
# within the accounts that device was allowed when it was paired.
EnvironmentFile=/etc/default/mcd-host
Environment=PYTHONPATH=/opt/mcd PYTHONUNBUFFERED=1
User=root
RuntimeDirectory=mcd-host
ExecStart=$PY -m mcd host serve
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/mcd-update.service <<UNIT
[Unit]
Description=Mirror Clone Desktop: install a new release if automatic updates are on
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
EnvironmentFile=/etc/default/mcd-host
Environment=PYTHONPATH=/opt/mcd
ExecStart=$PY -m mcd update --if-auto
UNIT
cat > /etc/systemd/system/mcd-update.timer <<'UNIT'
[Unit]
Description=Check for Mirror Clone Desktop updates

[Timer]
OnBootSec=10min
OnUnitActiveSec=6h
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
UNIT

if [ -d /etc/polkit-1/rules.d ] || [ $MODE = desktop ]; then
  mkdir -p /etc/polkit-1/rules.d
  cat > /etc/polkit-1/rules.d/50-mcd-host.rules <<'RULE'
// Mirror Clone Desktop: admins may turn hosting (mcd-host.service) on and off from the app without a password.
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "mcd-host.service" &&
        (subject.isInGroup("sudo") || subject.isInGroup("wheel") || subject.isInGroup("admin"))) {
        return polkit.Result.YES;
    }
});
RULE
  chmod 644 /etc/polkit-1/rules.d/50-mcd-host.rules
fi

systemctl daemon-reload
systemctl enable --now mcd-update.timer >/dev/null 2>&1 || true
if { [ $UPDATE = no ] && [ $HOSTING = on ]; } || systemctl is-enabled -q mcd-host 2>/dev/null; then
  systemctl enable mcd-host >/dev/null 2>&1
  systemctl restart mcd-host
  sleep 2
  systemctl --no-pager --lines=0 status mcd-host | head -3 || true
else
  systemctl disable --now mcd-host >/dev/null 2>&1 || true
  echo "Hosting is installed but off. Turn it on with: mcd hosting on"
fi

# Remove the separate pieces older versions installed.
rm -rf /opt/mcd-host
if [ -n "${SUDO_USER:-}" ]; then
  UHOME=$(getent passwd "$SUDO_USER" | cut -d: -f6)
  if [ -n "$UHOME" ] && [ -d "$UHOME/.local/share/mcd-client" ]; then
    echo "==> Removing the old separate client from $UHOME/.local (your hosts and settings are kept)"
    rm -rf "$UHOME/.local/share/mcd-client" "$UHOME/.local/bin/mcd-client" "$UHOME/.local/share/applications/mcd-client.desktop"
  fi
fi

if [ $MODE = desktop ]; then
  echo "==> Adding Mirror Clone Desktop to the app menu"
  mkdir -p /usr/share/icons/hicolor/scalable/apps /usr/share/applications
  cp "$SRC/mcd_client/mcd-client.svg" /usr/share/icons/hicolor/scalable/apps/mcd-client.svg
  cat > /usr/share/applications/mcd-client.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Mirror Clone Desktop
GenericName=Host desktop
Comment=Open your servers as a native desktop, and host this computer (no screen streaming)
Exec=/usr/local/bin/mcd
Icon=mcd-client
Categories=Network;System;
Keywords=server;desktop;debian;docker;remote;host;
StartupWMClass=mcd-client
Actions=Background;

[Desktop Action Background]
Name=Start in the system tray
Exec=/usr/local/bin/mcd --background
DESK
  update-desktop-database /usr/share/applications 2>/dev/null || true
  gtk-update-icon-cache -q /usr/share/icons/hicolor 2>/dev/null || true
fi

IP=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
echo
echo "Done."
[ $MODE = desktop ] && echo "  Open the app: Mirror Clone Desktop in the app menu, or run  mcd"
echo "  Automatic updates: $AUTO   (mcd update --auto on|off)"
echo "  Hosting: $(systemctl is-active mcd-host 2>/dev/null || echo off) on port $PORT   (mcd hosting on|off|status)"
command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q active && echo "  ufw is on: allow it with  sudo ufw allow $PORT/tcp"
echo "  Pair a device:  mcd host pair     (devices may act as $RUN_USER and root; --as NAME to limit)"
echo "  then add host ${IP:-<this-ip>}:$PORT in the app on the other computer."
