# Architecture

| Component | Responsibility |
|---|---|
| ClockApp.swift | Compiled AppKit window, serial-port selection, single-operation controls, visible results |
| clock_sync.py | Exclusive serial transport, CI-V validation, local clock/offset read and set, readback verification |
| build_app.py | Compile UI, bundle backend and VERSION, locally sign and verify the generated app |
| test_clock_sync.py | In-memory radio and timer checks for protocol and clock failure/success cases |

The app launches the bundled script with an existing Python interpreter. It passes arguments directly without a shell. The backend uses only the standard library and restores the serial settings on exit. No credentials or network connection are needed at runtime.

UTC displayed by the utility is calculated as local time minus the signed offset; it is not an independent second clock query. VERSION is the canonical version and supplies the app’s generated bundle metadata.
