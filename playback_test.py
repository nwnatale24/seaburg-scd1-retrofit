#!/usr/bin/env python3
"""Play a selected music file, or the first registered track, through ALSA."""
import argparse
import shutil
import sqlite3
import subprocess
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("file", nargs="?", type=Path)
parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parent / "data")
parser.add_argument("--audio-device", default="plughw:CARD=Headphones,DEV=0")
options = parser.parse_args()
song = options.file
if song is None:
    database = options.data.resolve() / "jukebox.db"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT file_path FROM tracks ORDER BY disk_id,track_id LIMIT 1").fetchone()
    if not row:
        raise SystemExit("No registered tracks. Add music first.")
    song = options.data / row[0]
if not song.is_file():
    raise SystemExit(f"Music file not found: {song}")
if not shutil.which("mpv"):
    raise SystemExit("Install mpv first.")
print(f"Playing {song}")
try:
    subprocess.run(["mpv", "--vid=no", "--input-terminal=no", "--ao=alsa",
                    "--audio-device=alsa/" + options.audio_device, str(song)], check=True)
except KeyboardInterrupt:
    print("\nPlayback stopped.")
