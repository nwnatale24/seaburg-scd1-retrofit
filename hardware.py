"""Optional local GPIO I/O. Workers never mutate the controller or SQLite."""
import copy
import json
import queue
import threading
import time
from pathlib import Path

SEGMENTS = dict(zip("0123456789", ["abcdef","bc","abdeg","abcdg","bcfg","acdfg","acdefg","abc","abcdefg","abcdfg"]))
SEGMENTS.update(dict(P="abefg",L="def",A="abcefg",Y="bcdfg",F="aefg",B="cdefg",C="adef",
 D="bcdeg",E="adefg",G="acdef",H="bcefg",I="bc",J="bcde",K="bcefg",M="abcef",
 N="ceg",O="abcdef",Q="abcfg",R="eg",S="acdfg",T="defg",U="bcdef",V="cde",
 W="bcdef",X="bcefg",Z="abdeg"))
SEGMENTS.update({"-":"g"," ":"","\ue000":"abef","\ue001":"abcf","\ue002":"cdef","\ue003":"bcde"})
AUX_CELLS = {"plus":0,"left1":0,"right1":5,"right2":5}
AUX_CELLS.update({f"{kind}{i}":i for i in range(6) for kind in ("dot","comma")})

def validate(config):
    """Reject overlapping pins or incomplete output maps before opening GPIO."""
    if not isinstance(config, dict):
        raise ValueError("Hardware configuration must be an object")
    for section in ("keypad","lamps","display"):
        if not isinstance(config.get(section), dict):
            raise ValueError("Missing hardware section: "+section)
    for section in [config, config["keypad"], config["lamps"], config["display"]]:
        if type(section.get("enabled")) is not bool:
            raise ValueError("Hardware enabled flags must be booleans")
    if type(config.get("gpiochip")) is not int or config["gpiochip"] < 0:
        raise ValueError("gpiochip must be a nonnegative integer")
    assigned = []
    k=config["keypad"]
    if k["enabled"]:
        if len(k["rows"])!=4 or len(k["columns"])!=3:
            raise ValueError("Keypad needs four rows and three columns")
        if k["keys"] != [["1","2","3"],["4","5","6"],["7","8","9"],["ENTER","0","RESET"]]:
            raise ValueError("Keypad key matrix must match the Seeburg layout")
        if not 10 <= k["debounce_ms"] <= 200 or not 2 <= k["scan_ms"] <= 50:
            raise ValueError("Invalid keypad timing")
        assigned += k["rows"] + k["columns"]
    lamps=config["lamps"]
    if lamps["enabled"]:
        for name, output in lamps["outputs"].items():
            if name not in ("disk","track","reserved1","reserved2") or type(output["active_low"]) is not bool:
                raise ValueError("Invalid lamp output")
            assigned.append(output["gpio"])
    d=config["display"]
    if d["enabled"]:
        if d.get("electrical_interface_confirmed") is not True:
            raise ValueError("Confirm display logic levels, polarity and driver wiring first")
        if type(d["register_count"]) is not int or not 2 <= d["register_count"] <= 4:
            raise ValueError("Display needs 2–4 configured registers")
        if not 1 <= d["slot_ms"] <= 5:
            raise ValueError("Display slot_ms must be 1–5")
        if type(d["grids_active_low"]) is not bool or type(d["segments_active_low"]) is not bool:
            raise ValueError("Display polarity flags must be booleans")
        assigned += [d["data"],d["clock"],d["latch"],d["oe"]]
        if len(d["grid_bits"])!=6 or set(d["segment_bits"])!=set("abcdefg"):
            raise ValueError("Map all six grids and A–G")
        if set(d["auxiliary_bits"])-set(AUX_CELLS):
            raise ValueError("Unknown display auxiliary name")
        bits=d["grid_bits"]+list(d["segment_bits"].values())+list(d["auxiliary_bits"].values())
        if any(type(b) is not int or not 0<=b<8*d["register_count"] for b in bits) or len(set(bits))!=len(bits):
            raise ValueError("Display output bits must be unique and inside register chain")
    if any(type(pin) is not int or not 2<=pin<=27 for pin in assigned):
        raise ValueError("Use BCM GPIO numbers 2–27")
    if len(set(assigned))!=len(assigned):
        raise ValueError("GPIO assigned to more than one function")
    return config

def load_config(path):
    try:
        return validate(json.loads(Path(path).read_text()))
    except (KeyError,TypeError) as exc:
        raise ValueError("Malformed hardware configuration: "+str(exc)) from exc

