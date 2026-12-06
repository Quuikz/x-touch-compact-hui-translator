"""Behringer X-Touch Compact (Mackie Control mode) -> HUI translator for Pro Tools.

    X-Touch Compact  <--MCU-->  this script  <--HUI-->  Pro Tools ("Python HUI" ports)

Run with -v to print every translated message. hui_menubar.py runs the same
HuiServer from the macOS menu bar.
"""
import logging
import os
import sys
import threading
import time

import mido

# Force mido to use the rtmidi backend (CoreMIDI on macOS).
mido.set_backend('mido.backends.rtmidi')

# Name of the hardware device (check Audio MIDI Setup if this differs).
XTOUCH_PORT_NAME = 'X-TOUCH COMPACT'
HUI_PORT_NAME = 'Python HUI'
FADER_COUNT = 8

# --- HUI protocol -----------------------------------------------------------
# Buttons going TO Pro Tools use CC 0x0F (zone) + CC 0x2F (port).
# LEDs coming FROM Pro Tools use CC 0x0C (zone) + CC 0x2C (port).
# Port value: port number (0-7), plus 0x40 for pressed / LED on.
HUI_SWITCH_ZONE_CC = 0x0F
HUI_SWITCH_PORT_CC = 0x2F
HUI_LED_ZONE_CC = 0x0C
HUI_LED_PORT_CC = 0x2C
HUI_ON = 0x40
HUI_FADER_LSB_CC = 0x20   # Faders: CC 0x00-0x07 = MSB, CC 0x20-0x27 = LSB
HUI_VPOT_CC = 0x40        # V-Pot turns to Pro Tools: CC 0x40-0x47
HUI_VPOT_RING_CC = 0x10   # V-Pot LED rings from Pro Tools: CC 0x10-0x17

# Ports in a channel-strip zone (the zone number is the channel, 0-7).
HUI_FADER_TOUCH = 0
HUI_SELECT = 1
HUI_MUTE = 2
HUI_SOLO = 3
HUI_VSEL = 5
HUI_REC_ARM = 7

# Other HUI zones used below.
HUI_ZONE_WINDOW = 0x09      # 0 mix, 1 edit, 2 transport, 3 mem-loc, 4 status, 5 alt
HUI_ZONE_BANK = 0x0A        # 0 channel left, 1 bank left, 2 channel right, 3 bank right
HUI_ZONE_ASSIGN = 0x0B      # 0 output, 1 input, 2 pan, 3 send E ... 7 send A
HUI_ZONE_ASSIGN2 = 0x0C     # 0 assign, 1 default, 2 suspend, 3 shift, 4 (aux) mute, 5 bypass
HUI_ZONE_TRANSPORT = 0x0E   # 0 talkback, 1 rewind, 2 fast fwd, 3 stop, 4 play, 5 record
HUI_ZONE_TRANSPORT2 = 0x0F  # 0 RTZ, 1 end, 2 online, 3 loop, 4 quick punch
HUI_WINDOW_MIX = 0
HUI_WINDOW_EDIT = 1
HUI_ASSIGN_PAN = 2

# --- X-Touch Compact in MC mode (Mackie Control) -----------------------------
# The four button rows of each channel strip, by physical position.
MCU_ROW_TOP = 8           # notes 8-15  (printed SOLO)
MCU_ROW_2 = 16            # notes 16-23 (printed MUTE)
MCU_ROW_3 = 24            # notes 24-31 (printed SELECT)
MCU_ROW_BOTTOM = 0        # notes 0-7, under the faders (printed REC)
MCU_VPOT_PUSH = 32        # notes 32-39
MCU_FADER_TOUCH = 104     # notes 104-111 (112 = master fader)
MCU_VPOT_CC = 16          # CC 16-23, relative: 1-63 right, 65-127 left
MCU_VPOT_RING_CC = 48     # CC 48-55, same value layout as the HUI ring
MCU_MASTER_FADER_CHANNEL = 8
LED_ON = 127
LED_OFF = 0
PING_TIMEOUT = 3  # seconds; Pro Tools pings about once a second

# Buttons that toggle, handled in Translator rather than mapped to one HUI switch.
MCU_WINDOW_TOGGLE = 45    # encoder 14 push: Mix <-> Edit window
# Encoders 9-13 (push) -> HUI assignment port for Send A-E. Pushing the active one again -> Pan.
MCU_SEND_SELECT = {40: 7, 41: 6, 42: 5, 43: 4, 44: 3}
# Encoders 15-16 are deliberately unmapped (pushing them sends nothing; turning sends notes 46-49).

