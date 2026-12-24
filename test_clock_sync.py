"""Protocol and clock integration checks against an in-memory radio."""

import contextlib
import datetime as dt
import io
import unittest
from unittest.mock import patch

import clock_sync as c


class Radio:
    def __init__(self):
        self.values = {c.IDENTITY: b"\x94", c.DATE: bytes.fromhex("20 00 01 01"),
                       c.CLOCK: bytes.fromhex("00 12"), c.OFFSET: bytes.fromhex("05 00 01")}
        self.requests = []
        self.pending = b""
        self.reject = None
        self.ignore_time_write = False

    def send(self, frame):
        payload = frame[4:-1]
        self.requests.append(payload)
        if payload in self.values:
            reply = payload + self.values[payload]
        else:
            command = payload[:4]
            reply = c.NAK if command == self.reject else c.ACK
            if reply == c.ACK and not (command == c.CLOCK and self.ignore_time_write):
                self.values[command] = payload[4:]
        self.pending = frame + bytes.fromhex("fe fe e0 94") + reply + b"\xfd"

    def receive(self, _):
        # Fragment both echo and response to exercise real byte-stream parsing.
        result, self.pending = self.pending[:3], self.pending[3:]
        return result


class Timer:
    def __init__(self):
        self.value = dt.datetime(2026, 12, 31, 23, 59, 59, 750000,
                                 tzinfo=dt.timezone(dt.timedelta(hours=-5)))
        self.elapsed = 0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.elapsed += seconds
        self.value += dt.timedelta(seconds=seconds)


class ClockTests(unittest.TestCase):
    def setUp(self):
        self.radio = Radio()
        self.client = c.CIV(self.radio)
        self.timer = Timer()

    def run_set(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            c.set_clock(self.client, self.timer.now, self.timer.sleep,
                        lambda: self.timer.elapsed)

    def test_identity_and_status_never_write(self):
        self.client.identify()
        clock, offset = c.read_clock(self.client)
        self.assertEqual(clock, dt.datetime(2000, 1, 1, 0, 12))
        self.assertEqual(offset, dt.timedelta(hours=-5))
        self.assertTrue(all(p in (c.IDENTITY, c.DATE, c.CLOCK, c.OFFSET)
                            for p in self.radio.requests))

    def test_set_at_local_midnight_updates_both_fields(self):
        self.run_set()
        self.assertEqual(self.radio.values[c.DATE], bytes.fromhex("20 27 01 01"))
        self.assertEqual(self.radio.values[c.CLOCK], bytes.fromhex("00 00"))
        self.assertEqual(self.radio.values[c.OFFSET], bytes.fromhex("05 00 01"))
        writes = [p for p in self.radio.requests if p not in self.radio.values]
        self.assertEqual([p[:4] for p in writes], [c.DATE, c.CLOCK])

    def test_mac_offset_replaces_mismatched_radio_offset(self):
        self.radio.values[c.OFFSET] = bytes.fromhex("04 00 01")
        self.run_set()
        self.assertEqual(self.radio.values[c.OFFSET], bytes.fromhex("05 00 01"))
        writes = [p for p in self.radio.requests if p not in self.radio.values]
        self.assertEqual([p[:4] for p in writes], [c.OFFSET, c.DATE, c.CLOCK])

    def test_offset_roundtrip_includes_fractional_timezones(self):
        for minutes in (-360, 0, 330, 345, 840):
            offset = dt.timedelta(minutes=minutes)
            self.assertEqual(c.decode_offset(c.offset_bytes(offset)), offset)
        with self.assertRaises(c.ClockError):
            c.offset_bytes(dt.timedelta(seconds=1))

    def test_rejected_date_does_not_send_time_write(self):
        self.radio.reject = c.DATE
        with self.assertRaisesRegex(c.ClockError, "rejected"):
            self.run_set()
        self.assertFalse(any(p.startswith(c.CLOCK) and len(p) > 4
                             for p in self.radio.requests))

    def test_ack_without_effect_is_not_success(self):
        self.radio.ignore_time_write = True
        with self.assertRaisesRegex(c.ClockError, "readback"):
            self.run_set()

    def test_wrong_radio_identity_stops(self):
        self.radio.values[c.IDENTITY] = b"\xa4"
        with self.assertRaisesRegex(c.ClockError, "identify"):
            self.client.identify()

    def test_bad_bcd_date_time_and_offset_are_rejected(self):
        cases = [(c.decode_date, bytes.fromhex("20 26 02 30")),
                 (c.decode_date, bytes.fromhex("20 26 1a 01")),
                 (c.decode_time, bytes.fromhex("24 00")),
                 (c.decode_offset, bytes.fromhex("14 05 00")),
                 (c.decode_offset, bytes.fromhex("05 00 02"))]
        for decoder, value in cases:
            with self.subTest(value=value), self.assertRaises(c.ClockError):
                decoder(value)

    def test_non_clock_commands_are_blocked_before_send(self):
        for payload in (b"\x1c\x00\x01", b"\x05\x00\x00\x00\x00\x14"):
            with self.assertRaises(c.ClockError):
                self.client.exchange(payload)
        self.assertEqual(self.radio.requests, [])

    def test_echo_alone_times_out(self):
        class Echo:
            def send(self, frame):
                self.frame = frame

            def receive(self, _):
                return self.frame

        with patch.object(c.time, "monotonic", side_effect=[0, 0, 0, 3]):
            with self.assertRaisesRegex(c.ClockError, "echo alone"):
                c.CIV(Echo()).exchange(c.CLOCK)

    def test_host_clock_jump_stops_before_write(self):
        def jump(seconds):
            self.timer.sleep(seconds)
            self.timer.value += dt.timedelta(hours=1)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(c.ClockError, "moved"):
            c.set_clock(self.client, self.timer.now, jump, lambda: self.timer.elapsed)
        self.assertTrue(all(p in self.radio.values for p in self.radio.requests))

    def test_port_in_use_prevents_open(self):
        result = c.subprocess.CompletedProcess([], 0, "p999999\n", "")
        with patch.object(c.subprocess, "run", return_value=result), patch.object(c.os, "open") as opened:
            with self.assertRaisesRegex(c.ClockError, "in use"):
                with c.SerialPort("/dev/cu.example", 19200):
                    self.fail("Busy port was opened")
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
