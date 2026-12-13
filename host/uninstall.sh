#!/bin/sh
# Remove the mcd-host agent. Its keys and paired clients in /var/lib/mcd-host are removed with --purge.
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
systemctl disable --now mcd-host 2>/dev/null || true
rm -f /etc/systemd/system/mcd-host.service /usr/local/bin/mcd-host /etc/sudoers.d/mcd-host /etc/default/mcd-host
rm -rf /opt/mcd-host
[ "${1:-}" = --purge ] && rm -rf /var/lib/mcd-host
systemctl daemon-reload
echo "mcd-host removed."