# Behringer: CC 127 on the global channel selects the mode (0 standard, 1 MC).
XTOUCH_MODE_SELECT_CC = 127
XTOUCH_MC_MODE = 1


def build_switch_map():
    """MCU note number -> (HUI zone, HUI port)."""
    switches = {}
    for ch in range(FADER_COUNT):
        switches[MCU_ROW_TOP + ch] = (ch, HUI_REC_ARM)
        switches[MCU_ROW_2 + ch] = (ch, HUI_SOLO)
        switches[MCU_ROW_3 + ch] = (ch, HUI_MUTE)
        switches[MCU_ROW_BOTTOM + ch] = (ch, HUI_SELECT)
        # V-Pot push = V-Sel: in a send assignment it toggles the send's pre/post.
        switches[MCU_VPOT_PUSH + ch] = (ch, HUI_VSEL)
        switches[MCU_FADER_TOUCH + ch] = (ch, HUI_FADER_TOUCH)

    switches.update({
        # Transport.
        91: (HUI_ZONE_TRANSPORT, 1),     # rewind
        92: (HUI_ZONE_TRANSPORT, 2),     # fast forward
        93: (HUI_ZONE_TRANSPORT, 3),     # stop
        94: (HUI_ZONE_TRANSPORT, 4),     # play
        95: (HUI_ZONE_TRANSPORT, 5),     # record
        86: (HUI_ZONE_TRANSPORT2, 3),    # CYCLE -> loop
        # Bottom-right buttons.
        84: (HUI_ZONE_BANK, 1),          # LAYER A (◄) -> bank left
        85: (HUI_ZONE_BANK, 3),          # LAYER B (►) -> bank right
        # SHIFT = Flip: the faders take over the V-Pot assignment (tested in Pro Tools).
        50: (HUI_ZONE_ASSIGN2, 3),       # button under master fader -> SHIFT / Flip
    })
    return switches


MCU_TO_HUI_SWITCH = build_switch_map()
# LED feedback: (HUI zone, port) -> MCU note. Fader touch has no LED.
HUI_LED_TO_MCU_NOTE = {
    zone_port: note for note, zone_port in MCU_TO_HUI_SWITCH.items()
    if zone_port[1] != HUI_FADER_TOUCH or zone_port[0] >= FADER_COUNT
}


def mcu_vpot_to_hui(value):
    """MCU relative value (1-63 right, 65-127 left) -> HUI delta (0x41+ right, 0x01+ left).

    The two protocols use the opposite sign bit, so flipping bit 6 converts them.
    Returns None for a zero step.
    """
    if value & 0x3F == 0:
        return None
    return value ^ 0x40


_START = time.monotonic()
logger = logging.getLogger('hui_server')


def log(text):
    logger.info(f'{time.monotonic() - _START:9.3f}  {text}')