class GPIO:
    """lgpio kernel line backend. No sudo or network GPIO daemon."""
    def __init__(self, chip):
        import lgpio
        self.lg = lgpio
        self.handle = lgpio.gpiochip_open(chip)
        self.claimed=set()
        self.lock=threading.RLock()
    def input(self, pin, pull_up=False):
        with self.lock:
            self.free(pin)
            flag = (getattr(self.lg,"SET_PULL_UP", getattr(self.lg,"SET_BIAS_PULL_UP",32))
                    if pull_up else getattr(self.lg,"SET_PULL_NONE", getattr(self.lg,"SET_BIAS_DISABLE",128)))
            self.lg.gpio_claim_input(self.handle,pin,flag)
            self.claimed.add(pin)
    def output(self, pin, value=0):
        with self.lock:
            self.free(pin)
            self.lg.gpio_claim_output(self.handle,pin,int(value))
            self.claimed.add(pin)
    def free(self, pin):
        with self.lock:
            if pin in self.claimed:
                self.lg.gpio_free(self.handle,pin)
                self.claimed.remove(pin)
    def read(self, pin):
        return self.lg.gpio_read(self.handle,pin)
    def write(self, pin, value):
        self.lg.gpio_write(self.handle,pin,int(value))
    def close(self):
        with self.lock:
            for pin in list(self.claimed):
                self.free(pin)
            self.lg.gpiochip_close(self.handle)

class MatrixScanner:
    def __init__(self, gpio, config):
        self.gpio= gpio; self.config=config
        for pin in config["rows"]: gpio.input(pin)
        for pin in config["columns"]: gpio.input(pin,pull_up=True)
    def scan(self):
        found=set()
        for row,pin in enumerate(self.config["rows"]):
            # All other rows remain high impedance, never driven high.
            self.gpio.output(pin,0)
            try:
                time.sleep(.0002)
                for column,input_pin in enumerate(self.config["columns"]):
                    if self.gpio.read(input_pin)==0:
                        found.add((row,column))
            finally:
                self.gpio.input(pin)
        # A diode-less rectangle can create phantom keys. Suppress the whole
        # ambiguous set until release; ENTER+RESET are on the same safe row.
        if len(found)>=3 and len({r for r,c in found})>1 and len({c for r,c in found})>1:
            return set(), True
        return {self.config["keys"][r][c] for r,c in found},False

class KeyEdges:
    """Debounce sets, no autorepeat, control actions on release, chord suppression."""
    def __init__(self, debounce=.03):
        self.debounce=debounce; self.candidate=set();self.stable=set()
        self.since=0;self.chord=False
    def update(self, raw, now):
        raw=set(raw)
        if raw!=self.candidate:
            self.candidate=raw;self.since=now
        if raw==self.stable or now-self.since<self.debounce:
            return [],self.stable & {"ENTER","RESET"}
        previous=self.stable;self.stable=set(raw)
        held=self.stable & {"ENTER","RESET"}
        if held=={"ENTER","RESET"}:self.chord=True
        actions=sorted((self.stable-previous) & set("0123456789"))
        released=(previous-self.stable)&{"ENTER","RESET"}
        if not self.chord: actions+=sorted(released)
        if not held:self.chord=False
        return actions,held

class ShiftDisplay:
    def __init__(self,gpio,config):
        self.gpio=gpio;self.config=config
        # /OE must have a physical pull-up: software cannot cover boot/crashes.
        gpio.output(config["oe"],1)
        for name in ("data","clock","latch"):gpio.output(config[name],0)
        self.shift(self.blank_word())
    def blank_word(self):
        d=self.config; word=0
        if d["grids_active_low"]:
            for bit in d["grid_bits"]:word|=1<<bit
        if d["segments_active_low"]:
            for bit in [*d["segment_bits"].values(),*d["auxiliary_bits"].values()]:word|=1<<bit
        return word
    def words(self,state):
        d=self.config;words=[]
        text=state.get("display","").ljust(6)[:6]
        auxiliary=state.get("display_auxiliary",{})
        all_on=state.get("display_all_segments",False)
        for index,character in enumerate(text):
            word=self.blank_word()
            # Exactly one grid per time slot, including all-segments testing.
            word ^= 1<<d["grid_bits"][index]
            for segment in ("abcdefg" if all_on else SEGMENTS.get(character,"")):
                word ^= 1<<d["segment_bits"][segment]
            for name,bit in d["auxiliary_bits"].items():
                if AUX_CELLS[name]==index and (all_on or auxiliary.get(name,False)):
                    word ^= 1<<bit
            words.append(word)
        return words
    def shift(self,word):
        d=self.config;g=self.gpio
        with g.lock:
            g.write(d["oe"],1)
            g.write(d["latch"],0)
            # Nearest chip gets bits 0–7; Q7' carries data to the farther chip.
            for bit in reversed(range(d["register_count"]*8)):
                g.write(d["clock"],0);g.write(d["data"],bool(word & (1<<bit)))
                g.write(d["clock"],1)
            g.write(d["clock"],0)
            g.write(d["latch"],1);g.write(d["latch"],0)
    def show_slot(self,word):
        self.shift(word)
        self.gpio.write(self.config["oe"],0)
    def blank(self):
        self.gpio.write(self.config["oe"],1)
    def close(self):
        self.blank();self.shift(self.blank_word())

