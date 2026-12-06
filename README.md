# x-touch-compact-hui-translator

Python MIDI translator for using a Behringer X-Touch Compact as a basic HUI
surface in Pro Tools.

## Requirements

- macOS with the X-Touch Compact connected by USB
- X-Touch Compact set to MC (Mackie Control) mode
- Python 3
- `mido` and `python-rtmidi`

Install the Python dependencies with:

```bash
python3 -m pip install -r requirements.txt
```

## Setup

1. **Put the X-Touch Compact in MC mode.** Hold the MC button (bottom-left,
   under fader 1) while switching the power on, until the MODE MC LED stays
   lit. The unit remembers the mode. In standard mode it sends different
   messages and the translator does nothing. The translator also sends the
   MC-mode command (CC 127 = 1) at startup.
2. **Start the translator before Pro Tools**, so Pro Tools finds its ports:

   ```bash
   python3 hui_server.py        # add -v to print every translated message
   ```

3. **In Pro Tools**, open *Setup > MIDI > MIDI Input Devices* and tick
   `Python HUI`. Otherwise it appears under Send To but not under Receive From.
   Then open *Setup > Peripherals > MIDI Controllers* and add a
   controller of type `HUI`. Set both Receive From and Send To to
   `Python HUI`, and the channel count to 8.

## Mapping

| X-Touch Compact (MC mode)        | Pro Tools (HUI)                          |
|----------------------------------|------------------------------------------|
| Faders 1-8, fader touch          | Channel faders and touch (motor feedback)|
| Master fader                     | Not used (HUI has no master fader)       |
| V-Pots 1-8: turn / push          | Channel V-Pots / V-Sel (LED ring feedback)|
| Solo, Mute, Select, Rec rows     | Channel Solo, Mute, Select, Rec (LEDs)   |
| Encoders 9-14 push (Track, Send, Pan, Plug-in, EQ, Instr) | Input, Send A, Pan, Insert/Param, Send B, Output |
| Encoder 15 / 16 turn             | Bank left/right / Channel left/right     |
| Rewind, Fast Fwd, Stop, Play, Record | Transport (LEDs)                     |
| Cycle                            | Loop                                     |
| Button under master fader, Layer A, Layer B | Mix window, Memory Locations window, Edit window |

The mapping is in `build_switch_map()` in `hui_server.py`.

## Tests

The translation is covered by unit tests that need no hardware:

```bash
python3 -m unittest -v
```

## Use of AI
This project uses AI to generate code and documentation.
The author have checked and refined the generated code by himself.  