class Translator:
    """Pure message translation; the ports are anything with a .send(msg) method."""

    def __init__(self, hui_out, xtouch_out, verbose=False):
        self.hui_out = hui_out
        self.xtouch_out = xtouch_out
        self.verbose = verbose
        self.led_zone = 0
        self.fader_msb = [0] * FADER_COUNT
        self.last_ping = None  # time.monotonic() of the last ping from Pro Tools
        # Pro Tools state for the toggle buttons, kept in sync by its LED feedback.
        self.mix_window = False
        self.assignment = HUI_ASSIGN_PAN

    def _to_daw(self, *msgs):
        for msg in msgs:
            if self.verbose:
                log(f'  -> PT  {msg}')
            self.hui_out.send(msg)

    def _to_xtouch(self, msg):
        if self.verbose:
            log(f'  -> XT  {msg}')
        self.xtouch_out.send(msg)

    def _tap(self, zone, port):
        """Press and release a HUI button."""
        self._to_daw(self._cc(HUI_SWITCH_ZONE_CC, zone), self._cc(HUI_SWITCH_PORT_CC, port | HUI_ON),
                     self._cc(HUI_SWITCH_ZONE_CC, zone), self._cc(HUI_SWITCH_PORT_CC, port))

    @staticmethod
    def _cc(control, value):
        return mido.Message('control_change', channel=0, control=control, value=value)

    # X-Touch -> Pro Tools ------------------------------------------------
    def from_xtouch(self, msg):
        if self.verbose:
            log(f'XT  {msg}')

        if msg.type == 'pitchwheel':
            # Echo locally so the motor doesn't pull the fader back when released.
            self._to_xtouch(msg)
            if msg.channel < FADER_COUNT:
                value = msg.pitch + 8192  # 0..16383
                self._to_daw(self._cc(msg.channel, value >> 7),
                             self._cc(HUI_FADER_LSB_CC + msg.channel, value & 0x7F))

        elif msg.type in ('note_on', 'note_off'):
            pressed = msg.type == 'note_on' and msg.velocity > 0
            if msg.note == MCU_WINDOW_TOGGLE:
                if pressed:
                    self.mix_window = not self.mix_window
                    self._tap(HUI_ZONE_WINDOW,
                              HUI_WINDOW_MIX if self.mix_window else HUI_WINDOW_EDIT)
                return
            if msg.note in MCU_SEND_SELECT:
                if pressed:
                    send = MCU_SEND_SELECT[msg.note]
                    self._set_assignment(HUI_ASSIGN_PAN if self.assignment == send else send)
                    self._tap(HUI_ZONE_ASSIGN, self.assignment)
                return
            zone_port = MCU_TO_HUI_SWITCH.get(msg.note)
            if zone_port is None:
                return
            zone, port = zone_port
            self._to_daw(self._cc(HUI_SWITCH_ZONE_CC, zone),
                         self._cc(HUI_SWITCH_PORT_CC, port | (HUI_ON if pressed else 0)))

        elif msg.type == 'control_change':
            if MCU_VPOT_CC <= msg.control < MCU_VPOT_CC + FADER_COUNT:
                delta = mcu_vpot_to_hui(msg.value)
                if delta is not None:
                    self._to_daw(self._cc(HUI_VPOT_CC + msg.control - MCU_VPOT_CC, delta))
            # Anything else (e.g. the expression pedal) has no HUI meaning: drop it.

    # Pro Tools -> X-Touch ------------------------------------------------
    def from_daw(self, msg):
        if msg.type == 'note_on' and msg.note == 0 and msg.velocity == 0:
            # HUI ping. Pro Tools takes the surface offline without the reply.
            self.last_ping = time.monotonic()
            self.hui_out.send(mido.Message('note_on', channel=0, note=0, velocity=0x7F))
            return

        if self.verbose:
            log(f'PT  {msg}')
        if msg.type != 'control_change':
            return

        cc, value = msg.control, msg.value
        if cc < FADER_COUNT:
            self.fader_msb[cc] = value
        elif HUI_FADER_LSB_CC <= cc < HUI_FADER_LSB_CC + FADER_COUNT:
            ch = cc - HUI_FADER_LSB_CC
            position = (self.fader_msb[ch] << 7) | value
            self._to_xtouch(mido.Message('pitchwheel', channel=ch, pitch=position - 8192))
        elif HUI_VPOT_RING_CC <= cc < HUI_VPOT_RING_CC + FADER_COUNT:
            # HUI and MCU share the ring value layout (mode bits + position + center LED).
            self._to_xtouch(self._cc(MCU_VPOT_RING_CC + cc - HUI_VPOT_RING_CC, value))
        elif cc == HUI_LED_ZONE_CC:
            self.led_zone = value
        elif cc == HUI_LED_PORT_CC:
            port, on = value & 0x0F, bool(value & HUI_ON)
            if on and self.led_zone == HUI_ZONE_WINDOW and port in (HUI_WINDOW_MIX, HUI_WINDOW_EDIT):
                self.mix_window = port == HUI_WINDOW_MIX
            elif on and self.led_zone == HUI_ZONE_ASSIGN:
                self._set_assignment(port)
            note = HUI_LED_TO_MCU_NOTE.get((self.led_zone, port))
            if note is not None:
                self._to_xtouch(mido.Message('note_on', channel=0, note=note,
                                             velocity=LED_ON if on else LED_OFF))

    def _set_assignment(self, port):
        """Remember what the V-Pots control; light the encoder (9-13) of the active send."""
        self.assignment = port
        for note, send in MCU_SEND_SELECT.items():
            self._to_xtouch(mido.Message('note_on', channel=0, note=note,
                                         velocity=LED_ON if send == port else LED_OFF))

    def clear_leds(self):
        for note in [*HUI_LED_TO_MCU_NOTE.values(), *MCU_SEND_SELECT]:
            self.xtouch_out.send(mido.Message('note_on', channel=0, note=note, velocity=LED_OFF))


# HuiServer states.
STOPPED = 'stopped'
WAITING = 'waiting'      # running, Pro Tools not talking to it (yet)
CONNECTED = 'connected'  # running, Pro Tools pings it
ERROR = 'error'          # the last start failed; message says why


