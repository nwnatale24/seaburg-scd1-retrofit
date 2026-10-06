# Seeburg hardware interface — first wiring and tests

The current controller now accepts local GPIO keypad events and drives a
configured top display and lamp outputs. GPIO is optional and disabled by
default. Workers scan/refresh locally; neither GPIO threads nor the browser
own the song queue. They use the same Controller.key and maintenance state.

Start with the keypad. Configure lamps and display only after checking the
electrical interfaces. This is software-tested; physical timing, polarities
and voltages must be verified on the bench.

## 1. Install GPIO support

Stop the controller before wiring or running standalone tests:

    sudo systemctl stop seeburg-controller
    cd ~/seeburg-controller
    sudo bash setup_hardware.sh admin

Use your normal Pi account name if it is not admin. Log out and back in after
setup for the gpio group to apply to standalone tests.

setup_hardware.sh installs python3-lgpio from the configured OS repositories,
sets gpiochip permissions, makes OS packages visible to the virtual
environment, and creates hardware.json only if it is absent. Existing settings
are preserved. If python3-lgpio is unavailable, it stops with an explanation
rather than installing an unverified replacement.

The full installer also accepts --hardware to run this setup.
The controller automatically loads hardware.json beside seeburg_web.py when it
exists, or accepts --hardware-config /absolute/path/to/config.json.

## 2. Keypad wiring — use this assignment

GPIO numbers below are BCM numbers. Physical pin numbers are the positions
on the Pi's 40-pin header. Your keypad's recorded contact pairs determine this
map; keypad pin 3 was unused in that map.

| Keypad pin | Matrix function | Pi BCM GPIO | Pi physical pin |
|---|---|---:|---:|
| 1 | Row: 1, 2, 3 | 5 | 29 |
| 2 | Row: 4, 5, 6 | 6 | 31 |
| 4 | Row: 7, 8, 9 | 13 | 33 |
| 5 | Row: ENTER, 0, RESET | 19 | 35 |
| 6 | Column: 1, 4, 7, ENTER | 16 | 36 |
| 7 | Column: 2, 5, 8, 0 | 20 | 38 |
| 8 | Column: 3, 6, 9, RESET | 21 | 40 |
| 3 | Unused/unidentified | — | Leave disconnected |

Connect only the isolated switch matrix. Disconnect it from the original
controller circuitry first. No VCC or GND connection is required by the matrix.
Column pull-ups use the Pi's 3.3 V GPIO supply internally. Confirm your connector
pin numbering/orientation with continuity testing before powering the Pi.

The scanner selects one row LOW at a time and leaves the others as inputs.
It does not drive competing HIGH/LOW row outputs. Ambiguous multi-key
rectangles are suppressed until release. ENTER and RESET share a row and can
be detected simultaneously without such a rectangle.
Defaults: 10 ms scan interval, 30 ms debounce. Digits trigger on press; ENTER
and RESET trigger on release. A chord consumes both release actions so the
ten-second hold cannot accidentally submit or reset a selection.

Edit hardware.json:

    nano hardware.json

Set its top-level "enabled" to true. Leave keypad.enabled true and
lamps.enabled and display.enabled false for the first test.

    .venv/bin/python hardware_test.py keypad --seconds 60

Press all 12 keys and hold ENTER+RESET. This standalone tester only prints
keys; it does not queue music or enter the controller's maintenance menu.

Then start the controller:

    sudo systemctl start seeburg-controller

The physical keys should select tracks through the existing logic. Hold
ENTER+RESET for ten seconds to open maintenance. Browser heartbeats cannot
cancel a physical hold. Keys from separate sources cannot be combined into a
fake two-key chord. Diagnostics displays hardware status and failures.

## 3. Lamps — reserved GPIO assignment

These are logic outputs to relay/transistor driver inputs, never directly to
bulbs or relay coils. Driver input voltage/current compatibility must be
verified. Common ground is required for a nonisolated driver. Flyback
protection is required for inductive coils.

| Function | BCM GPIO | Pi physical pin |
|---|---:|---:|
| DISK lamp | 17 | 11 |
| TRACK lamp | 27 | 13 |
| Reserved lamp 1 | 22 | 15 |
| Reserved lamp 2 | 23 | 16 |

Set lamps.enabled true after wiring the driver inputs. Set active_low true
for a compatible low-trigger driver, false for a high-trigger driver.
DISK/TRACK follow the selection stage, and turn off in maintenance/Bluetooth.
The other two outputs remain off until their functions are defined.
Provide hardware bias resistors to keep driver inputs OFF during boot and
GPIO release; software output initialization cannot control boot-time pins.

Standalone test (cycles all four configured outputs):

    sudo systemctl stop seeburg-controller
    .venv/bin/python hardware_test.py lamps --seconds 8
    sudo systemctl start seeburg-controller

## 4. Top DM1000 via two chained 74HC595 registers

This driver assumes the header pin map you traced:
1 GND, 2 +30 V supply, 3/4 filament supply, 5–10 grids 1–6,
11 G, 12 F, 13 unused, 14 E, 15 D, 16 C, 17 B, 18 A.

Only pins 5–12 and 14–18 are logic-control candidates.
Power and filament pins use their separate, correctly designed supplies.
Do not connect +30 V or the filament supply to GPIO/shift-register logic.
Your filament table is a traced mapping, not a newly verified voltage rating.

