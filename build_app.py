#!/usr/bin/env python3
"""Build the local macOS application without installing or overwriting anything."""

import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "IC-7300 Clock.app")
    args = parser.parse_args()
    destination = args.output.resolve()
    if destination.exists():
        parser.error("Output already exists; choose a new location")
    if destination.suffix != ".app":
        parser.error("Output must end with .app")
    version = (root / "VERSION").read_text().strip()
    if len(version.split(".")) != 3 or not all(x.isdigit() for x in version.split(".")):
        parser.error("VERSION must contain three numeric components")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ic7300-build-", dir=destination.parent) as temporary:
        stage = Path(temporary) / destination.name
        contents = stage / "Contents"
        executable = contents / "MacOS" / "IC7300Clock"
        executable.parent.mkdir(parents=True)
        resources = contents / "Resources"
        resources.mkdir()
        for name in ("clock_sync.py", "VERSION"):
            shutil.copyfile(root / name, resources / name)
        info = {
            "CFBundleName": "IC-7300 Clock",
            "CFBundleDisplayName": "IC-7300 Clock",
            "CFBundleIdentifier": "local.ic7300.clock",
            "CFBundleExecutable": executable.name,
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": "13.0",
            "NSHighResolutionCapable": True,
        }
        with (contents / "Info.plist").open("wb") as handle:
            plistlib.dump(info, handle)
        environment = os.environ.copy()
        environment["MACOSX_DEPLOYMENT_TARGET"] = "13.0"
        environment["CLANG_MODULE_CACHE_PATH"] = str(Path(temporary) / "module-cache")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-warnings-as-errors", "-O",
                        "-framework", "Cocoa", str(root / "ClockApp.swift"), "-o", str(executable)],
                       check=True, env=environment)
        # Clear inherited metadata only on this newly generated, local bundle.
        subprocess.run(["/usr/bin/xattr", "-cr", str(stage)], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", str(stage)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(stage)], check=True)
        if destination.exists():
            raise FileExistsError("Destination appeared during build; stopped")
        stage.rename(destination)
    print(f"Built {destination}")


if __name__ == "__main__":
    main()
