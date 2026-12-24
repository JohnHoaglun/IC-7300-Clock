#!/usr/bin/env python3
"""Standalone IC-7300 local date/time utility for macOS. Status is read-only."""

import argparse
import copy
import datetime as dt
import fcntl
import math
import os
from pathlib import Path
import select
import subprocess
import sys
import termios
import time

RADIO = 0x94
CONTROLLER = 0xE0
DATE = bytes.fromhex("1a 05 00 94")
CLOCK = bytes.fromhex("1a 05 00 95")
OFFSET = bytes.fromhex("1a 05 00 96")
IDENTITY = bytes.fromhex("19 00")
ACK = b"\xfb"
NAK = b"\xfa"


class ClockError(Exception):
    """An operation failed; success must not be reported."""


def bcd(value):
    if not 0 <= value <= 99:
        raise ClockError("BCD value outside 00–99")
    return (value // 10) * 16 + value % 10


def unbcd(value):
    if value >> 4 > 9 or value & 15 > 9:
        raise ClockError("Radio returned invalid BCD")
    return (value >> 4) * 10 + (value & 15)


def date_bytes(value):
    if not 2000 <= value.year <= 2099:
        raise ClockError("Radio supports years 2000–2099")
    return bytes(map(bcd, (value.year // 100, value.year % 100,
                           value.month, value.day)))


def time_bytes(value):
    return bytes((bcd(value.hour), bcd(value.minute)))


def decode_date(data):
    if len(data) != 4:
        raise ClockError("Wrong date response length")
    century, year, month, day = map(unbcd, data)
    if century != 20:
        raise ClockError("Radio date outside supported century")
    try:
        return dt.date(century * 100 + year, month, day)
    except ValueError as exc:
        raise ClockError("Radio returned invalid calendar date") from exc


def decode_time(data):
    if len(data) != 2:
        raise ClockError("Wrong time response length")
    try:
        return dt.time(*map(unbcd, data))
    except ValueError as exc:
        raise ClockError("Radio returned invalid clock time") from exc


def decode_offset(data):
    if len(data) != 3 or data[2] not in (0, 1):
        raise ClockError("Invalid UTC-offset response")
    hours, minutes = map(unbcd, data[:2])
    if minutes >= 60 or minutes % 5 or hours > 14 or (hours == 14 and minutes):
        raise ClockError("UTC offset outside radio's supported range")
    return dt.timedelta(minutes=(hours * 60 + minutes) * (-1 if data[2] else 1))


def offset_bytes(value):
    seconds = value.total_seconds()
    if seconds % 300 or abs(seconds) > 14 * 3600:
        raise ClockError("Mac UTC offset cannot be represented by the radio")
    minutes = int(abs(seconds) // 60)
    return bytes((bcd(minutes // 60), bcd(minutes % 60), int(seconds < 0)))


def offset_text(value):
    minutes = int(value.total_seconds() // 60)
    return f"{'-' if minutes < 0 else '+'}{abs(minutes)//60:02}:{abs(minutes)%60:02}"


def check_request(payload):
    reads = (IDENTITY, DATE, CLOCK, OFFSET)
    if payload in reads:
        return
    if payload.startswith(DATE) and len(payload) == len(DATE) + 4:
        decode_date(payload[len(DATE):])
        return
    if payload.startswith(CLOCK) and len(payload) == len(CLOCK) + 2:
        decode_time(payload[len(CLOCK):])
        return
    if payload.startswith(OFFSET) and len(payload) == len(OFFSET) + 3:
        decode_offset(payload[len(OFFSET):])
        return
    raise ClockError("Command outside the identification/clock allowlist")


def assert_port_free(port):
    alias = "/dev/tty." + port[len("/dev/cu."):]
    result = subprocess.run(
        ["/usr/sbin/lsof", "-Fp", port, alias], capture_output=True, text=True,
        timeout=5, check=False)
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise ClockError("Cannot reliably determine serial-port ownership")
    owners = {int(line[1:]) for line in result.stdout.splitlines()
              if line.startswith("p") and line[1:].isdigit()}
    if owners - {os.getpid()}:
        raise ClockError("Serial port is in use; close the other radio application first")


class SerialPort:
    """Bounded serial IO; never explicitly manipulates RTS or DTR."""

    def __init__(self, port, baud):
        self.port, self.baud = port, baud
        self.fd = None
        self.original = None

    def __enter__(self):
        if not self.port.startswith("/dev/cu.") or "/" in self.port[len("/dev/cu."):]:
            raise ClockError("Use a macOS /dev/cu. serial port")
        assert_port_free(self.port)
        try:
            self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            assert_port_free(self.port)
            self.original = termios.tcgetattr(self.fd)
            attrs = copy.deepcopy(self.original)
            attrs[0] = attrs[1] = attrs[3] = 0
            attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
            attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
            attrs[4] = attrs[5] = getattr(termios, "B" + str(self.baud))
            attrs[6][termios.VMIN] = attrs[6][termios.VTIME] = 0
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIFLUSH)
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.fd is not None:
            try:
                if self.original is not None:
                    termios.tcsetattr(self.fd, termios.TCSANOW, self.original)
            finally:
                os.close(self.fd)
                self.fd = None

    def __exit__(self, *_):
        self.close()

    def send(self, data):
        deadline = time.monotonic() + 2
        while data:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [self.fd], [], remaining)[1]:
                raise ClockError("Timed out sending a command")
            count = os.write(self.fd, data)
            if count <= 0:
                raise ClockError("Serial write did not advance")
            data = data[count:]

    def receive(self, timeout):
        if not select.select([self.fd], [], [], max(0, timeout))[0]:
            return b""
        return os.read(self.fd, 4096)


class CIV:
    def __init__(self, transport):
        self.transport = transport

    def exchange(self, payload):
        check_request(payload)
        outgoing = bytes((254, 254, RADIO, CONTROLLER)) + payload + b"\xfd"
        self.transport.send(outgoing)
        deadline = time.monotonic() + 2
        buffer = b""
        while time.monotonic() < deadline:
            buffer += self.transport.receive(deadline - time.monotonic())
            if len(buffer) > 65536:
                raise ClockError("Excessive serial input without a valid response")
            while b"\xfd" in buffer:
                frame, buffer = buffer.split(b"\xfd", 1)
                start = frame.rfind(b"\xfe\xfe")
                if start < 0:
                    continue
                frame = frame[start:] + b"\xfd"
                if frame == outgoing:
                    continue  # USB echo is not a reply or an acknowledgment.
                if frame[:4] != bytes((254, 254, CONTROLLER, RADIO)):
                    continue  # Broadcasts or another controller's traffic.
                reply = frame[4:-1]
                if reply == NAK:
                    raise ClockError("Radio rejected the command")
                is_read = payload in (IDENTITY, DATE, CLOCK, OFFSET)
                if (is_read and reply.startswith(payload)) or (not is_read and reply == ACK):
                    return reply
                raise ClockError("Unexpected addressed response; stopped")
        raise ClockError("No valid radio reply (echo alone is not a reply)")

    def identify(self):
        if self.exchange(IDENTITY) != IDENTITY + bytes((RADIO,)):
            raise ClockError("Responding radio did not identify as IC-7300")

    def read(self, command):
        return self.exchange(command)[len(command):]

    def write(self, command, value):
        if self.exchange(command + value) != ACK:
            raise ClockError("Missing write acknowledgment")


def read_clock(client):
    for _ in range(3):
        date_before = decode_date(client.read(DATE))
        clock = decode_time(client.read(CLOCK))
        date_after = decode_date(client.read(DATE))
        offset = decode_offset(client.read(OFFSET))
        if date_before == date_after:
            return dt.datetime.combine(date_before, clock), offset
    raise ClockError("Date changed during every clock read; retry later")


def local_now():
    return dt.datetime.now().astimezone()


def require_offset(radio_offset, host):
    if host.utcoffset() != radio_offset:
        raise ClockError(
            f"Offset mismatch: radio {offset_text(radio_offset)}, "
            f"Mac {offset_text(host.utcoffset())}. UTC offset verification failed.")


def print_status(radio, offset, host):
    derived = radio - offset
    print(f"Radio local: {radio:%Y-%m-%d %H:%M} (minute precision)")
    print(f"Radio UTC offset: {offset_text(offset)}")
    print(f"Radio derived UTC: {derived:%Y-%m-%d %H:%M}")
    print(f"Mac local: {host:%Y-%m-%d %H:%M:%S %Z} ({offset_text(host.utcoffset())})")
    difference = radio - host.replace(tzinfo=None, second=0, microsecond=0)
    print(f"Clock difference at minute precision: {difference}")


def set_clock(client, now=local_now, sleep=time.sleep, monotonic=time.monotonic):
    _, offset = read_clock(client)
    initial = now()
    date_bytes(initial)
    offset_bytes(initial.utcoffset())
    target_stamp = (math.floor(initial.timestamp() / 60) + 1) * 60
    wall_start, mono_start = initial.timestamp(), monotonic()
    print("Waiting for the next minute boundary (at most 60 seconds)...", flush=True)
    while True:
        current = now()
        elapsed = monotonic() - mono_start
        if abs(current.timestamp() - wall_start - elapsed) > 2 or elapsed > 62:
            raise ClockError("Host clock moved or minute-boundary wait expired; no write attempted")
        remaining = target_stamp - current.timestamp()
        if remaining <= 0:
            break
        sleep(min(remaining, 0.25))
    if current.timestamp() - target_stamp > 1:
        raise ClockError("Missed minute boundary; no write attempted. Run again")
    # Stop if another controller changed the offset during our wait.
    if decode_offset(client.read(OFFSET)) != offset:
        raise ClockError("Radio offset changed during wait; no write attempted")
    if abs(now().timestamp() - current.timestamp()) > 1:
        raise ClockError("Preflight exceeded the minute-boundary window; no write attempted")
    attempted_write = False
    try:
        attempted_write = True
        if offset != current.utcoffset():
            client.write(OFFSET, offset_bytes(current.utcoffset()))
        client.write(DATE, date_bytes(current))
        client.write(CLOCK, time_bytes(current))
        radio, after_offset = read_clock(client)
        host = now()
        require_offset(after_offset, host)
        if abs(host.timestamp() - wall_start - (monotonic() - mono_start)) > 2:
            raise ClockError("Host clock moved during update")
        expected = host.replace(tzinfo=None, second=0, microsecond=0)
        if radio != expected:
            raise ClockError("Date/time readback does not match the Mac's current local minute")
        if host.timestamp() - current.timestamp() > 10:
            raise ClockError("Verification took too long")
    except BaseException:
        if attempted_write:
            print("Update was not verified; date/time/offset may be partially changed. Run status before retrying.",
                  file=sys.stderr)
        raise
    print("SUCCESS: date, local time, and UTC offset read back correctly against the Mac.")
    print_status(radio, after_offset, host)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "set"), nargs="?", default="status")
    parser.add_argument("--port", required=True, help="macOS /dev/cu. USB serial port")
    parser.add_argument("--baud", type=int, choices=(9600, 19200, 38400, 115200), default=19200)
    parser.add_argument("--version", action="version",
                        version=Path(__file__).with_name("VERSION").read_text().strip())
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("The serial transport is supported on macOS only")
    try:
        with SerialPort(args.port, args.baud) as transport:
            client = CIV(transport)
            client.identify()
            if args.action == "set":
                set_clock(client)
            else:
                print_status(*read_clock(client), local_now())
                print("Read-only status: no radio settings changed.")
        return 0
    except (ClockError, OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelled. If interrupted during setting, run status to check both fields.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
