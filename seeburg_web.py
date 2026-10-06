#!/usr/bin/env python3
"""Local Seeburg panel. Uses the existing data/jukebox.db schema."""
import argparse
import array
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
import math
import os
from http.cookies import SimpleCookie
from maintenance import Maintenance
from features import Features
from bluetooth_mode import BluetoothMode
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlparse, parse_qs

class Meter:
    def __init__(self):
        self.frames = []
        self.error = ""
        self.stop = threading.Event()
        self.thread = None
        self.process = None

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)

    def start(self, path):
        self.close()
        self.frames = []
        self.error = ""
        self.stop = threading.Event()
        stop = self.stop
        def analyze():
            try:
                with subprocess.Popen(
                    ["ffmpeg", "-v", "error", "-i", str(path),
                     "-vn", "-ac", "2", "-ar", "8000",
                     "-f", "s16le", "pipe:1"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
                ) as proc:
                    self.process = proc
                    try:
                        # 400 stereo samples = 50 ms. Decode ahead of playback.
                        while not stop.is_set():
                            block = proc.stdout.read(1600)
                            if not block:
                                break
                            samples = array.array("h")
                            samples.frombytes(block[:len(block)//4*4])
                            if sys.byteorder != "little":
                                samples.byteswap()
                            peaks = [max((abs(v) for v in samples[c::2]), default=0)
                                     / 32768 for c in (0, 1)]
                            self.frames.append(peaks)
                            if len(self.frames) >= 144000:  # two-hour cap
                                self.error = "Meter analysis limit reached (2 hours)"
                                break
                        if proc.poll() is None:
                            proc.terminate()
                        proc.wait(timeout=2)
                        if not stop.is_set() and not self.frames:
                            self.error = "Could not analyze audio"
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
            except Exception as exc:
                self.error = str(exc)
        self.thread = threading.Thread(target=analyze, daemon=True)
        self.thread.start()

    def levels(self, position, paused):
        index = int(max(0, position) * 20)
        if paused or index >= len(self.frames):
            return [0, 0]
        # Same logarithmic span as the printed 0.1-100 scale (30 dB).
        return [max(0, min(1, (20*math.log10(max(p, 1e-9))+30)/30))
                for p in self.frames[index]]

class MPV:
    def __init__(self, log, audio_device=None):
        self.temp = tempfile.TemporaryDirectory(prefix="seeburg-")
        path = str(Path(self.temp.name)/"mpv.sock")
        args = ["mpv", "--idle=yes", "--vid=no", "--input-terminal=no",
                "--terminal=no", "--no-config", "--volume=100",
                "--input-ipc-server="+path]
        if audio_device:
            args.append("--audio-device="+audio_device)
        else:
            args.append("--ao=alsa")
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=log)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(.1)
        deadline = time.monotonic()+5
        try:
            while True:
                try:
                    self.sock.connect(path)
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    if self.proc.poll() is not None or time.monotonic()>deadline:
                        raise RuntimeError("MPV startup failed; inspect web_playback.log")
                    time.sleep(.05)
            self.buffer = b""
            self.sequence = 0
            for identifier, name in enumerate(["time-pos", "duration", "pause"], 1):
                self.send(["observe_property", identifier, name])
        except Exception:
            self.close()
            raise

    def send(self, command):
        self.sequence += 1
        self.sock.sendall((json.dumps({"command":command,
                                     "request_id":self.sequence})+"\n").encode())
        return self.sequence

    def events(self):
        # Drain available newline-delimited IPC messages.
        import select
        messages = []
        while select.select([self.sock], [], [], 0)[0]:
            data = self.sock.recv(65536)
            if not data:
                raise RuntimeError("MPV connection closed")
            self.buffer += data
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                messages.append(json.loads(line))
        return messages

    def close(self):
        if hasattr(self, "sock"):
            self.sock.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.temp.cleanup()

class Controller:
    def __init__(self, data, player):
        self.data = data
        if not (data/"jukebox.db").is_file():
            raise RuntimeError("Missing data/jukebox.db; run import_library.py")
        self.db = sqlite3.connect(data/"jukebox.db", check_same_thread=False)
        self.db.execute("SELECT disk_id, track_id, title, file_path FROM tracks LIMIT 1")
        self.player = player
        self.meter = Meter()
        self.meter_enabled = False
        self.queue = deque()
        self.current = None
        self.stage = "DISK"
        self.entry = ""
        self.disk = None
        self.disk_label = ""
        self.feedback = ""
        self.feedback_until = 0
        self.status = "Enter a disk number"
        self.position = 0
        self.duration = 0
        self.paused = False
        self.load_request = None
        self.load_deadline = 0
        self.features = Features(self)
        self.bluetooth = BluetoothMode(self)

    def reset(self):
        if hasattr(self,"features"):
            self.features.idle_start=time.monotonic()
        self.stage, self.entry, self.disk = "DISK", "", None
        self.disk_label = ""
        self.feedback = ""
        self.status = "Enter a disk number"

    def message(self, text):
        self.feedback = text
        self.feedback_until = time.monotonic()+1.5

    def key(self, key):
        if self.features.key(key):
            return
        if self.bluetooth.mode:
            self.status="Bluetooth mode: use maintenance function 4 to return to jukebox"
            return
        if key == "RESET":
            self.reset()
            return
        self.feedback = ""
        if len(key)==1 and key in "0123456789":
            if len(self.entry)<2:
                self.entry += key
            return
        if key != "ENTER" or not self.entry:
            return
        number = int(self.entry)
        if self.stage == "DISK":
            disk = self.db.execute("SELECT artist,title FROM disks WHERE disk_id=?",
                                   (number,)).fetchone()
            self.entry = ""
            if disk is None:
                self.message("NO DISK")
                return
            self.disk = number
            self.disk_label = f"{number:02} — {disk[0]} — {disk[1]}"
            self.stage = "TRACK"
            self.status = "Enter track, or single 0 for the whole disk"
            return
        whole = self.entry=="0"
        query = "SELECT disk_id,track_id,title,file_path FROM tracks WHERE disk_id=?"
        args = (self.disk,)
        if not whole:
            query += " AND track_id=?"
            args += (number,)
        rows = self.db.execute(query+" ORDER BY track_id",args).fetchall()
        self.entry = ""
        if not rows:
            self.message("NO TRACK")
            return
        if any(not (self.data/r[3]).is_file() for r in rows):
            self.message("NO FILE")
            return
        self.queue.extend(rows)
        self.reset()
        self.status = f"Added {len(rows)} track(s)"
        self.message("ADDED")

    def finish(self, status=None):
        self.current = None
        self.load_request = None
        self.position = self.duration = 0
        self.paused = False
        self.meter.close()
        if status:
            self.status = status

    def tick(self):
        self.bluetooth.tick()
        self.features.tick()
        for event in self.player.events():
            if event.get("event") == "property-change":
                name, value = event.get("name"), event.get("data")
                if name=="time-pos":
                    self.position = value or 0
                elif name=="duration":
                    self.duration = value or 0
                elif name=="pause":
                    self.paused = bool(value)
            elif event.get("event")=="file-loaded":
                self.load_deadline = 0
                if self.bluetooth.resume:
                    position,paused=self.bluetooth.resume
                    self.player.send(["seek",position,"absolute"])
                    self.player.send(["set_property","pause",paused])
                    self.bluetooth.resume=None
            elif event.get("event")=="end-file":
                if self.bluetooth.pending_stop:
                    self.bluetooth.pending_stop=False
                    continue
                reason = event.get("reason")
                if reason=="eof" and self.current is not None:
                    self.features.completed()
                self.finish("Playback error; advancing queue" if reason=="error" else None)
            elif event.get("request_id")==self.load_request:
                if event.get("error")!="success":
                    self.finish("Cannot load track: "+event.get("error","unknown"))
        if self.feedback and time.monotonic()>self.feedback_until:
            self.feedback = ""
        if self.current and self.load_deadline and time.monotonic()>self.load_deadline:
            raise RuntimeError("MPV load timeout; restart server and inspect log")
        if self.current is None and not self.bluetooth.mode and not self.bluetooth.pending_stop and not self.bluetooth.initializing:
            while self.queue:
                row = self.queue.popleft()
                path = self.data/row[3]
                if not path.is_file():
                    self.status = "Skipped missing file: "+row[2]
                    continue
                self.current = row
                self.position = self.duration = 0
                self.player.send(["set_property", "pause", False])
                self.load_request = self.player.send(["loadfile",str(path),"replace"])
                self.load_deadline = time.monotonic()+15
                if self.meter_enabled:
                    self.meter.start(path)
                break

    def action(self, action):
        if self.bluetooth.mode and action in ("pause","skip"):
            raise ValueError("Playback controls are unavailable in Bluetooth mode")
        if action=="pause":
            self.player.send(["cycle","pause"])
        elif action=="skip" and self.current:
            self.player.send(["stop"])
        elif action=="clear_queue":
            self.queue.clear()
        elif action=="enable_meter":
            if not shutil.which("ffmpeg"):
                self.status = "Install ffmpeg to enable the audio meter"
                return
            if not self.meter_enabled:
                self.meter_enabled = True
                if self.current:
                    self.meter.start(self.data/self.current[3])
        elif action=="disable_meter":
            self.meter_enabled = False
            self.meter.close()
            self.meter.frames = []
            self.meter.error = ""

    def state(self):
        display = "PLAYFP" if self.stage=="DISK" and not self.entry else (
            self.entry.rjust(2)+"  FP" if self.stage=="DISK"
            else f"{self.disk:02}"+self.entry.rjust(2)+"FP")
        display=self.features.display(display)
        if self.bluetooth.mode and not self.features.mode:
            display="  BT  "
        def track(row):
            return {"disk":row[0],"track":row[1],"title":row[2]}
        return dict(**self.features.state(),**self.bluetooth.state(),display=display,stage=self.stage,feedback=self.feedback,
                    status=self.status,disk_label=self.disk_label,
                    current=track(self.current) if self.current else None,
                    queue=[track(r) for r in self.queue],position=self.position,
                    duration=self.duration,paused=self.paused,
                    levels=self.meter.levels(self.position,self.paused)
                    if self.current and self.meter_enabled else [0,0],
                    meter_enabled=self.meter_enabled,
                    meter_status="Disabled • no background analysis"
                    if not self.meter_enabled else self.meter.error or
                    ("Source audio • synchronized to MPV position" if self.current
                     else "Source audio • idle"))

class Sessions:
    def __init__(self, password):
        self.password = password
        self.active = {}
        self.failures = {}
        self.lock = threading.Lock()

    def login(self, password, address):
        with self.lock:
            now = time.monotonic()
            attempts = [t for t in self.failures.get(address, []) if now-t<60]
            if len(attempts)>=10:
                raise ValueError("Too many attempts. Wait one minute.")
            if not isinstance(password,str) or not secrets.compare_digest(
                    password.encode(), self.password.encode()):
                attempts.append(now)
                self.failures[address] = attempts
                raise PermissionError("Incorrect password")
            identifier = secrets.token_urlsafe(32)
            self.active = {k:v for k,v in self.active.items() if v>now}
            self.active[identifier] = now+8*3600
            self.failures.pop(address,None)
            return identifier

    def valid(self, identifier):
        with self.lock:
            return self.active.get(identifier,0)>time.monotonic()

    def logout(self, identifier):
        with self.lock:
            self.active.pop(identifier,None)


def make_handler(controller, maintenance, lock, token, html, sessions):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self, status, body, content_type="application/json", cookie=None, download=None):
            if not isinstance(body,bytes):
                body=json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="'+download+'"')
            if cookie:
                self.send_header("Set-Cookie",cookie)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):
                pass

        def authorized(self):
            return secrets.compare_digest(self.headers.get("X-Seeburg-Token",""),token)

        def session_id(self):
            cookie=SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie",""))
                return cookie["seeburg_admin"].value if "seeburg_admin" in cookie else ""
            except Exception:
                return ""

        def admin(self):
            if not sessions.valid(self.session_id()):
                raise PermissionError("Maintenance login required")

        def do_GET(self):
            url=urlparse(self.path)
            if url.path=="/":
                supplied=parse_qs(url.query).get("token",[""])[0]
                if supplied and not secrets.compare_digest(supplied,token):
                    return self.reply(403,b"Open the full token URL printed in the Pi terminal.","text/plain")
                return self.reply(200,html.replace("__TOKEN__",token).encode(),"text/html; charset=utf-8")
            if not self.authorized():
                return self.reply(403,{"error":"Forbidden"})
            try:
                if url.path=="/api/state":
                    with lock:
                        state=controller.state()
                    hardware=getattr(controller,"hardware",None)
                    if hardware:state.update(hardware.state())
                    state["admin"]=sessions.valid(self.session_id())
                    return self.reply(200,state)
                self.admin()
                with lock:
                    if url.path=="/api/export":
                        from catalog_export import serialize
                        format=parse_qs(url.query).get("format",["json"])[0]
                        payload=serialize(controller.db,format)
                        content_type="application/json; charset=utf-8" if format=="json" else "text/csv; charset=utf-8"
                        return self.reply(200,payload,content_type,download="seeburg-album-catalog."+format)
                    if url.path=="/api/library":
                        result=maintenance.library()
                    elif url.path=="/api/files":
                        result=maintenance.explorer(parse_qs(url.query).get("path",[""])[0])
                    elif url.path=="/api/trash":
                        result=maintenance.trash_list()
                    else:
                        return self.reply(404,{"error":"Not found"})
                self.reply(200,result)
            except PermissionError as exc:
                self.reply(401,{"error":str(exc)})
            except (ValueError,OSError,sqlite3.Error) as exc:
                self.reply(400,{"error":str(exc)})

        def upload(self):
            self.admin()
            query=parse_qs(urlparse(self.path).query)
            folder=query.get("folder",[""])[0]
            filename=query.get("filename",[""])[0]
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=100*1024*1024:
                raise ValueError("Upload must be 1 byte–100 MiB")
            with lock:
                target=maintenance.validate_upload(folder,filename)
                if shutil.disk_usage(maintenance.data).free<length+50*1024*1024:
                    raise ValueError("Not enough free space")
            # Receive outside controller lock: music and queue keep advancing.
            temp_root=maintenance.data/".uploads"
            temp_root.mkdir(exist_ok=True)
            temporary=temp_root/secrets.token_hex(16)
            try:
                with temporary.open("xb") as output:
                    remaining=length
                    while remaining:
                        block=self.rfile.read(min(65536,remaining))
                        if not block:
                            raise ValueError("Incomplete upload")
                        output.write(block)
                        remaining-=len(block)
                probe=subprocess.run(["ffprobe","-v","error","-select_streams","a",
                    "-show_entries","stream=codec_name","-of","json",str(temporary)],
                    capture_output=True,text=True,timeout=15)
                if probe.returncode!=0 or not any(
                        stream.get("codec_name")=="mp3"
                        for stream in json.loads(probe.stdout).get("streams",[])):
                    raise ValueError("File is not a readable MP3")
                with lock:
                    self.admin()
                    target=maintenance.validate_upload(folder,filename)
                    temporary.rename(target)
                    try:
                        result=maintenance.rescan()
                    except Exception:
                        target.rename(temporary)
                        raise
                self.reply(200,{"message":"Uploaded and registered","registry":result})
            finally:
                temporary.unlink(missing_ok=True)

        def do_POST(self):
            if not self.authorized():
                return self.reply(403,{"error":"Forbidden"})
            try:
                url=urlparse(self.path)
                if url.path=="/api/upload":
                    return self.upload()
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=16384:
                    raise ValueError("Invalid request size")
                request=json.loads(self.rfile.read(length))
                if not isinstance(request,dict):
                    raise ValueError("Expected an object")
                if url.path=="/api/login":
                    identifier=sessions.login(request.get("password"),self.client_address[0])
                    return self.reply(200,{"message":"Maintenance unlocked"},
                        cookie="seeburg_admin="+identifier+"; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800")
                if url.path=="/api/logout":
                    sessions.logout(self.session_id())
                    return self.reply(200,{"message":"Logged out"},
                        cookie="seeburg_admin=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
                if url.path=="/api/hold":
                    self.admin()
                    held=request["held"]
                    if not isinstance(held,list):
                        raise ValueError("Invalid held buttons")
                    with lock:
                        controller.features.buttons(held)
                    return self.reply(200,{"ok":True})
                if url.path=="/api/key":
                    key=request["key"]
                    if key not in list("0123456789")+["ENTER","RESET"]:
                        raise ValueError("Invalid key")
                    with lock:
                        if controller.features.mode:
                            self.admin()
                        controller.key(key)
                    return self.reply(200,{"ok":True})
                self.admin()
                with lock:
                    if url.path=="/api/action":
                        action=request["action"]
                        if action not in ["pause","skip","clear_queue","enable_meter","disable_meter"]:
                            raise ValueError("Invalid action")
                        controller.action(action)
                        result={"ok":True}
                    elif url.path=="/api/maintenance":
                        result=maintenance.run(request["operation"],request)
                    else:
                        raise ValueError("Unknown endpoint")
                self.reply(200,result)
            except PermissionError as exc:
                self.reply(401,{"error":str(exc)})
            except (ValueError,KeyError,TypeError,OSError,sqlite3.Error,
                    subprocess.TimeoutExpired) as exc:
                self.reply(400,{"error":str(exc)})
    return Handler


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--host",default="0.0.0.0")
    parser.add_argument("--port",type=int,default=8080)
    parser.add_argument("--data",type=Path,default=Path(__file__).resolve().parent/"data")
    parser.add_argument("--audio-device")
    default_hardware=Path(__file__).resolve().parent/"hardware.json"
    parser.add_argument("--hardware-config",type=Path,default=default_hardware if default_hardware.exists() else None)
    options=parser.parse_args()
    if not shutil.which("mpv"):
        raise SystemExit("Install mpv with apt")
    token=secrets.token_urlsafe(24)
    html=(Path(__file__).resolve().parent/"web"/"index.html").read_text()
    sessions=Sessions(os.environ.get("SEEBURG_ADMIN_PASSWORD","admin"))
    lock=threading.RLock()
    log=(Path(__file__).resolve().parent/"web_playback.log").open("a")
    player=controller=server=hardware=None
    try:
        player=MPV(log,options.audio_device)
        controller=Controller(options.data.resolve(),player)
        from hardware import Hardware
        hardware=Hardware(options.hardware_config)
        controller.hardware=hardware
        controller.features.web_address=f"http://{socket.gethostname()}.local:{options.port}/"
        try:
            addresses=subprocess.run(["hostname","-I"],capture_output=True,text=True,timeout=2).stdout.split()
            ipv4=next((address for address in addresses if "." in address and not address.startswith("127.")),None)
            if ipv4:
                controller.features.web_address=f"http://{ipv4}:{options.port}/"
        except (OSError,subprocess.TimeoutExpired):
            pass
        handler=make_handler(controller,Maintenance(controller),lock,token,html,sessions)
        server=ThreadingHTTPServer((options.host,options.port),handler)
        server.daemon_threads=False
        original_get_request=server.get_request
        def bounded_request():
            client,address=original_get_request()
            client.settimeout(30)
            return client,address
        server.get_request=bounded_request
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(f"Open {controller.features.web_address}",flush=True)
        print(f"Alternate http://{socket.gethostname()}.local:{options.port}/",flush=True)
        print("Maintenance password: admin (unless overridden). Ctrl+C stops playback.",flush=True)
        while True:
            with lock:
                hardware.tick(controller)
                controller.tick()
                if hardware.running:hardware.update(controller.state())
            time.sleep(.05)
    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        if server:
            server.shutdown()
            server.server_close()
        if hardware:
            hardware.close()
        if controller:
            if controller.bluetooth.installed:
                try:
                    controller.bluetooth.close()
                except (OSError,subprocess.TimeoutExpired):
                    pass
            controller.meter.close()
            controller.db.close()
        if player:
            player.close()
        log.close()

if __name__=="__main__":
    main()
