# Complete Seeburg installation

This package installs the current software prototype on a Raspberry Pi running
Debian 13 or Raspberry Pi OS Trixie (13), matching the tested Pi 4B environment.
It does not flash an SD card or configure Wi-Fi. Install the OS, create your
normal account, connect to the network, and enable SSH first.

## Fresh install

Transfer Seeburg_Local_Panel.zip to the Pi. Extract into a staging directory,
not the running application's directory:

    sudo apt update
    sudo apt install -y unzip
    mkdir -p ~/seeburg-install
    unzip -o Seeburg_Local_Panel.zip -d ~/seeburg-install
    cd ~/seeburg-install
    sudo bash install.sh

The installer uses the account that called sudo, even if its name is not admin.
To install for another existing account:

    sudo bash install.sh --user admin

Default destination: that account's ~/seeburg-controller.
Default panel: http://YOUR-PI-HOSTNAME.local:8080/
Use the Pi's IP address if .local does not resolve. The installer prints both.
Maintenance password is admin on a fresh install.

The panel starts now and automatically after reboot. Do not also start the
terminal controller, manual bluealsa-aplay, or another copy of seeburg_web.py.

## Replicate your existing music library

The package contains software only, not your music or live registry.
Copy the old Pi's entire seeburg-controller/data folder to the new Pi, for
example as ~/seeburg-data-copy. Then on the NEW Pi, before a fresh installation:

    cd ~/seeburg-install
    sudo bash install.sh --library /home/admin/seeburg-data-copy

Replace /home/admin with your actual account's path. The supplied folder must
be the data folder itself, containing jukebox.db and/or numbered album folders.
The copy retains the existing registry, song count, music, trash and backups.
--library requires an empty destination data directory and refuses to merge
into an existing library. If no registry exists, the installer builds one from
NN - Artist - Album/NN - Track Title.mp3 folders. Empty albums are supported.

Without --library, the fresh installation starts with an empty registry. Add
albums and upload tracks from Maintenance in the browser.

## Upgrade an existing installation

Stop any manually started controller with Ctrl+C first.
Extract the new ZIP into ~/seeburg-install, then rerun:

    cd ~/seeburg-install
    sudo bash install.sh

The installer stops the managed service, updates application files and helpers,
and starts it again. Existing data, counters, password configuration, and an
existing import_library.py are preserved. Prior application files are copied
to .setup-backups on upgrades from a separate staging directory.
Use a separate staging directory so old application files are available for
that rollback copy. No files are deleted from your music library.

## What is installed

- Python virtual environment; standard-library controller with MPV and FFmpeg.
- SQLite registry initializer and scanner; an import_library.py scanner
  entrypoint on fresh installs. An old importer is kept if present.
- Browser selection panel, queue and album manager, protected maintenance,
  shared display segment tests, song counter and optional web meter.
- Album catalog JSON/CSV downloads, standalone exporter and format documentation.
- BlueZ/BlueALSA receiver, fixed privileged helper, timed pairing agent, and
  audio service. Bluetooth begins powered off in jukebox mode.
- Boot-enabled seeburg-controller.service and .local discovery through Avahi.
- Fixed sudo permissions for Bluetooth commands and the existing confirmed
  maintenance reboot function; the application runs as your normal user.
- playback_test.py and all software self-tests.

Optional physical keypad, lamp and top-display interfaces are now included;
see HARDWARE.md. Hardware starts disabled and requires wiring/bench validation.
The physical audio meter remains independent.
Boot startup is new in this package. Queue/current-song state remains
nonpersistent across a reboot; the library and completed-song counter persist.

## Audio

Default output is the Pi 4B 3.5 mm headphone device:
plughw:CARD=Headphones,DEV=0. Both jukebox and Bluetooth use the same output.

For a different ALSA output, inspect aplay -l and supply its PCM name:

    sudo bash install.sh --audio-device plughw:CARD=Device,DEV=0

For another port or application directory:

    sudo bash install.sh --port 8081 --install-dir /home/admin/seeburg-controller

Rerun the same options on later upgrades; audio and port default again if omitted.
The installer checks the output before updating a running installation.
If Headphones is absent on a Pi 4B, enable its onboard audio in the OS
configuration and reboot before installation. HDMI-only or newer Pi hardware
may need a different output.

## Service, password and diagnostics

    sudo systemctl status seeburg-controller --no-pager
    sudo journalctl -u seeburg-controller -n 50 --no-pager
    sudo systemctl restart seeburg-controller
    sudo systemctl stop seeburg-controller
    sudo systemctl start seeburg-controller

Change the maintenance password with:

    sudo nano /etc/seeburg-controller.env

Set SEEBURG_ADMIN_PASSWORD to your chosen password, save, then restart the
service. Existing values are retained when reinstalling.

For a standalone audio test, stop the service first:

    sudo systemctl stop seeburg-controller
    cd ~/seeburg-controller
    .venv/bin/python playback_test.py
    sudo systemctl start seeburg-controller

## Verify on the target Pi

1. Open the panel, unlock maintenance, create/import an album, and queue tracks.
2. Confirm playback, automatic advancement, RESET and the completed-song count.
3. Run software self-tests and database/file checks.
4. Switch to Bluetooth, pair and play phone audio; switch back and verify that
   Bluetooth powers off and the saved jukebox track resumes.
5. Download JSON/CSV and inspect an album's track numbers.
6. Reboot and verify the panel returns with Bluetooth off and music registered.

Software checks and installer syntax were validated during packaging.
Actual apt installation, hardware audio, Bluetooth and boot behavior require
verification on the target Pi. On installation failure, the script stops and
prints the failed command; inspect the service journal if the panel is not ready.
The installer can be rerun after resolving the cause.

## Optional GPIO installation
Use sudo bash install.sh --hardware to install the lgpio dependency and
GPIO permissions as well. The default hardware.json remains disabled.
See HARDWARE.md for the wiring and enablement steps. GPIO setup requires
python3-lgpio in the configured Raspberry Pi OS repositories.
