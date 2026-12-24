# Specification

Provide a manually launched Mac app and standalone CLI to read and set an IC-7300 clock over USB. Use the Mac’s local date, time, and current UTC offset as the reference.

- Verify model identity and validate CI-V framing, BCD, dates, and offsets.
- Keep status read-only; require the explicit set action or Sync button to write.
- Obtain exclusive serial access and stop on busy ports, missing replies, or errors.
- Align writes to a minute boundary and check acknowledgments and readback.
- Report partial-update risk on failure; never report success on acknowledgment alone.
- Include the Python backend in the compiled Swift app; use an installed interpreter without third-party packages.
- Do not change frequency, mode, transmit, or radio power settings.
- Do not install a watcher or background service. Automatic correction on reconnect is future work.

Production source comprises clock_sync.py, ClockApp.swift, and build_app.py. Tests are test_clock_sync.py. Generated apps, caches, and third-party files are excluded from test/code measurements.
