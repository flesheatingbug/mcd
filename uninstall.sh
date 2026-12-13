#!/bin/sh
# Remove Mirror Clone Desktop (app and hosting). Keys and paired devices in /var/lib/mcd-host
# are removed only with --purge. Your client settings in ~/.config/mcd are left alone.
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
systemctl disable --now mcd-host mcd-update.timer 2>/dev/null || true
rm -f /etc/systemd/system/mcd-host.service /etc/systemd/system/mcd-update.service /etc/systemd/system/mcd-update.timer /etc/sudoers.d/mcd-host /etc/default/mcd-host \
      /etc/polkit-1/rules.d/50-mcd-host.rules \
      /usr/local/bin/mcd /usr/local/bin/mcd-host /usr/local/bin/mcd-client \
      /usr/share/applications/mcd-client.desktop /usr/share/icons/hicolor/scalable/apps/mcd-client.svg
rm -rf /opt/mcd /opt/mcd-host
[ "${1:-}" = --purge ] && rm -rf /var/lib/mcd-host
systemctl daemon-reload
echo "Mirror Clone Desktop removed."
