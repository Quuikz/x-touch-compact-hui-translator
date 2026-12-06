# x-touch-compact-hui-translator

Python MIDI translator for using a Behringer X-Touch Compact as a basic HUI
surface in Pro Tools.

## Requirements

- macOS with the X-Touch Compact connected by USB
- X-Touch Compact set to MC (Mackie Control) mode
- Python 3
- `mido` and `python-rtmidi` (and `rumps` for the menu bar app)

Install the Python dependencies in a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Then run the translator with `.venv/bin/python` instead of `python3`.

Use the python.org or Homebrew Python, not Anaconda: the menu bar app's
`rumps` needs `pyobjc`, which fails to load in Anaconda with
`Symbol not found: _ffi_find_closure_for_code_np`. If `python3` is Anaconda's
(the prompt shows `(base)`), create the environment with
`/opt/homebrew/bin/python3 -m venv .venv`, or run `conda deactivate` first.

## Setup

1. **Put the X-Touch Compact in MC mode.** Hold the MC button (bottom-left,
   under fader 1) while switching the power on, until the MODE MC LED stays
   lit. The unit remembers the mode. In standard mode it sends different
   messages and the translator does nothing. The translator also sends the
   MC-mode command (CC 127 = 1) at startup.
2. **Start the translator before Pro Tools**, so Pro Tools finds its ports.
   Either run the menu bar app:

   ```bash
   .venv/bin/python hui_menubar.py
   ```

   or the same translator in a terminal:

   ```bash
   .venv/bin/python hui_server.py   # add -v to print every translated message
   ```

   Each launch creates new ports, so if you quit and relaunch the translator,
   restart Pro Tools too. Otherwise Pro Tools keeps sending to the old port and
   the faders and LEDs stop following it. Stop and Start in the menu bar app
   keep the ports, so they need no Pro Tools restart.

3. **In Pro Tools**, open *Setup > MIDI > MIDI Input Devices* and tick
   `Python HUI`. Otherwise it appears under Send To but not under Receive From.
   Then open *Setup > Peripherals > MIDI Controllers* and add a
   controller of type `HUI`. Set both Receive From and Send To to
   `Python HUI`, and the channel count to 8.

## Menu bar app

`hui_menubar.py` starts the translator as soon as it opens and shows its state
in the menu bar:

| Menu bar | Meaning |
| -------- | ------- |
| HUI ●    | Running, Pro Tools connected |
| HUI ◐    | Running, waiting for Pro Tools |
| HUI ○    | Stopped |
| HUI ⚠    | Could not start; the menu says why (usually the X-Touch is not connected) |

The menu has Start/Stop, Open Log and Quit. Stop turns the X-Touch LEDs off
and Pro Tools shows the surface as offline until you press Start. If the
X-Touch was not connected at launch, plug it in and press Start. Open Log opens
`~/Library/Logs/X-Touch HUI/hui_server.log` in Console.

### Building the app

To get a double-clickable `X-Touch HUI.app` that needs no Python installed:

```bash
.venv/bin/python -m pip install py2app
.venv/bin/python setup.py py2app
```

The app is written to `dist/X-Touch HUI.app`; drag it to Applications. To
start it automatically, add it in *System Settings > General > Login Items*.
The app runs on the same kind of Mac as the Python that built it (Homebrew's
Python on Apple Silicon: Apple Silicon only).

The app is not notarized by Apple. Someone who downloads it gets a warning the
first time; they open it with right-click (Control-click) > *Open*, or in
*System Settings > Privacy & Security > Open Anyway*.

## Mapping

| X-Touch Compact (MC mode)        | Pro Tools (HUI)                              |
|----------------------------------|----------------------------------------------|
| Faders 1-8, fader touch          | Channel faders and touch (motor feedback)    |
| Master fader                     | Not used (HUI has no master fader)           |
| V-Pots 1-8: turn                 | Pan, or the chosen send level (LED rings)    |
| V-Pots 1-8: push                 | V-Sel (in a send: pre/post)                  |
| Button rows, top to bottom       | Rec, Solo, Mute, Select (LEDs)               |
| Encoders 9-13 push               | V-Pots control Send A-E (encoder lit); push again for Pan (all dark) |
| Encoder 14 push                  | Toggle Mix / Edit window                     |
| Encoders 15-16                   | Nothing                                      |
| Button under master fader        | Flip: faders control the V-Pot assignment (e.g. send levels) |
| Layer A (◄) / Layer B (►)        | Bank left/right (8 tracks)                   |
| Rewind, Fast Fwd, Stop, Play, Record | Transport (LEDs)                         |
| Cycle                            | Loop                                         |

Pro Tools' HUI mode has no per-send knobs and reaches only sends A-E, so
encoders 9-13 select what the V-Pots control rather than setting levels.

The mapping is in `build_switch_map()` in `hui_server.py`; the toggles are
`MCU_WINDOW_TOGGLE` and `MCU_SEND_SELECT`. In MC mode, turning encoders 9-14
and pushing encoders 15-16 send nothing.

## Available HUI commands

Every HUI button is a *zone* and a *port*; this is the full list Pro Tools
understands (from the reverse-engineered HUI protocol). Any X-Touch button
can be mapped to any of these as `note: (zone, port)` in `build_switch_map()`.

| Zone | Section | Ports 0-7 |
| ---- | ------- | --------- |
| 0x00-0x07 | Channel strip 1-8 | fader touch, select, mute, solo, auto, V-Sel, insert, rec/ready |
| 0x08 | Keyboard modifiers | ctrl, shift/add, edit mode, undo, alt/fine, option/all, edit tool, save |
| 0x09 | Window | mix, edit, transport, mem-loc, status, alt |
| 0x0A | Channel selection | channel left, bank left, channel right, bank right |
| 0x0B | Assignment 1 | output, input, pan, send E, send D, send C, send B, send A |
| 0x0C | Assignment 2 | assign, default, suspend, shift, (aux) mute, bypass, rec/ready all |
| 0x0D | Cursor | down, left, mode, right, up, scrub, shuttle |
| 0x0E | Transport | talkback, rewind, fast fwd, stop, play, record |
| 0x0F | Transport 2 | RTZ, end, online, loop, quick punch |
| 0x10 | Punch | audition, pre, in, out, post |
| 0x11 | Monitor input | input 3, input 2, input 1, mute, discrete |
| 0x12 | Monitor output | output 3, output 2, output 1, dim, mono |
| 0x13-0x15 | Numeric keypad | 0-9, ., enter, +, -, clr, =, /, * |
| 0x17 | Automation enable | plug-in, pan, fader, send mute, send, mute |
| 0x18 | Automation mode | trim, latch, read, off, write, touch |
| 0x19 | Status/group | phase, monitor, auto, suspend, create group, group |
| 0x1A | Edit | paste, cut, capture, delete, copy, separate |
| 0x1B | Function keys | F1-F7, F8/Esc |
| 0x1C | Plug-in edit | insert/param, assign, select 1-4, bypass, compare |

HUI also has a jog wheel (CC 0x0D) and four plug-in parameter V-Pots
(CC 0x48-0x4B), which a turning encoder could drive. There is no Back and
Play command.

## Tests

The translation is covered by unit tests that need no hardware:

```bash
.venv/bin/python -m unittest -v
```

## Use of AI
This project uses AI to generate code and documentation.
The author have checked and refined the generated code by himself.  
