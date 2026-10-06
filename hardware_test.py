#!/usr/bin/env python3
"""Standalone, explicit GPIO tests. Stop the controller before running."""
import argparse
import copy
import json
import time
from pathlib import Path
from hardware import GPIO, MatrixScanner, KeyEdges, ShiftDisplay, load_config

parser=argparse.ArgumentParser()
parser.add_argument("function",choices=["config","keypad","lamps","display"])
parser.add_argument("--config",type=Path,default=Path(__file__).resolve().parent/"hardware.json")
parser.add_argument("--seconds",type=float,default=30)
parser.add_argument("--text",default="123456")
options=parser.parse_args()
config=load_config(options.config)
if options.function=="config":
    print(json.dumps(config,indent=2));raise SystemExit(0)
if not config["enabled"]:
    raise SystemExit("Hardware is disabled in the config. Set enabled=true after wiring.")
if not .1<=options.seconds<=300:
    raise SystemExit("Test duration must be 0.1–300 seconds")
section={"keypad":"keypad","lamps":"lamps","display":"display"}[options.function]
if not config[section]["enabled"]:
    raise SystemExit(section+" is disabled in the config")
gpio=GPIO(config["gpiochip"]);display=None
try:
    deadline=time.monotonic()+options.seconds
    if options.function=="keypad":
        scanner=MatrixScanner(gpio,config["keypad"])
        edges=KeyEdges(config["keypad"]["debounce_ms"]/1000);last=None
        print("Press keys. ENTER/RESET actions appear on release. Ctrl+C stops.")
        while time.monotonic()<deadline:
            raw,ghost=scanner.scan();actions,held=edges.update(raw,time.monotonic())
            if (raw,ghost)!=last:
                print("Pressed:",",".join(sorted(raw)) or "--","AMBIGUOUS" if ghost else "",flush=True)
                last=(raw,ghost)
            for action in actions:print("Key:",action,flush=True)
            time.sleep(config["keypad"]["scan_ms"]/1000)
    elif options.function=="lamps":
        outputs=config["lamps"]["outputs"]
        for output in outputs.values():gpio.output(output["gpio"],output["active_low"])
        print("Cycling each configured lamp for 1 second; reserved lamps tested too.")
        while time.monotonic()<deadline:
            for name,output in outputs.items():
                if time.monotonic()>=deadline:break
                print(name,flush=True);gpio.write(output["gpio"],not output["active_low"])
                try:time.sleep(min(1,max(0,deadline-time.monotonic())))
                finally:gpio.write(output["gpio"],output["active_low"])
    else:
        display=ShiftDisplay(gpio,config["display"])
        state={"display":options.text.upper().ljust(6)[:6],"display_auxiliary":{}}
        print("Multiplexing",state["display"],"; Ctrl+C stops.")
        while time.monotonic()<deadline:
            for word in display.words(state):
                if time.monotonic()>=deadline:break
                display.show_slot(word);time.sleep(config["display"]["slot_ms"]/1000);display.blank()
except KeyboardInterrupt:
    print("\nStopped.")
finally:
    if display:display.close()
    if options.function=="lamps":
        for output in config["lamps"]["outputs"].values():
            gpio.write(output["gpio"],output["active_low"])
    gpio.close()
