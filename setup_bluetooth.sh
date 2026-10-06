#!/bin/bash
set -euo pipefail
if [ "$EUID" -ne 0 ]; then echo 'Run with sudo bash setup_bluetooth.sh admin'; exit 1; fi
account="${1:-admin}"
[[ "$account" =~ ^[a-z_][a-z0-9_-]*$ ]] || exit 1
id "$account" >/dev/null
src="$(cd -- "$(dirname -- "$0")" && pwd)"
apt-get install -y bluez bluez-alsa-utils python3-dbus python3-gi rfkill
install -o root -g root -m 755 "$src/bluetooth/seeburg-bluetooth" /usr/local/sbin/seeburg-bluetooth
install -o root -g root -m 644 "$src/bluetooth/seeburg-bt-audio.service" "$src/bluetooth/seeburg-bt-pair.service" /etc/systemd/system/
sudoers_tmp="$(mktemp)"
trap 'rm -f "$sudoers_tmp"' EXIT
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/seeburg-bluetooth on, /usr/local/sbin/seeburg-bluetooth off, /usr/local/sbin/seeburg-bluetooth pair, /usr/local/sbin/seeburg-bluetooth cancel, /usr/local/sbin/seeburg-bluetooth status\n' "$account" > "$sudoers_tmp"
visudo -cf "$sudoers_tmp"
install -o root -g root -m 440 "$sudoers_tmp" /etc/sudoers.d/seeburg-bluetooth
systemctl daemon-reload
rfkill unblock bluetooth
systemctl enable --now bluetooth bluealsa
/usr/local/sbin/seeburg-bluetooth off
echo 'Bluetooth integration installed. Start the panel as your normal user.'
