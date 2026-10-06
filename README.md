# Seeburg local maintenance panel

For a complete fresh install, replication or boot-service setup, see INSTALL.md
and run sudo bash install.sh from a separate staging folder. The installer
includes all OS dependencies, Bluetooth setup and registry initialization.

## Upgrade
Stop the old web/terminal controller with Ctrl+C.
Copy this ZIP into ~/seeburg-controller, then:

    cd ~/seeburg-controller
    unzip -o Seeburg_Local_Panel.zip
    sudo apt install mpv ffmpeg
    source .venv/bin/activate
    python seeburg_web.py

Keep existing data, jukebox.db, import_library.py and music files.
The ZIP contains no music or database. No desktop or pip dependencies are needed.

Open the local URL printed in the Pi terminal from a browser on the same
network. If SeeBurgController.local does not resolve, use an address from
hostname -I, preserving port 8080. Ctrl+C stops server and playback.
Closing the browser leaves playback running.

## Password
The maintenance password is admin. Select Unlock maintenance below the panel.
Sessions expire after eight hours or a server restart. Log out to lock controls.
Access is enforced in the backend, not just by hiding browser controls.
Selection keypad and playback status remain usable without maintenance login.
Library editing, file browsing/uploads, meter toggle, pause/skip/clear queue,
backups, logs, health checks and test playback require maintenance login.
The main panel opens at the base local URL. Maintenance endpoints still require
a password session. An internal page token protects requests from other origins.

To change the password later:

    export SEEBURG_ADMIN_PASSWORD='your-new-password'
    python seeburg_web.py

This is a local HTTP debugging service, not a public hosting service.
Do not port-forward it. Passwords are sent over local HTTP; keep it on a trusted
network or use an SSH tunnel. HTTPS and appliance deployment remain future work.

## Album and track manager
- Create an album with a free disk number, artist and title.
- Open its folder in the music explorer.
- Upload one or multiple MP3s named 01 - Track Title.mp3.
- Maximum 100 MiB per file. FFprobe verifies that the upload contains MP3 audio.
- Uploads automatically refresh the registry.
- Edit disk number, artist, album title, track number or track title.
- Changes rename underlying folders/files so later scans preserve your edits.
- Duplicate disk/track numbers and overwritten files are rejected.
- This version supports data/NN - Artist - Album/NN - Title.mp3.
- Embedded ID3 tags are not changed. Display/library titles come from filenames.
- An album cannot be edited/uploaded/removed while one of its tracks is playing
  or queued. Finish/skip those tracks and clear their waiting selections first.
- Trash is recoverable; Restore returns items and refreshes the registry.
- Trash/backup folders remain on disk and use space; no automatic purge.
- File exploration is restricted to music folders inside data; no shell access.

## Registry and maintenance
Rescan library registry uses the shared maintenance registry. It validates all
numbered folders before one transactional DB update. Empty albums are supported.
Missing album folders are not silently unregistered; checks report missing files.
Run original import_library.py executes that exact existing project script using
the active Python environment. It requires idle playback and an empty queue.
Its original rules still apply, including rejecting empty albums.
Both registry paths preserve your disk numbers rather than assigning new ones.

Software self-tests exercise temporary libraries and fake playback events without changing your live library. They require FFmpeg.

Other tools: SQLite integrity and missing-file checks, free-space and dependency
checks, database backups, recent playback logs, and Test play beside each track.
Test play appends a real song to the normal queue; it does not interrupt playback.
Registry and library mutations create a DB snapshot in data/.backups first.
Filesystem removals go to data/.trash. A DB snapshot alone does not restore MP3s.
Manual CLI equivalent of the web registry:

    python registry.py

## Playback and display
First two digits only; ENTER accepts disk then track. Single digit and zero-padded
IDs work. Single track-stage 0 queues the disk; 00 is invalid. RESET/R/Escape
clears selection only. Steady PLAYFP whenever no selection is being entered; disk/track/FP during entry. Feedback lasts
1.5 seconds or until a new key. Queue is in memory only, not restored on restart.
Persistent MPV sends completion events over a private Unix socket.

SVG approximates the reference bezel, blue windows, amber track digits and
stereo meter. It is not a pixel-perfect photograph. The top VFD includes the reference’s plus, small 1/2 indicators,
dots and separate commas. Maintenance display tests can illuminate these
individually or light every segment. These controls update shared controller outputs in /api/state, visible
in every connected browser; auxiliary hardware pin mapping is pending.
Use the password-protected display_segments maintenance operation with
segment (plus, left1, right1, right2, dot0–dot5, comma0–comma5) and enabled
(boolean), or all:true / reset:true. Outputs reset on server restart.
No automatic jukebox meaning is assigned to these indicators yet.

## Optional web audio meter
Starts disabled on every server launch. Enable Audio Meter starts FFmpeg source
analysis; Disable stops it. Shared across connected browsers. It has no connection
to the physical meter, which is intended to remain active independently.
Peaks are selected using MPV playback position and displayed about 10 times/sec.
This is digital source audio, not amplifier watts or measured analog output.
Original scale markings are decorative; original meter calibration is unknown.
Analysis is capped at two hours per track. Enabling partway through a song can
take a moment to decode to the current position.

## Options and logs
    python seeburg_web.py --port 8080 --data /path/to/data
    python seeburg_web.py --audio-device DEVICE_NAME

List devices with mpv --audio-device=help.
Log: web_playback.log
Automatic startup and the final fresh-OS installer are not installed by this ZIP.

