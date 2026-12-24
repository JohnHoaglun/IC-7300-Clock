# Delivery plan

The manually invoked setter and Mac application are implemented. Background connection detection is a separate future feature.

| Order | Scope and ownership | Dependency / stop condition |
|---|---|---|
| 1 | Backend owns serial framing and clock operations | Stop on wrong identity, busy port, invalid reply, or rejected command |
| 2 | UI owns process lifecycle and user actions | Depends on the status/set CLI; prevent overlapping operations |
| 3 | Builder owns bundle and canonical-version metadata | Depends on backend/UI; stop on compile/signing failure or existing output |
| 4 | Verification owns simulator and manual hardware checks | Do not claim a live success without readback |

Work is sequential because each packaging layer consumes the previous one. Invariants: no write on launch/status, only identification and clock commands, explicit synchronization, Mac date/time/offset as reference, and visible errors. No background installation is included.

Documentation follow-up: capture the actual installed application, review the image, embed it in README using a relative path, and verify the image is included in the pushed commit. This small documentation pass is handled sequentially; production code is unchanged.
