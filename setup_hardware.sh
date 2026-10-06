#!/bin/bash
set -euo pipefail
[ "$EUID" -eq 0 ] || { echo 'Run sudo bash setup_hardware.sh ACCOUNT'; exit 1; }
account="${1:-${SUDO_USER:-}}"
[[ "$account" =~ ^[a-z_][a-z0-9_-]*$ ]] && [ "$account" != root ] || { echo 'Supply a normal account'; exit 1; }
id "$account" >/dev/null
src="$(cd -- "$(dirname -- "$0")" && pwd)"
apt-get update
if ! apt-cache show python3-lgpio >/dev/null 2>&1; then
 echo 'python3-lgpio is not available in your configured repositories. Use the Raspberry Pi OS Trixie repository/package before enabling hardware.'
 exit 1
fi
apt-get install -y python3-lgpio python3-venv
getent group gpio >/dev/null || groupadd --system gpio
usermod -a -G gpio "$account"
cat > /etc/udev/rules.d/70-seeburg-gpio.rules <<'EOF'
SUBSYSTEM=="gpio", KERNEL=="gpiochip[0-9]*", GROUP="gpio", MODE="0660"
EOF
udevadm control --reload-rules
udevadm trigger --subsystem-match=gpio
runuser -u "$account" -- python3 -m venv --system-site-packages "$src/.venv"
if [ ! -e "$src/hardware.json" ]; then
 cp "$src/hardware.example.json" "$src/hardware.json"
 chown "$account:$(id -gn "$account")" "$src/hardware.json"
fi
runuser -u "$account" -- "$src/.venv/bin/python" -c 'import lgpio; print("lgpio ready")'
if [ -f /etc/systemd/system/seeburg-controller.service ]; then
 mkdir -p /etc/systemd/system/seeburg-controller.service.d
 cat > /etc/systemd/system/seeburg-controller.service.d/gpio.conf <<'EOF'
[Service]
SupplementaryGroups=audio gpio
EOF
 systemctl daemon-reload
fi
echo 'GPIO support installed. Log out/in for standalone tests. Hardware remains disabled until configured.'
echo "Config: $src/hardware.json"
