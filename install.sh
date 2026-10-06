#!/bin/bash
# Install the complete local Seeburg controller on Debian/Raspberry Pi OS 13.
set -euo pipefail
usage() {
cat <<'EOF'
Usage: sudo bash install.sh [--user ACCOUNT] [--install-dir /absolute/path]
                            [--library /absolute/path/to/source/data]
                            [--audio-device ALSA_PCM] [--port 8080] [--hardware]
Default account: sudo's calling user. Default folder: ACCOUNT's ~/seeburg-controller.
Default audio: plughw:CARD=Headphones,DEV=0.
--library copies a complete data folder into a new, empty destination.
Existing installations preserve their registry, music and maintenance password.
EOF
}
account="${SUDO_USER:-}"
destination=""
library_source=""
audio_device="plughw:CARD=Headphones,DEV=0"
port=8080
with_hardware=false
while [ "$#" -gt 0 ]; do
 case "$1" in
  --hardware) with_hardware=true; shift ;;
  --help|-h) usage; exit 0 ;;
  --user|--install-dir|--library|--audio-device|--port)
   [ "$#" -ge 2 ] || { usage; exit 1; }
   case "$1" in
    --user) account="$2" ;;
    --install-dir) destination="$2" ;;
    --library) library_source="$2" ;;
    --audio-device) audio_device="$2" ;;
    --port) port="$2" ;;
   esac
   shift 2 ;;
  *) echo "Unknown option: $1"; usage; exit 1 ;;
 esac
done
[ "$EUID" -eq 0 ] || { echo 'Run with sudo bash install.sh'; exit 1; }
[[ "$account" =~ ^[a-z_][a-z0-9_-]*$ ]] && [ "$account" != root ] || { echo 'Specify a normal account with --user'; exit 1; }
id "$account" >/dev/null
account_home="$(getent passwd "$account" | cut -d: -f6)"
account_group="$(id -gn "$account")"
destination="${destination:-$account_home/seeburg-controller}"
[[ "$destination" =~ ^/[a-zA-Z0-9_./-]+$ ]] || { echo 'Install folder must be absolute, without spaces'; exit 1; }
destination="$(realpath -m -- "$destination")"
[ "$destination" != / ] && [ "$destination" != "$account_home" ] || { echo 'Choose a dedicated project folder'; exit 1; }
[[ "$audio_device" =~ ^[a-zA-Z0-9_:,=.-]+$ ]] || { echo 'Invalid ALSA device'; exit 1; }
[[ "$port" =~ ^[0-9]+$ ]] && [ "$port" -ge 1024 ] && [ "$port" -le 65535 ] || { echo 'Port must be 1024–65535'; exit 1; }
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in
 debian:13|raspbian:13) ;;
 *) echo 'This installer targets Debian 13 / Raspberry Pi OS Trixie. Other releases are not validated.'; exit 1 ;;
esac
src="$(cd -- "$(dirname -- "$0")" && pwd)"
if [ -n "$library_source" ]; then
 [ -d "$library_source" ] || { echo 'Library source folder not found'; exit 1; }
 library_source="$(realpath -- "$library_source")"
 if [ -d "$destination/data" ] && [ -n "$(ls -A -- "$destination/data")" ]; then
  echo '--library requires an empty destination data folder; existing data was not changed'; exit 1
 fi
 case "$destination/data/" in "$library_source/"*) echo 'Library source must not contain the destination'; exit 1 ;; esac
 case "$library_source/" in "$destination/data/"*) echo 'Library source must be outside destination data'; exit 1 ;; esac
 [ "$library_source" != "$destination/data" ] || { echo 'Source and destination data folders must differ'; exit 1; }
fi
echo 'Installing OS dependencies...'
apt-get update
apt-get install -y python3 python3-venv mpv ffmpeg bluez bluez-alsa-utils python3-dbus python3-gi rfkill avahi-daemon alsa-utils rsync sudo unzip
# Reject a wrong/missing audio device before touching a running installation.
aplay -q -D "$audio_device" -t raw -f S16_LE -r 48000 -c 2 /dev/null
echo 'Running software checks (no live Bluetooth operations)...'
for test in test_install.py test_controller.py test_maintenance.py test_features.py test_bluetooth.py test_hardware.py; do
 python3 "$src/tests/$test"
