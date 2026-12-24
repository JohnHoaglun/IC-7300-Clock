# IC-7300 Clock

A small macOS app that reads an Icom IC-7300’s clock and sets its **date, local time, and UTC offset from your Mac** over USB.

![IC-7300 Clock showing the USB port, Check Clock and Sync from Mac buttons, and a successful clock read](docs/ic-7300-clock.jpg)

The screenshot shows the installed app after a successful read-only clock check.

Useful when the radio’s clock has reset or drifted. It does not repair the backup battery or keep time while the radio is disconnected. See [Icom’s clock-backup guidance](https://icomamericasupport.zendesk.com/hc/en-us/articles/35050809291668-IC7300-Instruction-Manuals-and-FAQs).

## What it does

- **Check Clock:** reads the radio without changing settings.
- **Sync from Mac:** waits for the next minute, updates the date/time and UTC offset, then reads them back to verify.
- Shows errors if the radio is unavailable, another app owns its serial port, or verification fails.

The interface is compiled **Swift/AppKit**. Radio communication uses a **bundled Python script** and an existing Python 3 installation. This is not an entirely compiled app, and the Python interpreter itself is not bundled. No third-party Python packages are required.

## Requirements

- macOS 13 or later, Python 3, and Xcode or its command-line tools to build.
- An IC-7300 connected by USB, with a working USB serial driver.
- CI-V address **94 hexadecimal**. The app uses **19,200 baud**, which must match the radio.
- The Mac’s clock and timezone must be correct. Its current UTC offset, including daylight saving time, is copied to the radio.

## Build and use

```sh
git clone https://github.com/JohnHoaglun/IC-7300-Clock.git
cd IC-7300-Clock
python3 build_app.py
```

Open **IC-7300 Clock.app**, or copy it to Applications first. The build is for the architecture of the Mac running the compiler and is signed locally; no notarized binary download is provided.

1. Close RUMlogNG or other software using the radio’s serial port.
2. Select its USB port in the app. Click **Refresh** after reconnecting if needed.
3. Click **Check Clock**, then **Sync from Mac** when you want to update it. Sync can take up to a minute.

Opening the app does not change the radio. There is no background watcher or automatic startup sync.

The app looks for Python in standard Homebrew locations, then `/usr/bin/python3`. It includes its own backend and version file and does not depend on the source folder after installation.

## Command line and checks

Run `python3 clock_sync.py --help` for the standalone status/set commands. Supply your actual serial device with `--port`; the CLI also supports `--baud`.

```sh
python3 -W error -m unittest -v
```

These tests use a simulated radio. Live clock reading and a live date/time/offset update have also been verified on the development Mac. Seconds are not independently verified: CI-V exposes this clock field at minute precision.

Date, time, and offset are separate commands. If interrupted, some fields may have changed; check the clock before retrying. The utility does not send transmit, frequency, or mode commands and does not explicitly manipulate RTS/DTR. Configure the radio’s USB SEND/keying settings so serial control-line changes do not key the radio.

[Icom IC-7300 Full Manual](https://www.rigpix.com/icom/ic7300_full_manual_v9.pdf) documents the CI-V commands. The canonical project version is in `VERSION`.