## Completed-song counter
Total songs played is the persisted count of normal end-of-file completions.
Skipped, failed or interrupted tracks do not count. Previous playback history
before this version is not retroactively counted.

## Hidden maintenance keypad menu
Hold ENTER and RESET simultaneously for ten seconds to enter maintenance mode.
Browser simulation: unlock maintenance first, then hold keyboard Enter + R,
or hold both screen buttons using multi-touch. Held-button heartbeats expire
after two seconds without renewal, so a disconnected browser cannot leave
a phantom hold. Physical GPIO scanning is not connected yet; it will call the
same held-button state interface with regular updates.
Select a numbered function: its title appears; ENTER runs it and RESET returns
to the menu. Results stay until another selection or RESET.
1: total completed-song count.
2: software self-test; PASS/FAIL. This tests controller/library code, not
   physical GPIO, VFD wiring or audible output.
3: local web address. The Pi IPv4 address is preferred, hostname is fallback.
   The six-cell display scrolls the address using decimal-point segments
   between IP octets; PORT precedes the port number. Exact URL appears below it.
7: request a Pi reboot, ONLY after selecting 7 and confirming with ENTER.
9: exit maintenance, ONLY after confirming with ENTER.
4: switch between jukebox and Bluetooth audio mode (ENTER confirms).
5: open Bluetooth pairing for 120 seconds (Bluetooth mode required).
6 and 8 are reserved/unassigned.
Selection entry is suspended in maintenance mode; playback/queue continue.
RESET returns to the menu; it cannot undo a reboot already confirmed.

Reboot executes only: sudo -n /usr/sbin/reboot
If this account lacks passwordless permission, FAIL and a diagnostic appear.
No privilege rules are installed automatically. If needed, use:
    sudo visudo -f /etc/sudoers.d/seeburg-reboot
For the project's admin account, the restricted no-arguments rule is:
    admin ALL=(root) NOPASSWD: /usr/sbin/reboot ""
Verify that /usr/sbin/reboot exists on your Pi first.
This permits reboot only; it does not expose arbitrary terminal commands.

The physical audio meter remains independent and always active. The web meter
still starts disabled. No extra routine playback-event logging was added.

Wide letters: uppercase M and W each occupy two physical display cells in maintenance text. Their seven-segment approximations use only existing segments; maintenance scrolling includes the extra cells. Other characters keep their existing patterns.

## Bluetooth receiver integration (Pi 4B / Debian 13)
Stop the panel and any manually running bluealsa-aplay with Ctrl+C. Close the
manual bluetoothctl agent terminal too. After extracting this update, run:

    sudo bash setup_bluetooth.sh admin
    source .venv/bin/activate
    python seeburg_web.py

The setup installs BlueALSA, Python system D-Bus bindings, an on-demand audio
service, a timed pairing agent service, and a root-owned fixed-operation helper.
It grants only the five helper operations on/off/pair/cancel/status to admin.
The panel itself runs as admin, never as root. Re-run setup after an update to
Bluetooth helper files. The headphone output is fixed to Headphones, device 0.
No music folders or library database are changed by Bluetooth setup.

Unlock maintenance, then use Audio mode -> Bluetooth mode. The display shows BT.
The current song position and paused state are saved in memory; MPV stops to
release the ALSA device. The queue stays intact. Jukebox mode stops the receiver and pairing agent, powers off the Bluetooth
adapter (disconnecting devices and preventing reconnects), then
reloads the saved track and seeks to its saved position (approximate for MP3).
If the song was paused, it remains paused. Selection entry is disabled during
Bluetooth mode. Track/queue resume state is lost on panel restart, as before.
A failed Bluetooth start triggers service cleanup before resuming MPV.

Use Pair for 120 seconds to pair a new phone as SeeBurgController. The agent
accepts pairing during that window and trusts paired devices for reconnects.
Discoverability and pairability close at timeout, Close pairing, leaving
Bluetooth mode, or stopping the panel. Existing paired phones can reconnect
without opening pairing. Status shows connected Bluetooth devices (not proof
that a device is currently sending audio). Pairing runs under systemd so its
time limit applies even if the browser disconnects. A server crash may leave
Bluetooth audio running; startup cleans up the audio and pairing services
and powers Bluetooth off before allowing jukebox playback.
The audio service is deliberately not enabled at boot; the panel begins in
jukebox mode with Bluetooth powered off. Entering Bluetooth mode powers it
on again. Phone disconnection keeps Bluetooth mode selected until you switch.

The physical audio meter remains independent. The optional web source meter
currently analyzes MPV music files only, so it does not show Bluetooth audio.
Software tests mock service changes, pairing and audio; confirm actual mode
switches and timed pairing on the Pi after installation.

## Album card export
Unlock Maintenance and download JSON or CSV from Album card export.
Both formats include all registered albums and ordered tracks. JSON provides
a versioned nested schema for card-generation scripts; CSV provides a flat
table for import tools. See ALBUM_CARD_EXPORT.md for the format and standalone
catalog_export.py usage. This export does not stop playback or include music.

## Physical hardware layer
See HARDWARE.md for the proposed GPIO assignments, keypad test and DM1000
shift-register wiring. hardware.json is optional and disabled by default.
setup_hardware.sh installs GPIO support, and install.sh --hardware includes it
in a fresh setup. The keypad and browser share selection and maintenance logic.
Top VFD output requires electrical/polarity confirmation before enabling.
