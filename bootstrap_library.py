#!/usr/bin/env python3
"""Initialize a fresh registry; leave existing registries intact."""
import argparse
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from maintenance import Maintenance

def initialize(data):
    data = data.resolve()
    data.mkdir(parents=True, exist_ok=True)
    database = data / "jukebox.db"
    if database.exists():
        with sqlite3.connect(database) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Existing registry failed its integrity check")
            db.execute("SELECT disk_id,artist,title FROM disks LIMIT 1")
            db.execute("SELECT disk_id,track_id,title,file_path FROM tracks LIMIT 1")
        return "Existing music registry preserved"
    temporary = data / ".jukebox-install.db"
    if temporary.exists():
        raise ValueError("A previous initialization file exists: " + str(temporary))
    try:
      with sqlite3.connect(temporary) as db:
        db.executescript("""
            CREATE TABLE disks (
                disk_id INTEGER PRIMARY KEY CHECK(disk_id BETWEEN 1 AND 99),
                artist TEXT NOT NULL, title TEXT NOT NULL);
            CREATE TABLE tracks (
                disk_id INTEGER NOT NULL, track_id INTEGER NOT NULL,
                title TEXT NOT NULL, file_path TEXT NOT NULL,
                PRIMARY KEY(disk_id,track_id));
            CREATE TABLE system_stats (key TEXT PRIMARY KEY,value INTEGER NOT NULL);
            INSERT INTO system_stats VALUES('songs_played',0);
        """)
        controller = SimpleNamespace(data=data, db=db, queue=[], current=None,
                                     disk=None, reset=lambda: None)
        result = Maintenance(controller).rescan()
      temporary.replace(database)
    except Exception:
      temporary.unlink(missing_ok=True)
      raise
    return f"Created registry: {result['albums']} albums, {result['tracks']} tracks"

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    options = parser.parse_args()
    print(initialize(options.data))
