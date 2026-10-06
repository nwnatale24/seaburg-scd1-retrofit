"""Versioned album-card metadata exports; no playback or file mutations."""
import csv
import io
import json
from datetime import datetime, timezone

CSV_FIELDS = ["disk_number", "disk_label", "artist", "album_title", "track_count",
              "track_number", "track_label", "selection", "track_title", "file_path"]

def catalog(db):
    albums = []
    for disk, artist, title in db.execute(
        "SELECT disk_id,artist,title FROM disks ORDER BY disk_id"
    ).fetchall():
        tracks = [
            dict(track_number=number, track_label=f"{number:02d}",
                 selection=f"{disk:02d}{number:02d}", title=track_title,
                 file_path=path)
            for number, track_title, path in db.execute(
                "SELECT track_id,title,file_path FROM tracks WHERE disk_id=? ORDER BY track_id",
                (disk,)
            ).fetchall()
        ]
        albums.append(dict(disk_number=disk, disk_label=f"{disk:02d}",
                           artist=artist, title=title, track_count=len(tracks), tracks=tracks))
    return dict(schema="seeburg.album-catalog", schema_version=1,
                exported_at=datetime.now(timezone.utc).isoformat(),
                album_count=len(albums), track_count=sum(a["track_count"] for a in albums),
                albums=albums)

def serialize(db, format):
    if format not in ("json", "csv"):
        raise ValueError("Export format must be json or csv")
    data = catalog(db)
    if format == "json":
        return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for album in data["albums"]:
        for track in album["tracks"] or [None]:
            writer.writerow(dict(
                disk_number=album["disk_number"], disk_label=album["disk_label"],
                artist=album["artist"], album_title=album["title"], track_count=album["track_count"],
                track_number=track["track_number"] if track else "",
                track_label=track["track_label"] if track else "",
                selection=track["selection"] if track else "",
                track_title=track["title"] if track else "",
                file_path=track["file_path"] if track else ""))
    return output.getvalue().encode("utf-8-sig")

if __name__ == "__main__":
    import argparse
    import sqlite3
    from pathlib import Path
    parser = argparse.ArgumentParser(description="Export album-card metadata from the registry")
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parent / "data")
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    with sqlite3.connect((options.data.resolve() / "jukebox.db").as_uri() + "?mode=ro", uri=True) as db:
        payload = serialize(db, options.format)
    options.output.write_bytes(payload)
    print(f"Exported {options.output}")
