#!/usr/bin/env python3
"""Standalone version of the web registry scan; no MPV or web server needed."""
import argparse
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from maintenance import Maintenance

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,default=Path(__file__).resolve().parent/"data")
    options=parser.parse_args()
    data=options.data.resolve()
    if not (data/"jukebox.db").is_file():
        raise SystemExit("Run the original import_library.py to create the database first")
    db=sqlite3.connect(data/"jukebox.db")
    controller=SimpleNamespace(data=data,db=db,queue=[],current=None,disk=None,reset=lambda:None)
    try:
        print(json.dumps(Maintenance(controller).rescan(),indent=2))
    except (ValueError,OSError,sqlite3.Error) as exc:
        raise SystemExit("Registry failed: "+str(exc))
    finally:
        db.close()

if __name__=="__main__":
    main()
