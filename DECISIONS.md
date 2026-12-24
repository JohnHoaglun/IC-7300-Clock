# Decisions

## Use the Mac as the date/time/offset reference

Context: a correct local clock and a stale offset produce an incorrect UTC display.

Options: preserve the radio offset or update all clock fields from the computer.

Choice: explicit set mode copies the Mac’s current date, local time, and UTC offset, then checks all three by readback. This assumes the host settings are correct and follows the host’s current daylight-saving rules.

## Reuse the verified Python backend in the compiled app

Options: rewrite serial handling in Swift or bundle the existing backend behind a native interface.

Choice: bundle the backend to keep the same verified clock logic in both CLI and GUI. The trade-off is requiring an installed Python interpreter. The interpreter is not included in the bundle.
