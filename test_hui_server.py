"""Tests for the MCU <-> HUI translation. Run with: python3 -m unittest -v"""
import time
import unittest
from unittest import mock

import mido

import hui_server
from hui_server import HuiServer, Translator


class FakePort:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)

    def bytes(self):
        return [msg.bytes() for msg in self.sent]


def note(n, velocity=127):
    return mido.Message('note_on', channel=0, note=n, velocity=velocity)


def cc(control, value):
    return mido.Message('control_change', channel=0, control=control, value=value)


class TranslatorTest(unittest.TestCase):
    def setUp(self):
        self.pt = FakePort()
        self.xt = FakePort()
        self.t = Translator(self.pt, self.xt)

    # X-Touch -> Pro Tools
    def assert_switch(self, mcu_note, zone, port):
        self.t.from_xtouch(note(mcu_note, 127))
        self.t.from_xtouch(note(mcu_note, 0))  # X-Touch releases with velocity 0
        self.assertEqual(self.pt.bytes(), [
            [0xB0, 0x0F, zone], [0xB0, 0x2F, 0x40 | port],
            [0xB0, 0x0F, zone], [0xB0, 0x2F, port],
        ])
        self.pt.sent.clear()

    def test_channel_strip_buttons(self):
        # Rows top to bottom: rec, solo, mute, select.
        self.assert_switch(8, 0, 7)       # top row ch1 -> rec arm
        self.assert_switch(16 + 4, 4, 3)  # row 2 ch5 -> solo (example from the HUI spec)
        self.assert_switch(24 + 7, 7, 2)  # row 3 ch8 -> mute
        self.assert_switch(0, 0, 1)       # bottom row ch1 -> select
        self.assert_switch(32 + 2, 2, 5)  # v-pot push ch3 -> v-sel

    def test_fader_touch(self):
        self.assert_switch(104, 0, 0)
        self.assert_switch(111, 7, 0)

    def test_note_off_also_releases(self):
        self.t.from_xtouch(mido.Message('note_off', channel=0, note=8))
        self.assertEqual(self.pt.bytes(), [[0xB0, 0x0F, 0], [0xB0, 0x2F, 0x07]])  # rec off

    def test_transport(self):
        for mcu, port in [(91, 1), (92, 2), (93, 3), (94, 4), (95, 5)]:
            self.assert_switch(mcu, 0x0E, port)
        self.assert_switch(86, 0x0F, 3)  # cycle -> loop

    def test_bank_and_channel(self):
        self.assert_switch(84, 0x0A, 1)  # layer A -> bank left
        self.assert_switch(85, 0x0A, 3)  # layer B -> bank right

    def tap(self, mcu_note):
        """Press and release an X-Touch button; return the HUI (zone, port) it tapped."""
        self.pt.sent.clear()
        self.t.from_xtouch(note(mcu_note, 127))
        self.t.from_xtouch(note(mcu_note, 0))
        b = self.pt.bytes()
        self.assertEqual(len(b), 4)
        self.assertEqual(b[1][2] & 0x40, 0x40)  # pressed, then released
        self.assertEqual(b[3][2] & 0x40, 0)
        return b[0][2], b[1][2] & 0x0F

    def test_send_select_toggles_back_to_pan(self):
        for mcu, port in [(40, 7), (41, 6), (42, 5), (43, 4), (44, 3)]:
            self.assertEqual(self.tap(mcu), (0x0B, port))  # encoders 9-13 -> Send A-E
        self.assertEqual(self.tap(44), (0x0B, 2))          # Send E again -> Pan
        self.assertEqual(self.tap(40), (0x0B, 7))          # Send A

    def lit_encoders(self):
        """Encoder 9-13 LED state from the last LED message sent for each."""
        state = {}
        for b in self.xt.bytes():
            if b[0] == 0x90 and 40 <= b[1] <= 44:
                state[b[1]] = b[2] == 127
        return sorted(n for n, on in state.items() if on)

    def test_active_send_encoder_is_lit(self):
        self.tap(40)
        self.assertEqual(self.lit_encoders(), [40])  # Send A
        self.tap(42)
        self.assertEqual(self.lit_encoders(), [42])  # Send C, A goes dark
        self.tap(42)
        self.assertEqual(self.lit_encoders(), [])    # back to Pan: all dark
        self.t.from_daw(cc(0x0C, 0x0B))
        self.t.from_daw(cc(0x2C, 0x46))              # Pro Tools: Send B active
        self.assertEqual(self.lit_encoders(), [41])

    def test_send_select_follows_pro_tools(self):
        self.t.from_daw(cc(0x0C, 0x0B))
        self.t.from_daw(cc(0x2C, 0x46))                    # Pro Tools: Send B active
        self.assertEqual(self.tap(41), (0x0B, 2))          # so pushing Send B -> Pan

    def test_window_toggle(self):
        self.assertEqual(self.tap(45), (0x09, 0))  # encoder 14 push: Mix
        self.assertEqual(self.tap(45), (0x09, 1))  # Edit
        self.t.from_daw(cc(0x0C, 0x09))
        self.t.from_daw(cc(0x2C, 0x40))            # Pro Tools: Mix window shown
        self.assertEqual(self.tap(45), (0x09, 1))  # so next press -> Edit

    def test_master_button_is_shift_flip(self):
        self.assert_switch(50, 0x0C, 3)

    def test_encoders_15_16_do_nothing(self):
        for n in (46, 47, 48, 49):
            self.t.from_xtouch(note(n, 127))
            self.t.from_xtouch(note(n, 0))
        self.assertEqual(self.pt.sent, [])

    def test_bank_led_goes_to_layer_buttons(self):
        self.t.from_daw(cc(0x0C, 0x0A))
        self.t.from_daw(cc(0x2C, 0x43))
        self.assertEqual(self.xt.bytes(), [[0x90, 85, 127]])

    def test_unmapped_note_is_dropped(self):
        self.t.from_xtouch(note(112))  # master fader touch: no HUI equivalent
        self.assertEqual(self.pt.sent, [])

    def test_fader_move(self):
        self.t.from_xtouch(mido.Message('pitchwheel', channel=2, pitch=8191))
        self.assertEqual(self.pt.bytes(), [[0xB0, 0x02, 0x7F], [0xB0, 0x22, 0x7F]])
        self.t.from_xtouch(mido.Message('pitchwheel', channel=0, pitch=-8192))
        self.assertEqual(self.pt.bytes()[2:], [[0xB0, 0x00, 0], [0xB0, 0x20, 0]])
        # Echoed back so the motor holds the new position.
        self.assertEqual(len(self.xt.sent), 2)

    def test_master_fader_only_echoed(self):
        self.t.from_xtouch(mido.Message('pitchwheel', channel=8, pitch=0))
        self.assertEqual(self.pt.sent, [])
        self.assertEqual(len(self.xt.sent), 1)

    def test_vpot_direction(self):
        self.t.from_xtouch(cc(16, 1))    # MCU: one step right
        self.t.from_xtouch(cc(23, 3))    # three steps right
        self.t.from_xtouch(cc(16, 65))   # MCU: one step left
        self.t.from_xtouch(cc(17, 66))   # two steps left
        self.assertEqual(self.pt.bytes(), [
            [0xB0, 0x40, 0x41], [0xB0, 0x47, 0x43],
            [0xB0, 0x40, 0x01], [0xB0, 0x41, 0x02],
        ])

    def test_other_cc_dropped(self):
        self.t.from_xtouch(cc(46, 0))  # expression pedal, sent by the unit at startup
        self.assertEqual(self.pt.sent, [])

    # Pro Tools -> X-Touch
    def test_ping_reply(self):
        self.t.from_daw(note(0, 0))
        self.assertEqual(self.pt.bytes(), [[0x90, 0x00, 0x7F]])
        self.assertEqual(self.xt.sent, [])
        self.assertIsNotNone(self.t.last_ping)

    def test_fader_motor(self):
        self.t.from_daw(cc(0x03, 0x40))
        self.assertEqual(self.xt.sent, [])  # waits for the LSB
        self.t.from_daw(cc(0x23, 0x00))
        self.assertEqual(self.xt.sent, [mido.Message('pitchwheel', channel=3, pitch=0)])

    def test_leds(self):
        for zone, port, mcu in [(0, 3, 16), (5, 2, 29), (7, 1, 7), (2, 7, 10),
                                (0x0E, 4, 94), (0x0E, 5, 95), (0x0F, 3, 86),
                                (0x0A, 1, 84), (0x0C, 3, 50)]:
            self.xt.sent.clear()
            self.t.from_daw(cc(0x0C, zone))
            self.t.from_daw(cc(0x2C, 0x40 | port))
            self.t.from_daw(cc(0x2C, port))
            self.assertEqual(self.xt.bytes(), [[0x90, mcu, 127], [0x90, mcu, 0]],
                             f'zone {zone:#x} port {port}')

    def test_led_running_status_in_one_zone(self):
        self.t.from_daw(cc(0x0C, 1))
        self.t.from_daw(cc(0x2C, 0x41))  # select ch2
        self.t.from_daw(cc(0x2C, 0x42))  # mute ch2
        self.assertEqual(self.xt.bytes(), [[0x90, 1, 127], [0x90, 25, 127]])

    def test_unknown_led_ignored(self):
        self.t.from_daw(cc(0x0C, 0x16))  # timecode LEDs: nothing on the X-Touch
        self.t.from_daw(cc(0x2C, 0x40))
        self.t.from_daw(cc(0x0C, 0))
        self.t.from_daw(cc(0x2C, 0x40))  # fader touch "LED" does not exist
        self.assertEqual(self.xt.sent, [])

    def test_vpot_ring(self):
        self.t.from_daw(cc(0x12, 0x16))  # ch3 ring, boost/cut mode
        self.assertEqual(self.xt.bytes(), [[0xB0, 50, 0x16]])