**Before connecting outputs:** verify that these header control pins are
driver inputs, their accepted HIGH/LOW voltage, and whether HIGH or LOW turns
each grid/segment on. The scripts do not establish those electrical facts.

Pi GPIO is 3.3 V. A 74HC595 powered at 5 V cannot be assumed to accept 3.3 V
control signals reliably. Use the appropriate level translation on ALL
SER/CLK/LATCH/OE signals if required, or a separately verified compatible
logic arrangement. A 3.3 V-powered HC595 also requires verification that its
output HIGH meets the DM1000 input threshold. Do not guess the arrangement.
No shift-register output drives a bare VFD electrode; it controls existing
compatible driver inputs.

Proposed Pi control wiring:

| Signal | BCM GPIO | Pi physical pin | 595 pin |
|---|---:|---:|---:|
| SER/data | 10 | 19 | First chip 14 |
| SHCP/clock | 11 | 23 | Both chips 11 |
| STCP/latch | 8 | 24 | Both chips 12 |
| /OE blanking | 25 | 22 | Both chips 13 |

These are bit-banged GPIO signals; no SPI enable is needed.
First chip pin 9 (Q7') connects to second chip pin 14 (SER).
Both chips: pin 8 GND; pin 16 verified logic VCC; pin 10 /SRCLR HIGH.
Use local 100 nF decoupling per chip.
Provide a pull-up on /OE at its own logic voltage, through the correct
interface, so both chips stay disabled during boot.
Disabled 595 outputs are HIGH IMPEDANCE. Each downstream driver input must
therefore have a suitable external bias to its inactive level. Otherwise
/OE blanking is not guaranteed to blank the VFD. Confirm this before enabling.

Default output assignment (bit 0 means nearest chip Q0):

| Chip | Output | 595 pin | DM1000 header |
|---|---|---:|---:|
| First | Q0 / grid 1 | 15 | 5 |
| First | Q1 / grid 2 | 1 | 6 |
| First | Q2 / grid 3 | 2 | 7 |
| First | Q3 / grid 4 | 3 | 8 |
| First | Q4 / grid 5 | 4 | 9 |
| First | Q5 / grid 6 | 5 | 10 |
| First | Q6, Q7 | 6, 7 | Leave disconnected |
| Second | Q0 / A | 15 | 18 |
| Second | Q1 / B | 1 | 17 |
| Second | Q2 / C | 2 | 16 |
| Second | Q3 / D | 3 | 15 |
| Second | Q4 / E | 4 | 14 |
| Second | Q5 / F | 5 | 12 |
| Second | Q6 / G | 6 | 11 |
| Second | Q7 | 7 | Leave disconnected |

After electrical checks, set display.enabled true,
electrical_interface_confirmed true, and the verified grids_active_low and
segments_active_low flags. grid_bits can be reordered if the digit order is
reversed. Defaults use a 2 ms slot (nominal 83 full frames/s before GPIO and
scheduler overhead). /OE blanks around every shift/latch; only one grid is
selected per slot, including all-segments tests. A dedicated worker refreshes
the display, and blanks it if controller snapshots stop for more than 0.5 s.
Shutdown blanks outputs. A software watchdog cannot protect against every
process/OS crash; hardware bias and power design remain necessary.

    sudo systemctl stop seeburg-controller
    .venv/bin/python hardware_test.py display --text 123456 --seconds 10
    sudo systemctl start seeburg-controller

Check digit order, segment pattern, flicker and ghosting. Linux/Python is not
a real-time display controller; excessive jitter may require moving refresh
to an MCU later. Do not assume acceptable timing until tested on your Pi.

## Extra segments and bottom meter

The saved DM1000 header map does not expose dots, commas, the small numerals
or the plus inputs. The saved bare-glass map marked several of these unused
or unidentified. They cannot be enabled through the current 13 logic lines.
They remain independently available in shared state and the browser.

auxiliary_bits supports explicitly mapped independent register outputs for
those segments, but the circuit and grid-sharing relationships need further
tracing first. A shared physical line cannot be assigned separate bits for
multiple labels. No unverified auxiliary connections are supplied in the
default config. Additional outputs may require a longer register chain;
register_count supports up to four.

The original physical audio meter remains independent and always follows its
audio circuitry. This package does not synthesize or disable its readings.
The two HA12019 meter circuits and their audio connection are separate from
the top-display GPIO driver. The web-meter toggle still affects web analysis
only.

## Configuration and recovery

hardware.example.json is the proposed plan. hardware.json is your working
configuration and is preserved by installer upgrades. Configuration rejects
duplicate GPIOs, overlapping register bits, and an enabled display without
electrical confirmation.

    .venv/bin/python hardware_test.py config

Hardware initialization/worker errors appear in browser Diagnostics. The
browser controller stays available if GPIO setup fails. Fix the wiring or
configuration and restart the service. Do not run hardware_test.py while the
service owns GPIOs. Software self-tests use fake pins and do not operate GPIO.

## Driver references
- Raspberry Pi GPIO electrical documentation:
  https://www.raspberrypi.com/documentation/computers/raspberry-pi.html
- lgpio API:
  https://abyz.me.uk/lg/py_lgpio.html
- GPIO Zero's lgpio backend, which documents kernel GPIO access and line
  reclaims when changing direction:
  https://gpiozero.readthedocs.io/en/stable/_modules/gpiozero/pins/lgpio.html