class HuiServer:
    """Opens the MIDI ports, runs a Translator and tracks whether Pro Tools is online.

    Ports stay open until the process ends: stop() only pauses the translation, and
    Pro Tools then sees the surface go offline. python-rtmidi can deadlock or crash when
    an input is closed or its callback changed while MIDI arrives, so each input gets
    one callback when it opens and is never closed; end the process with exit().
    Keeping the virtual ports also means Pro Tools needs no restart after stop/start.

    start() and stop() are called from one thread; state and message can be read from any.
    """
    POLL_INTERVAL = 1  # seconds between Pro Tools online checks

    def __init__(self, verbose=False):
        self.verbose = verbose
        self.state = STOPPED
        self.message = 'Stopped.'
        self._hui_in = self._hui_out = self._xtouch_in = self._xtouch_out = None
        self._translator = None
        self._lock = threading.Lock()  # translation vs. start/stop
        self._stop = threading.Event()
        self._thread = None

    @property
    def running(self):
        return self.state in (WAITING, CONNECTED)

    def _set(self, state, message):
        self.state, self.message = state, message
        (logger.error if state == ERROR else logger.info)(message)

    def start(self):
        """Start translating. Returns False (state ERROR, message says why) on failure."""
        if self.running:
            return True
        error = self._open_ports()
        if error:
            self._set(ERROR, error)
            return False

        # Put the unit into MC mode (it ignores this if it is already there).
        self._xtouch_out.send(mido.Message('control_change', channel=0,
                                           control=XTOUCH_MODE_SELECT_CC, value=XTOUCH_MC_MODE))
        translator = Translator(self._hui_out, self._xtouch_out, verbose=self.verbose)
        translator.clear_leds()
        with self._lock:
            self._translator = translator
            self._set(WAITING, 'Waiting for Pro Tools (Setup > Peripherals > MIDI Controllers, type HUI).')
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, name='hui-watch', daemon=True)
        self._thread.start()
        return True

    def stop(self):
        """Pause translating and turn the X-Touch LEDs off."""
        if not self.running:
            return
        self._stop.set()
        self._thread.join()
        with self._lock:
            self._set(STOPPED, 'Stopped.')
            self._translator.clear_leds()

    @staticmethod
    def exit(code=0):
        """End the process without closing the ports (see the class docstring)."""
        logging.shutdown()
        sys.stdout.flush()
        os._exit(code)

    def _open_ports(self):
        """Open the ports that are not open yet. Returns an error message, or None."""
        try:
            if self._hui_in is None:
                self._hui_in = mido.open_input(HUI_PORT_NAME, virtual=True, callback=self._from_daw)
            if self._hui_out is None:
                self._hui_out = mido.open_output(HUI_PORT_NAME, virtual=True)
                logger.info(f"Virtual HUI ports '{HUI_PORT_NAME}' created for Pro Tools.")
        except Exception as e:
            return f'Could not create the virtual HUI ports: {e}'

        if self._xtouch_in is None or self._xtouch_out is None:
            xt_in_name = next((n for n in mido.get_input_names() if XTOUCH_PORT_NAME in n), None)
            xt_out_name = next((n for n in mido.get_output_names() if XTOUCH_PORT_NAME in n), None)
            if not xt_in_name or not xt_out_name:
                return 'X-Touch Compact not found. Check the USB cable and power.'
            try:
                if self._xtouch_in is None:
                    self._xtouch_in = mido.open_input(xt_in_name, callback=self._from_xtouch)
                if self._xtouch_out is None:
                    self._xtouch_out = mido.open_output(xt_out_name)
            except Exception as e:
                return f'Could not open the X-Touch Compact: {e}'
            logger.info(f'Connected to hardware: {xt_in_name}')
        return None

    # MIDI callbacks, on CoreMIDI's thread. While stopped, input (Pro Tools pings too) is ignored.
    def _from_daw(self, msg):
        with self._lock:
            if self.running:
                self._translator.from_daw(msg)

    def _from_xtouch(self, msg):
        with self._lock:
            if self.running:
                self._translator.from_xtouch(msg)

    def _watch(self):
        while not self._stop.wait(self.POLL_INTERVAL):
            last = self._translator.last_ping
            online = last is not None and time.monotonic() - last < PING_TIMEOUT
            if online and self.state == WAITING:
                self._set(CONNECTED, 'Pro Tools connected (HUI ping received).')
            elif not online and self.state == CONNECTED:
                self._set(WAITING, "Lost Pro Tools: no HUI ping. If Pro Tools was started before "
                                   "this server, restart Pro Tools or reselect 'Python HUI' in Send To.")


def main():
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stdout)
    print("--- Behringer X-Touch Compact HUI Server ---")
    server = HuiServer(verbose='-v' in sys.argv[1:])
    if not server.start():
        server.exit(1)
    print("Server active. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping HUI server...")
    server.stop()
    server.exit()


if __name__ == '__main__':
    main()
