"""Tests for the MCU <-> HUI translation. Run with: python3 -m unittest -v"""
import unittest

import mido

from hui_server import Translator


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
        self.assert_switch(0, 0, 7)     # rec arm ch1
        self.assert_switch(8 + 4, 4, 3)  # solo ch5 (example from the HUI spec)
        self.assert_switch(16 + 7, 7, 2)  # mute ch8
        self.assert_switch(24, 0, 1)    # select ch1
        self.assert_switch(32 + 2, 2, 5)  # v-pot push ch3 -> v-sel

    def test_fader_touch(self):
        self.assert_switch(104, 0, 0)
        self.assert_switch(111, 7, 0)

    def test_note_off_also_releases(self):
        self.t.from_xtouch(mido.Message('note_off', channel=0, note=8))
        self.assertEqual(self.pt.bytes(), [[0xB0, 0x0F, 0], [0xB0, 0x2F, 0x03]])

    def test_transport(self):
        for mcu, port in [(91, 1), (92, 2), (93, 3), (94, 4), (95, 5)]:
            self.assert_switch(mcu, 0x0E, port)
        self.assert_switch(86, 0x0F, 3)  # cycle -> loop

    def test_bank_and_channel(self):
        self.assert_switch(46, 0x0A, 1)  # bank left
        self.assert_switch(47, 0x0A, 3)  # bank right
        self.assert_switch(48, 0x0A, 0)  # channel left
        self.assert_switch(49, 0x0A, 2)  # channel right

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

    def test_fader_motor(self):
        self.t.from_daw(cc(0x03, 0x40))
        self.assertEqual(self.xt.sent, [])  # waits for the LSB
        self.t.from_daw(cc(0x23, 0x00))
        self.assertEqual(self.xt.sent, [mido.Message('pitchwheel', channel=3, pitch=0)])

    def test_leds(self):
        for zone, port, mcu in [(0, 3, 8), (5, 2, 21), (7, 1, 31), (2, 7, 2),
                                (0x0E, 4, 94), (0x0E, 5, 95), (0x0F, 3, 86)]:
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
        self.assertEqual(self.xt.bytes(), [[0x90, 25, 127], [0x90, 17, 127]])

    def test_unknown_led_ignored(self):
        self.t.from_daw(cc(0x0C, 0x16))  # timecode LEDs: nothing on the X-Touch
        self.t.from_daw(cc(0x2C, 0x40))
        self.t.from_daw(cc(0x0C, 0))
        self.t.from_daw(cc(0x2C, 0x40))  # fader touch "LED" does not exist
        self.assertEqual(self.xt.sent, [])

    def test_vpot_ring(self):
        self.t.from_daw(cc(0x12, 0x16))  # ch3 ring, boost/cut mode
        self.assertEqual(self.xt.bytes(), [[0xB0, 50, 0x16]])


if __name__ == '__main__':
    unittest.main()
