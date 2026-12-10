# Changelog

## 0.1.0 — 2026-12-11

- Initial experimental release for the inspected `048D:C986` revision `0600` keyboard with `L380_8176_FW_V0006` firmware.
- Added a GUI slider and command-line control for the verified 8-bit hardware brightness source.
- Added identity checks, limited firmware fingerprints, a single-address write restriction, readback verification and serialized access.
- Confirmed 0, 5, 16, 77 and 255 on the tested device; the owner confirmed steady brightness below native Low at 16.
- Added offline tests for protocol restrictions, firmware mismatch, cleanup and invalid requests.

Known limitations: one physical device tested; sleep/resume and long-term behavior remain incompletely characterized. No automatic startup or persistence across controller reinitialization is provided.
