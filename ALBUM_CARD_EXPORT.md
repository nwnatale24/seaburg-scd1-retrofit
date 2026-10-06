# Album card metadata export

Unlock Maintenance, then use **Album card export → Download JSON** or
**Download CSV**. Downloads contain the current database registry, without
audio files, access tokens, passwords or absolute server paths. Exporting does
not rescan folders, stop playback or change the database.

Use JSON for another script. The versioned contract is:
- schema: "seeburg.album-catalog"; schema_version: 1.
- exported_at: UTC timestamp; album_count and track_count: totals.
- albums: sorted by disk_number.
- Each album: disk_number (integer), disk_label (two-character string),
  artist, title, track_count, tracks.
- Each track: track_number (integer), track_label (two-character string),
  selection (four-character string, disk then track), title, file_path.
- tracks are sorted numerically; empty albums have an empty tracks array.
- file_path is the registry's music path, relative to data.
- Selection codes and labels are strings: retain leading zeros.
- Missing music files still have their registered metadata exported.

CSV has one row per track, with album fields repeated. Empty albums have one
row with empty track fields. Headers:
disk_number,disk_label,artist,album_title,track_count,track_number,track_label,selection,track_title,file_path

CSV uses UTF-8 with a BOM and standard quoting for commas, quotes and newlines.
When importing CSV into a spreadsheet, set disk_label, track_label and
selection columns to Text to preserve leading zeros.

## Standalone export on the Pi

No server, MPV or Bluetooth helper is started by this script:

    python catalog_export.py --format json --output album-catalog.json
    python catalog_export.py --format csv --output album-catalog.csv

The default registry is data/jukebox.db beside the script.
Use --data /path/to/data for another registry. --output specifies the output
file and overwrites that file if it already exists.

## Consuming JSON in a card-generation script

    import json
    from pathlib import Path

    catalog = json.loads(Path("album-catalog.json").read_text(encoding="utf-8"))
    if (catalog["schema"], catalog["schema_version"]) != ("seeburg.album-catalog", 1):
        raise ValueError("Unsupported catalog format")
    for album in catalog["albums"]:
        heading = f'{album["disk_label"]} · {album["artist"]} · {album["title"]}'
        lines = [f'{track["track_label"]}  {track["title"]}'
                 for track in album["tracks"]]
        # Pass heading and lines to your card layout/printing function.

These are metadata exports, not database backups or music transfers.
The panel does not yet import these files or render printable cards.
A card generator can use the JSON without knowing the SQLite schema.
