"""Library operations confined to data; SQL changes use transactions."""
from pathlib import Path
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time

ALBUM = re.compile(r"^(\d{2}) - (.+?) - (.+)$")
TRACK = re.compile(r"^(\d{2}) - (.+)$")

def number(value):
    if isinstance(value, bool):
        raise ValueError("Number must be 01–99")
    text = str(value)
    if not text.isascii() or not text.isdigit() or not 1 <= int(text) <= 99:
        raise ValueError("Number must be 01–99")
    return int(text)

def name(value):
    if not isinstance(value, str):
        raise ValueError("Name must be text")
    value = value.strip()
    if not value or value in (".","..") or len(value)>150:
        raise ValueError("Name must contain 1–150 characters")
    if "/" in value or "\\" in value or any(ord(c)<32 for c in value):
        raise ValueError("Names cannot contain slashes or control characters")
    return value

class Maintenance:
    def __init__(self, controller):
        self.c = controller
        self.data = controller.data.resolve()
        self.db = controller.db

    def path(self, relative, allow_root=True):
        if not isinstance(relative, str):
            raise ValueError("Invalid path")
        rel = Path(relative)
        if rel.is_absolute() or ".." in rel.parts or any(p.startswith(".") for p in rel.parts):
            raise ValueError("Path must stay inside the music folders")
        candidate = self.data/rel
        # Reject symlinks, including symlinked parents.
        for part in [candidate, *candidate.parents]:
            if part == self.data.parent:
                break
            if part.is_symlink():
                raise ValueError("Symlinks are not supported")
        target = candidate.resolve()
        if not target.is_relative_to(self.data) or (not allow_root and target==self.data):
            raise ValueError("Invalid library path")
        return target

    def backup(self):
        destination = self.data/".backups"
        destination.mkdir(exist_ok=True)
        path = destination/(time.strftime("%Y%m%d-%H%M%S")+"-"+secrets.token_hex(3)+".db")
        with sqlite3.connect(path) as target:
            self.db.backup(target)
        return path.name

    def library(self):
        albums = []
        for disk, artist, title in self.db.execute(
            "SELECT disk_id,artist,title FROM disks ORDER BY disk_id"
        ):
            rows = self.db.execute(
                "SELECT track_id,title,file_path FROM tracks WHERE disk_id=? ORDER BY track_id",
                (disk,)
            ).fetchall()
            folders = [p for p in self.data.iterdir() if p.is_dir() and
                       ALBUM.fullmatch(p.name) and int(ALBUM.fullmatch(p.name)[1])==disk]
            albums.append(dict(disk=disk,artist=artist,title=title,
                folder=folders[0].name if len(folders)==1 else None,
                tracks=[dict(track=n,title=t,path=p,exists=self.path(p).is_file())
                        for n,t,p in rows]))
        return albums

    def explorer(self, relative=""):
        folder = self.path(relative)
        if not folder.is_dir():
            raise ValueError("Folder not found")
        entries = []
        for p in sorted(folder.iterdir(), key=lambda p:(not p.is_dir(),p.name.lower())):
            if p.name.startswith(".") or p.is_symlink():
                continue
            if p.is_dir() or p.suffix.lower()==".mp3":
                entries.append(dict(name=p.name,path=p.relative_to(self.data).as_posix(),
                    directory=p.is_dir(),size=0 if p.is_dir() else p.stat().st_size))
        return dict(path=folder.relative_to(self.data).as_posix(),entries=entries)

    def guard(self, folder):
        prefix = folder.relative_to(self.data).as_posix()+"/"
        rows = list(self.c.queue)+([self.c.current] if self.c.current else [])
        bluetooth=getattr(self.c,"bluetooth",None)
        if bluetooth and bluetooth.saved:
            rows.append(bluetooth.saved[0])
        if any(r[3].startswith(prefix) for r in rows):
            raise ValueError("This album is playing or queued. Finish/skip its tracks and clear its waiting selections before editing.")

    def folder_for(self, disk):
        found = [p for p in self.data.iterdir() if p.is_dir() and
                 ALBUM.fullmatch(p.name) and int(ALBUM.fullmatch(p.name)[1])==disk]
        if len(found)!=1:
            raise ValueError("Expected exactly one numbered folder for this disk")
        return self.path(found[0].name)

    def create_album(self, request):
        disk = number(request["disk"])
        artist, title = name(request["artist"]), name(request["title"])
        if " - " in artist:
            raise ValueError("Artist cannot contain ' - ' with this folder format")
        if self.db.execute("SELECT 1 FROM disks WHERE disk_id=?",(disk,)).fetchone():
            raise ValueError("Disk number already assigned")
        if any(ALBUM.fullmatch(p.name) and int(ALBUM.fullmatch(p.name)[1])==disk
               for p in self.data.iterdir() if p.is_dir()):
            raise ValueError("A folder already uses this disk number; rescan it first")
        folder = self.path(f"{disk:02} - {artist} - {title}",False)
        if folder.exists():
            raise ValueError("Folder already exists")
        self.backup()
        folder.mkdir()
        try:
            with self.db:
                self.db.execute("INSERT INTO disks(disk_id,artist,title) VALUES(?,?,?)",
                                (disk,artist,title))
        except Exception:
            folder.rmdir()
            raise
        return dict(message="Album created",folder=folder.name)

    def edit_album(self, request):
        old = number(request["disk"])
        new = number(request["new_disk"])
        artist, title = name(request["artist"]), name(request["title"])
        if " - " in artist:
            raise ValueError("Artist cannot contain ' - '")
        folder = self.folder_for(old)
        self.guard(folder)
        if old!=new and self.db.execute("SELECT 1 FROM disks WHERE disk_id=?",(new,)).fetchone():
            raise ValueError("Disk number already assigned")
        if old!=new and any(ALBUM.fullmatch(p.name) and int(ALBUM.fullmatch(p.name)[1])==new
                            for p in self.data.iterdir() if p.is_dir()):
            raise ValueError("A folder already uses that disk number")
        target = self.path(f"{new:02} - {artist} - {title}",False)
        if target!=folder and target.exists():
            raise ValueError("Destination folder already exists")
        rows = self.db.execute("SELECT track_id,title,file_path FROM tracks WHERE disk_id=?",(old,)).fetchall()
        self.backup()
        if folder!=target:
            folder.rename(target)
        try:
            with self.db:
                self.db.execute("DELETE FROM tracks WHERE disk_id=?",(old,))
                self.db.execute("DELETE FROM disks WHERE disk_id=?",(old,))
                self.db.execute("INSERT INTO disks(disk_id,artist,title) VALUES(?,?,?)",(new,artist,title))
                for n,t,path in rows:
                    suffix = Path(path).relative_to(folder.relative_to(self.data))
                    self.db.execute("INSERT INTO tracks VALUES(?,?,?,?)",
                                    (new,n,t,(target.relative_to(self.data)/suffix).as_posix()))
        except Exception:
            if folder!=target:
                target.rename(folder)
            raise
        if self.c.disk==old:
            self.c.reset()
        return dict(message="Album updated")

    def edit_track(self, request):
        disk, old, new = number(request["disk"]),number(request["track"]),number(request["new_track"])
        title = name(request["title"])
        folder = self.folder_for(disk)
        self.guard(folder)
        row = self.db.execute("SELECT file_path FROM tracks WHERE disk_id=? AND track_id=?",(disk,old)).fetchone()
        if not row:
            raise ValueError("Track not found")
        if old!=new and self.db.execute("SELECT 1 FROM tracks WHERE disk_id=? AND track_id=?",(disk,new)).fetchone():
            raise ValueError("Track number already assigned")
        source = self.path(row[0],False)
        if not source.is_file():
            raise ValueError("Track file missing")
        target = folder/f"{new:02} - {title}.mp3"
        if source!=target and target.exists():
            raise ValueError("Destination file already exists")
        self.backup()
        if source!=target:
            source.rename(target)
        try:
            with self.db:
                self.db.execute("UPDATE tracks SET track_id=?,title=?,file_path=? WHERE disk_id=? AND track_id=?",
                    (new,title,target.relative_to(self.data).as_posix(),disk,old))
        except Exception:
            if source!=target:
                target.rename(source)
            raise
        return dict(message="Track updated")

    def trash(self, request):
        path = self.path(request["path"],False)
        if not path.exists():
            raise ValueError("File or folder missing")
        folder = path if path.is_dir() else path.parent
        if not ALBUM.fullmatch(folder.name) or folder.parent!=self.data:
            raise ValueError("Only album folders and their MP3 files can be removed")
        self.guard(folder)
        if path.is_file() and path.suffix.lower()!=".mp3":
            raise ValueError("Only MP3 files can be removed")
        self.backup()
        trash = self.data/".trash"/(time.strftime("%Y%m%d-%H%M%S")+"-"+secrets.token_hex(3))
        trash.mkdir(parents=True)
        relative = path.relative_to(self.data).as_posix()
        (trash/"original.txt").write_text(relative)
        path.rename(trash/path.name)
        try:
            with self.db:
                if path==folder:
                    disk=int(ALBUM.fullmatch(folder.name)[1])
                    self.db.execute("DELETE FROM tracks WHERE disk_id=?",(disk,))
                    self.db.execute("DELETE FROM disks WHERE disk_id=?",(disk,))
                    if self.c.disk==disk:
                        self.c.reset()
                else:
                    self.db.execute("DELETE FROM tracks WHERE file_path=?",(relative,))
        except Exception:
            (trash/path.name).rename(path)
            raise
        return dict(message="Moved to recoverable trash",trash_id=trash.name)

    def trash_list(self):
        root=self.data/".trash"
        if not root.exists():
            return []
        return [dict(id=p.name,original=(p/"original.txt").read_text())
                for p in sorted(root.iterdir()) if p.is_dir() and (p/"original.txt").is_file()]

    def restore(self, request):
        identifier=name(request["id"])
        root=self.data/".trash"/identifier
        if not root.is_dir():
            raise ValueError("Trash entry missing")
        relative=(root/"original.txt").read_text()
        target=self.path(relative,False)
        if target.exists():
            raise ValueError("Original location is already occupied")
        folder=target if ALBUM.fullmatch(target.name) else target.parent
        if folder.exists():
            self.guard(folder)
        target.parent.mkdir(parents=True,exist_ok=True)
        source=root/target.name
        source.rename(target)
        try:
            result=self.rescan()
        except Exception:
            target.rename(source)
            raise
        shutil.rmtree(root)
        return dict(message="Restored and rescanned",result=result)

    def rescan(self):
        records=[];seen=set()
        for folder in sorted(self.data.iterdir()):
            if not folder.is_dir() or folder.name.startswith("."):
                continue
            self.path(folder.name)
            match=ALBUM.fullmatch(folder.name)
            if not match:
                raise ValueError("Invalid folder: "+folder.name)
            disk=number(match[1])
            if disk in seen:
                raise ValueError("Duplicate disk number")
            seen.add(disk)
            tracks=[];numbers=set()
            for file in sorted(folder.iterdir()):
                if not file.is_file() or file.suffix.lower()!=".mp3":
                    continue
                self.path(file.relative_to(self.data).as_posix())
                m=TRACK.fullmatch(file.stem)
                if not m:
                    raise ValueError("Invalid track filename: "+file.name)
                n=number(m[1])
                if n in numbers:
                    raise ValueError("Duplicate track number in "+folder.name)
                numbers.add(n)
                tracks.append((disk,n,m[2].strip(),file.relative_to(self.data).as_posix()))
            records.append((disk,match[2].strip(),match[3].strip(),tracks))
        # Missing folders are reported by health checks; not silently deleted.
        self.backup()
        with self.db:
            for disk,artist,title,tracks in records:
                self.db.execute("""INSERT INTO disks(disk_id,artist,title) VALUES(?,?,?)
                    ON CONFLICT(disk_id) DO UPDATE SET artist=excluded.artist,title=excluded.title""",
                    (disk,artist,title))
                self.db.execute("DELETE FROM tracks WHERE disk_id=?",(disk,))
                self.db.executemany("INSERT INTO tracks(disk_id,track_id,title,file_path) VALUES(?,?,?,?)",tracks)
        return dict(message="Registry refreshed",albums=len(records),
                    tracks=sum(len(r[3]) for r in records))

    def validate_upload(self, folder, filename):
        directory=self.path(folder,False)
        if directory.parent!=self.data or not directory.is_dir() or not ALBUM.fullmatch(directory.name):
            raise ValueError("Choose a numbered album folder")
        self.guard(directory)
        filename=name(filename)
        if Path(filename).suffix.lower()!=".mp3" or not TRACK.fullmatch(Path(filename).stem):
            raise ValueError("Use filenames such as 01 - Track Title.mp3")
        track=number(TRACK.fullmatch(Path(filename).stem)[1])
        disk=int(ALBUM.fullmatch(directory.name)[1])
        target=directory/filename
        if target.exists() or self.db.execute("SELECT 1 FROM tracks WHERE disk_id=? AND track_id=?",(disk,track)).fetchone():
            raise ValueError("Track already exists; edit or trash it first")
        return target

    def health(self):
        missing=[]
        for disk,track,path in self.db.execute("SELECT disk_id,track_id,file_path FROM tracks"):
            try:
                if not self.path(path).is_file():
                    missing.append(f"{disk:02}-{track:02}: {path}")
            except ValueError as exc:
                missing.append(str(exc))
        return dict(database=self.db.execute("PRAGMA integrity_check").fetchone()[0],
            albums=self.db.execute("SELECT count(*) FROM disks").fetchone()[0],
            tracks=self.db.execute("SELECT count(*) FROM tracks").fetchone()[0],
            missing=missing,mpv=shutil.which("mpv"),ffmpeg=shutil.which("ffmpeg"),
            free_mb=round(shutil.disk_usage(self.data).free/1024**2))

    def run(self, operation, request):
        actions={"create_album":self.create_album,"edit_album":self.edit_album,
                 "edit_track":self.edit_track,"trash":self.trash,"restore":self.restore}
        if operation in actions:
            return actions[operation](request)
        if operation=="rescan":
            return self.rescan()
        if operation=="bluetooth":
            return self.c.bluetooth.request(request["command"])
        if operation=="display_segments":
            return self.c.features.set_segments(request)
        if operation=="selftest":
            tests=Path(__file__).resolve().parent/"tests"
            output=[]
            for filename in ("test_controller.py","test_maintenance.py","test_features.py","test_bluetooth.py","test_install.py","test_hardware.py"):
                result=subprocess.run([sys.executable,str(tests/filename)],
                                      capture_output=True,text=True,timeout=30)
                output.append(result.stdout+result.stderr)
                if result.returncode:
                    raise ValueError("Self-test failed:\n"+"\n".join(output)[-16000:])
            return dict(message="Controller and maintenance self-tests passed",
                        output="\n".join(output)[-16000:])
        if operation=="original_importer":
            script=self.data.parent/"import_library.py"
            if not script.is_file():
                raise ValueError("import_library.py is not in the project folder")
            if self.c.current or self.c.queue or (getattr(self.c,"bluetooth",None) and self.c.bluetooth.saved):
                raise ValueError("Run the original importer when playback and queue are idle")
            backup=self.backup()
            result=subprocess.run([sys.executable,str(script)],cwd=script.parent,
                                  capture_output=True,text=True,timeout=30)
            if result.returncode:
                raise ValueError("Importer failed (backup "+backup+"):\n"+
                                 (result.stdout+result.stderr)[-12000:])
            return dict(message="Original importer completed",
                        output=result.stdout[-12000:],backup=backup)
        if operation=="health":
            return self.health()
        if operation=="backup":
            return dict(message="Database backed up",file=self.backup())
        if operation=="logs":
            log=self.data.parent/"web_playback.log"
            if not log.exists():
                return dict(log="No log yet")
            with log.open("rb") as f:
                f.seek(max(0,log.stat().st_size-20000))
                return dict(log=f.read().decode(errors="replace"))
        if operation=="test_track":
            disk,track=number(request["disk"]),number(request["track"])
            row=self.db.execute("SELECT disk_id,track_id,title,file_path FROM tracks WHERE disk_id=? AND track_id=?",(disk,track)).fetchone()
            if not row or not self.path(row[3]).is_file():
                raise ValueError("Track or file missing")
            self.c.queue.append(row)
            return dict(message="Test track added to queue")
        raise ValueError("Unknown maintenance operation")