class FakeMidoPort(FakePort):
    """A port as mido.open_input/open_output returns it."""
    def __init__(self, name, callback=None):
        super().__init__()
        self.name = name
        self.callback = callback


class HuiServerTest(unittest.TestCase):
    def setUp(self):
        self.ports = {}

        def open_port(kind):
            def open_(name, virtual=False, callback=None):
                port = FakeMidoPort(name, callback)
                self.ports[f'{name} {kind}'] = port
                return port
            return open_

        names = ['X-TOUCH COMPACT']
        for target, value in [('get_input_names', lambda: names), ('get_output_names', lambda: names),
                              ('open_input', open_port('in')), ('open_output', open_port('out'))]:
            patcher = mock.patch.object(hui_server.mido, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.names = names
        self.server = HuiServer()
        self.server.POLL_INTERVAL = 0.01
        self.addCleanup(self.server.stop)

    def ping(self):
        self.ports['Python HUI in'].callback(mido.Message('note_on', note=0, velocity=0))

    def wait_for(self, state):
        deadline = time.monotonic() + 2
        while self.server.state != state and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.server.state, state)

    def test_no_xtouch_then_plugged_in(self):
        self.names.clear()
        with self.assertLogs('hui_server', 'ERROR'):
            self.assertFalse(self.server.start())
        self.assertEqual(self.server.state, hui_server.ERROR)
        self.assertFalse(self.server.running)
        self.assertEqual(sorted(self.ports), ['Python HUI in', 'Python HUI out'])

        self.names.append('X-TOUCH COMPACT')
        self.assertTrue(self.server.start())
        self.assertEqual(len(self.ports), 4)  # the HUI ports were not created again

    def test_start_ping_stop(self):
        self.assertTrue(self.server.start())
        self.assertEqual(self.server.state, hui_server.WAITING)
        self.ping()
        self.wait_for(hui_server.CONNECTED)
        self.assertEqual(self.ports['Python HUI out'].bytes(), [[0x90, 0, 0x7F]])  # ping reply

        self.server.stop()
        self.assertEqual(self.server.state, hui_server.STOPPED)
        self.ping()  # stopped: no reply, so Pro Tools takes the surface offline
        self.assertEqual(self.ports['Python HUI out'].bytes(), [[0x90, 0, 0x7F]])

    def test_restart_keeps_ports(self):
        self.server.start()
        self.server.stop()
        self.assertTrue(self.server.start())
        self.assertEqual(len(self.ports), 4)
        self.assertEqual(self.server.state, hui_server.WAITING)


if __name__ == '__main__':
    unittest.main()
