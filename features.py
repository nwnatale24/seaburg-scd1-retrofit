"""Persistent counter and physical-style maintenance menu."""
import queue
import subprocess
import threading
import time

FUNCTIONS = {
    "1": "TOTAL SONGS PLAYED",
    "2": "RUN SELF TEST",
    "3": "WEB ADDRESS",
    "4": "SWITCH AUDIO MODE",
    "5": "BLUETOOTH PAIRING",
    "6": "NOT ASSIGNED",
    "8": "NOT ASSIGNED",
    "7": "REBOOT SYSTEM",
    "9": "EXIT MAINTENANCE",
}

def display_cells(text):
    """Expand wide letters into physical seven-segment cell pairs.

    Private-use characters identify halves; the browser maps each to segments.
    Keep expansion before scrolling so a wide letter consumes two real cells.
    """
    return text.upper().replace("M", "\ue000\ue001").replace("W", "\ue002\ue003")

class Features:
    def __init__(self, controller):
        self.c = controller
        self.auxiliary = {key: False for key in
                          ["plus", "left1", "right1", "right2"] +
                          [f"{kind}{i}" for i in range(6) for kind in ("dot", "comma")]}
        self.all_segments = False
        self.address_dots = set()
        with self.c.db:
            self.c.db.execute("CREATE TABLE IF NOT EXISTS system_stats (key TEXT PRIMARY KEY,value INTEGER NOT NULL)")
            self.c.db.execute("INSERT OR IGNORE INTO system_stats VALUES('songs_played',0)")
        self._button_sources={}
        self.held=set()
        self.hold_started=None
        self.hold_expires=0
        self.hold_latched=False
        self.mode=False
        self.phase="MENU"
        self.selected=None
        self.menu_text="MAINTENANCE MODE"
        self.menu_start=time.monotonic()
        self.generation=0
        self.results=queue.SimpleQueue()
        self.job_running=False
        self.web_address="http://SeeBurgController.local:8080/"

    def count(self):
        return self.c.db.execute("SELECT value FROM system_stats WHERE key='songs_played'").fetchone()[0]

    def set_segments(self, request):
        """Shared segment outputs for diagnostics and a future hardware driver."""
        if request.get("reset") is True:
            self.auxiliary = dict.fromkeys(self.auxiliary, False)
            self.all_segments = False
        elif "all" in request:
            if type(request["all"]) is not bool:
                raise ValueError("all must be a boolean")
            self.all_segments = request["all"]
        else:
            key=request.get("segment")
            if key not in self.auxiliary or type(request.get("enabled")) is not bool:
                raise ValueError("Unknown segment or invalid enabled value")
            self.auxiliary[key]=request["enabled"]
            self.all_segments=False
        return dict(message="Display segment outputs updated")

    def completed(self):
        with self.c.db:
            self.c.db.execute("UPDATE system_stats SET value=value+1 WHERE key='songs_played'")

    def buttons(self, held, source="web"):
        now=time.monotonic()
        held=set(held)
        if not held<= {"ENTER","RESET"}:
            raise ValueError("Only ENTER and RESET can be held")
        old=self._button_sources.get(source)
        started=(old[2] if old and old[0]==held and old[1]>=now
                 else now) if held=={"ENTER","RESET"} else None
        self._button_sources[source]=(held,now+2,started)
        self.refresh_buttons(now)

    def refresh_buttons(self, now):
        self._button_sources={s:v for s,v in self._button_sources.items() if v[1]>=now}
        self.held=set().union(*(v[0] for v in self._button_sources.values()))
        starts=[v[2] for v in self._button_sources.values() if v[2] is not None]
        self.hold_started=min(starts) if starts else None
        self.hold_expires=max((v[1] for v in self._button_sources.values()),default=0)
        if not starts:self.hold_latched=False

    def menu(self, text="MAINTENANCE MODE"):
        self.phase="MENU"
        self.selected=None
        self.menu_text=text
        self.menu_start=time.monotonic()
        self.generation+=1

    def tick(self):
        now=time.monotonic()
        self.refresh_buttons(now)
        if self.hold_started is not None and not self.hold_latched and now-self.hold_started>=10:
            self.hold_latched=True
            self.c.reset()
            self.mode=True
            self.menu()
            self.c.status="Maintenance mode: choose a function, then ENTER"
        while not self.results.empty():
            generation,text,status=self.results.get()
            self.job_running=False
            if generation==self.generation and self.mode:
                self.phase="RESULT"
                self.menu_text=text
                self.menu_start=now
                self.c.status=status

    def key(self,key):
        if not self.mode:
            return False
        if key=="RESET":
            self.menu()
            self.c.status="Maintenance menu: select 1, 2, 3, 4, 5, 7 or 9"
            return True
        if self.phase=="RUNNING":
            return True
        if key in FUNCTIONS:
            self.selected=key
            self.phase="CONFIRM"
            self.menu_text=key+" "+FUNCTIONS[key]
            self.menu_start=time.monotonic()
            self.c.status=FUNCTIONS[key]+": ENTER to run; RESET to return"
            return True
        if key=="ENTER" and self.phase=="CONFIRM":
            choice=self.selected
            if choice=="9":
                self.mode=False
                self.menu()
                self.c.reset()
            elif choice=="1":
                self.phase="RESULT"
                self.menu_text=str(self.count())
                self.c.status="Total completed songs: "+str(self.count())
                self.menu_start=time.monotonic()
            elif choice=="3":
                self.phase="RESULT"
                # Use digit-friendly spacing for seven-segment IP addresses.
                self.menu_text=self.web_address.upper().replace("HTTP://","").replace(":"," PORT ").replace("/"," ")
                self.menu_start=time.monotonic()
                self.c.status=self.web_address
            elif choice in ("4","5"):
                try:
                    command=("off" if self.c.bluetooth.mode else "on") if choice=="4" else "pair"
                    self.c.bluetooth.request(command)
                    self.menu_text="BT" if command=="on" else "PLAYFP" if command=="off" else "PAIR"
                    self.c.status="Bluetooth operation started; see web panel for status"
                except (ValueError,OSError) as exc:
                    self.menu_text="FAIL";self.c.status=str(exc)
                self.phase="RESULT";self.menu_start=time.monotonic()
            elif choice in ("6","8"):
                self.phase="RESULT"
                self.menu_text="NONE"
                self.c.status="This maintenance function is not assigned yet"
                self.menu_start=time.monotonic()
            elif choice in ("2","7"):
                if self.job_running:
                    self.c.status="A maintenance job is already running"
                    return True
                self.phase="RUNNING"
                self.menu_text="TEST" if choice=="2" else "REBOOT"
                self.menu_start=time.monotonic()
                self.job_running=True
                generation=self.generation
                def job():
                    try:
                        if choice=="2":
                            from maintenance import Maintenance
                            result=Maintenance(self.c).run("selftest",{})
                            text,status="PASS",result["message"]
                        else:
                            result=subprocess.run(["sudo","-n","/usr/sbin/reboot"],
                                                  capture_output=True,text=True,timeout=10)
                            if result.returncode:
                                raise RuntimeError(result.stderr.strip() or "Reboot permission denied")
                            text,status="REBOOT","Reboot requested"
                    except Exception as exc:
                        text,status="FAIL",str(exc)
                    self.results.put((generation,text,status))
                threading.Thread(target=job,daemon=True).start()
        return True

    def scroll(self,text,elapsed,step):
        padded="      "+display_cells(text)+"      "
        index=int(elapsed/step)%max(1,len(padded)-5)
        return padded[index:index+6].ljust(6)

    def scroll_address(self, text, elapsed, step):
        cells=[(" ",False)]*6
        for ch in display_cells(text):
            if ch=="." and cells:
                cells[-1]=(cells[-1][0],True)
            else:
                cells.append((ch,False))
        cells += [(" ",False)]*6
        index=int(elapsed/step)%max(1,len(cells)-5)
        frame=cells[index:index+6]
        self.address_dots={i for i,(_,dot) in enumerate(frame) if dot}
        return "".join(ch for ch,_ in frame).ljust(6)

    def display(self, normal):
        now=time.monotonic()
        self.address_dots=set()
        if self.mode:
            if self.phase=="RESULT" and self.selected=="3":
                return self.scroll_address(self.menu_text,now-self.menu_start,.35)
            if self.phase=="RESULT" and self.selected=="1":
                number=self.menu_text
                if len(number)<=6:
                    return number.rjust(6)
            cells=display_cells(self.menu_text)
            if self.phase in ("RESULT","RUNNING") and len(cells)<=6:
                return cells.ljust(6)
            return self.scroll(self.menu_text,now-self.menu_start,.35)
        return normal

    def state(self):
        now=time.monotonic()
        progress=0 if self.hold_started is None else min(10,now-self.hold_started)
        auxiliary=dict(self.auxiliary)
        for i in self.address_dots:
            auxiliary[f"dot{i}"]=True
        return dict(songs_played=self.count(),display_auxiliary=auxiliary,
                    display_all_segments=self.all_segments,
                    maintenance_mode=self.mode,maintenance_phase=self.phase,
                    maintenance_function=self.selected,maintenance_text=self.menu_text if self.mode else "",
                    hold_seconds=round(progress,1),web_address=self.web_address)
