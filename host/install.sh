#!/bin/sh
# Install (or update) the Mirror Clone Desktop host agent on Debian / Ubuntu (also works on Arch).
#   sudo ./install.sh [--user NAME] [--port 7420] [--admin yes|no]
set -eu

PORT=7420
RUN_USER="${SUDO_USER:-}"
ADMIN=ask
while [ $# -gt 0 ]; do
  case "$1" in
    --user) RUN_USER="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --admin) ADMIN="$2"; shift 2 ;;
    *) echo "Unknown option $1"; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo ./install.sh"; exit 1; }
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = root ]; then
  echo "Which account should the agent run as? (it sees files and runs the terminal as that user)"
  printf "User name: "; read -r RUN_USER
fi
id "$RUN_USER" >/dev/null 2>&1 || { echo "No user called $RUN_USER"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "==> Installing dependencies"
if command -v apt-get >/dev/null; then
  apt-get install -y -q python3 openssl iproute2 sudo >/dev/null
elif command -v pacman >/dev/null; then
  pacman -S --needed --noconfirm python openssl iproute2 sudo >/dev/null
fi

echo "==> Copying the agent to /opt/mcd-host"
rm -rf /opt/mcd-host/mcd_host
mkdir -p /opt/mcd-host
cp -r "$HERE/mcd_host" /opt/mcd-host/
find /opt/mcd-host -name __pycache__ -prune -exec rm -rf {} +

cat > /etc/default/mcd-host <<CONF
# Settings for mcd-host (read by the service and the mcd-host command)
MCD_USER=$RUN_USER
MCD_STATE_DIR=/var/lib/mcd-host
MCD_LISTEN=0.0.0.0:$PORT
CONF

cat > /usr/local/bin/mcd-host <<'WRAP'
#!/bin/sh
# Runs mcd-host as the service's user so pairing codes and keys land in the right place.
. /etc/default/mcd-host
export MCD_STATE_DIR MCD_LISTEN PYTHONPATH=/opt/mcd-host
if [ "$(id -un)" != "$MCD_USER" ]; then
  if [ "$(id -u)" -eq 0 ]; then
    exec runuser -u "$MCD_USER" -- env MCD_STATE_DIR="$MCD_STATE_DIR" MCD_LISTEN="$MCD_LISTEN" PYTHONPATH=/opt/mcd-host python3 -m mcd_host "$@"
  fi
  echo "Run this with sudo (sudo mcd-host $*)" >&2
  exit 1
fi
exec python3 -m mcd_host "$@"
WRAP
chmod 755 /usr/local/bin/mcd-host

mkdir -p /var/lib/mcd-host
chown "$RUN_USER": /var/lib/mcd-host
chmod 700 /var/lib/mcd-host

echo "==> Giving $RUN_USER access to Docker and the journal"
getent group docker >/dev/null && usermod -aG docker "$RUN_USER" || true
for g in systemd-journal adm; do getent group $g >/dev/null && usermod -aG $g "$RUN_USER" || true; done

if [ "$ADMIN" = ask ]; then
  echo
  echo "Allow the agent to start/stop services and install packages without a password?"
  echo "(Adds /etc/sudoers.d/mcd-host for $RUN_USER: systemctl and apt-get/pacman only.)"
  printf "[Y/n] "; read -r a
  case "$a" in n*|N*) ADMIN=no ;; *) ADMIN=yes ;; esac
fi
if [ "$ADMIN" = yes ]; then
  SC=$(command -v systemctl); RULES="$SC start *, $SC stop *, $SC restart *, $SC reload *, $SC enable *, $SC disable *"
  command -v apt-get >/dev/null && RULES="$RULES, $(command -v apt-get)"
  command -v pacman >/dev/null && RULES="$RULES, $(command -v pacman)"
  echo "$RUN_USER ALL=(root) NOPASSWD: $RULES" > /etc/sudoers.d/mcd-host
  chmod 440 /etc/sudoers.d/mcd-host
  visudo -cf /etc/sudoers.d/mcd-host >/dev/null || { rm -f /etc/sudoers.d/mcd-host; echo "sudo rule rejected, skipped"; }
else
  rm -f /etc/sudoers.d/mcd-host
fi

cat > /etc/systemd/system/mcd-host.service <<UNIT
[Unit]
Description=Mirror Clone Desktop host agent
After=network-online.target docker.service
Wants=network-online.target

[Service]
EnvironmentFile=/etc/default/mcd-host
Environment=PYTHONPATH=/opt/mcd-host PYTHONUNBUFFERED=1
User=$RUN_USER
SupplementaryGroups=$(for g in docker systemd-journal adm; do getent group $g >/dev/null && printf '%s ' $g; done)
WorkingDirectory=~
ExecStart=/usr/bin/python3 -m mcd_host serve
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable mcd-host >/dev/null 2>&1
systemctl restart mcd-host
sleep 2
systemctl --no-pager --lines=0 status mcd-host | head -3 || true

IP=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
echo
echo "Done. The agent listens on port $PORT and runs as $RUN_USER."
command -v ufw >/dev/null && ufw status | grep -q active && echo "ufw is on: allow it with  sudo ufw allow $PORT/tcp"
echo "Pair a client:  sudo mcd-host pair     then add host ${IP:-<this-ip>}:$PORT in the client."