class Hardware:
    def __init__(self,config_path=None,backend_factory=GPIO):
        self.config=None;self.gpio=None;self.display=None;self.scanner=None
        self.events=queue.SimpleQueue();self.stop=threading.Event();self.threads=[]
        self.latest=None;self.latest_time=0;self.snapshot_lock=threading.Lock()
        self.error="";self.ghost=False;self.running=False;self.last_lamps={}
        if config_path is None:return
        try:
            self.config=load_config(config_path)
            if not self.config["enabled"]:return
            self.gpio=backend_factory(self.config["gpiochip"])
            if self.config["display"]["enabled"]:
                self.display=ShiftDisplay(self.gpio,self.config["display"])
            if self.config["lamps"]["enabled"]:
                for output in self.config["lamps"]["outputs"].values():
                    self.gpio.output(output["gpio"],output["active_low"])
            if self.config["keypad"]["enabled"]:
                self.scanner=MatrixScanner(self.gpio,self.config["keypad"])
            self.running=True
            if self.scanner:self.start_worker(self.keypad_loop)
            if self.display:self.start_worker(self.display_loop)
        except Exception as exc:
            self.error=str(exc);self.close()
    def start_worker(self,target):
        def worker():
            try:target()
            except Exception as exc:
                self.error=str(exc);self.stop.set();self.running=False
                if self.display:
                    try:self.display.blank()
                    except Exception:pass
        thread=threading.Thread(target=worker,daemon=True);self.threads.append(thread);thread.start()
    def keypad_loop(self):
        k=self.config["keypad"];edges=KeyEdges(k["debounce_ms"]/1000)
        blocked=False
        while not self.stop.is_set():
            raw,ghost=self.scanner.scan()
            if ghost:blocked=True
            self.ghost=blocked
            if blocked:
                edges=KeyEdges(k["debounce_ms"]/1000)
                self.events.put(([],set(),time.monotonic()))
                if not raw and not ghost:blocked=False
                self.stop.wait(k["scan_ms"]/1000);continue
            actions,held=edges.update(raw,time.monotonic())
            self.events.put((actions,held,time.monotonic()))
            self.stop.wait(k["scan_ms"]/1000)
    def display_loop(self):
        slot=self.config["display"]["slot_ms"]/1000
        while not self.stop.is_set():
            with self.snapshot_lock:
                state=self.latest;updated=self.latest_time
            if state is None or time.monotonic()-updated>.5:
                self.display.blank();self.stop.wait(.01);continue
            for word in self.display.words(state):
                if self.stop.is_set():break
                self.display.show_slot(word)
                self.stop.wait(slot)
                self.display.blank()
        self.display.blank()
    def tick(self,controller):
        if not self.running:
            if self.stop.is_set() and self.gpio:self.close()
            return
        now=time.monotonic()
        while not self.events.empty():
            actions,held,stamp=self.events.get()
            if now-stamp>.5:continue
            controller.features.buttons(held,source="hardware")
            for key in actions:controller.key(key)
    def update(self,state):
        if not self.running:return
        with self.snapshot_lock:
            self.latest=copy.deepcopy(state);self.latest_time=time.monotonic()
        if self.config["lamps"]["enabled"]:
            try:
                values={"disk":state["stage"]=="DISK" and not state["maintenance_mode"] and state["audio_mode"]=="jukebox",
                        "track":state["stage"]=="TRACK" and not state["maintenance_mode"] and state["audio_mode"]=="jukebox",
                        "reserved1":False,"reserved2":False}
                for name,output in self.config["lamps"]["outputs"].items():
                    value=bool(values[name]) ^ output["active_low"]
                    if self.last_lamps.get(name) != value:
                        self.gpio.write(output["gpio"],value);self.last_lamps[name]=value
            except Exception as exc:
                self.error=str(exc);self.close()
    def state(self):
        requested=self.config is not None and self.config["enabled"]
        unavailable=[]
        if self.display:
            unavailable=sorted(set(AUX_CELLS)-set(self.config["display"]["auxiliary_bits"]))
        return dict(hardware_enabled=bool(requested),hardware_running=self.running,
                    hardware_error=self.error,hardware_ghost=self.ghost,
                    hardware_keypad=bool(self.scanner and self.running),
                    hardware_display=bool(self.display and self.running),
                    hardware_lamps=bool(self.running and self.config and self.config["lamps"]["enabled"]),
                    hardware_unmapped_auxiliary=unavailable)
    def close(self):
        self.stop.set();self.running=False
        for thread in self.threads:
            if thread is not threading.current_thread():thread.join(timeout=2)
        if self.gpio:
            if self.display:
                try:self.display.close()
                except Exception as exc:self.error=self.error or str(exc)
            if self.config and self.config["lamps"]["enabled"]:
                for output in self.config["lamps"]["outputs"].values():
                    try:self.gpio.write(output["gpio"],output["active_low"])
                    except Exception as exc:self.error=self.error or str(exc)
            try:self.gpio.close()
            except Exception as exc:self.error=self.error or str(exc)
            self.gpio=None