done
systemctl stop seeburg-controller.service 2>/dev/null || true
install -d -o "$account" -g "$account_group" -m 755 "$destination" "$destination/data"
# Keep a rollback copy of application files on upgrades. Music is never included.
if [ -f "$destination/seeburg_web.py" ] && [ "$src" != "$destination" ]; then
 backup="$destination/.setup-backups/$(date +%Y%m%d-%H%M%S)"
 mkdir -p "$backup"
 rsync -a --exclude data --exclude .venv --exclude .setup-backups --exclude '*.zip' --exclude __pycache__ "$destination/" "$backup/"
fi
if [ "$src" != "$destination" ]; then
 rsync -a --exclude data --exclude .venv --exclude .setup-backups --exclude '*.zip' --exclude __pycache__ --exclude web_playback.log --exclude hardware.json "$src/" "$destination/"
fi
if [ -n "$library_source" ]; then
 rsync -a "$library_source/" "$destination/data/"
fi
chown -R "$account:$account_group" "$destination"
runuser -u "$account" -- python3 -m venv --system-site-packages "$destination/.venv"
runuser -u "$account" -- "$destination/.venv/bin/python" "$destination/bootstrap_library.py" --data "$destination/data"
# Provide the registry entrypoint on new installs without replacing an old importer.
if [ ! -e "$destination/import_library.py" ]; then
 printf '%s\n' '"""Bundled registry scanner entrypoint."""' 'from registry import main' 'if __name__ == "__main__": main()' > "$destination/import_library.py"
 chown "$account:$account_group" "$destination/import_library.py"
fi
if [ ! -e "$destination/hardware.json" ]; then
 cp "$destination/hardware.example.json" "$destination/hardware.json"
 chown "$account:$account_group" "$destination/hardware.json"
fi
if [ "$with_hardware" == true ]; then
 bash "$destination/setup_hardware.sh" "$account"
fi
bash "$destination/setup_bluetooth.sh" "$account"
# Match Bluetooth and jukebox outputs, including optional USB audio.
mkdir -p /etc/systemd/system/seeburg-bt-audio.service.d
cat > /etc/systemd/system/seeburg-bt-audio.service.d/output.conf <<EOF
[Service]
ExecStart=
ExecStart=/usr/bin/bluealsa-aplay --profile-a2dp --single-audio --volume=software -D $audio_device
EOF
# Existing maintenance password is retained on upgrades.
if [ ! -e /etc/seeburg-controller.env ]; then
 install -m 600 /dev/null /etc/seeburg-controller.env
 printf '%s\n' 'SEEBURG_ADMIN_PASSWORD=admin' > /etc/seeburg-controller.env
fi
sudoers_tmp="$(mktemp)"
trap 'rm -f "$sudoers_tmp"' EXIT
printf '%s ALL=(root) NOPASSWD: /usr/sbin/reboot\n' "$account" > "$sudoers_tmp"
visudo -cf "$sudoers_tmp"
install -o root -g root -m 440 "$sudoers_tmp" /etc/sudoers.d/seeburg-reboot
cat > /etc/systemd/system/seeburg-controller.service <<EOF
[Unit]
Description=Seeburg jukebox and local maintenance panel
Wants=network-online.target
After=network-online.target bluetooth.service bluealsa.service sound.target
[Service]
Type=simple
User=$account
Group=$account_group
SupplementaryGroups=audio
WorkingDirectory=$destination
EnvironmentFile=/etc/seeburg-controller.env
Environment=PYTHONUNBUFFERED=1
ExecStart=$destination/.venv/bin/python $destination/seeburg_web.py --port $port --data $destination/data --audio-device alsa/$audio_device --hardware-config $destination/hardware.json
Restart=on-failure
RestartSec=5
KillSignal=SIGINT
TimeoutStopSec=120
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now avahi-daemon seeburg-controller.service
# Require the local HTTP listener to answer, not just a started process.
ready=false
for attempt in {1..20}; do
 if python3 - "$port" <<'PY'
import sys, urllib.request
try:
    with urllib.request.urlopen("http://127.0.0.1:"+sys.argv[1]+"/", timeout=1) as response:
        assert response.status == 200
except Exception:
    raise SystemExit(1)
PY
 then ready=true; break; fi
 sleep 1
done
if [ "$ready" != true ]; then
 echo 'Installation completed but the panel did not become ready. Inspect: sudo journalctl -u seeburg-controller -n 50 --no-pager'
 exit 1
fi
echo "Ready: http://$(hostname).local:$port/"
echo "IP addresses: $(hostname -I)"
echo "Project: $destination"
echo 'Maintenance password: admin on fresh installs; upgrades retain /etc/seeburg-controller.env.'
echo 'The panel now starts automatically at boot. Bluetooth starts off.'
