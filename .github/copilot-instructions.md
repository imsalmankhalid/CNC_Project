# Copilot instructions – MbW Lathe

- Before touching calibration, motion control, half-nut, HAL step timing or
  settings in `lathe_rpi/`, read `.github/skills/mbw-lathe/ENGINEERING_LOG.md`.
- After every such change (or revert), append an entry to that log, update its
  "Current state" table, and record operator measurements verbatim.
- Repo files use CRLF line endings – preserve them when editing.
- Run tests with: `cd lathe_rpi && QT_QPA_PLATFORM=offscreen env/bin/python -m pytest tests -q`
