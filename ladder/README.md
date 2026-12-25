# Ladder logic

`panel.rungs` is the only source: 12 commented rungs for permits, stack light, horn, reset lamp and stuck-button check.
`ladder.py` turns it into a real TwinCAT ladder block (PLCopen XML import) and into the same logic as structured text.

- `python ladder/ladder.py xml`: ladder block for TwinCAT. `st`: text version. `twin`: text version plus the on-PLC test block
- `python -m pytest -q ladder`: behaviour written by hand against the rungs, the XML read back into logic, planted mistakes
- `twincat/check_ladder.ps1`: on the PLC, feeds the ladder block and the text version the same inputs and counts differences

Result on TwinCAT 3.1 build 4026.29, 2026-12-24: 184,600 steps (all 2,048 input combinations, then random), 0 differences,
and a planted difference was seen. The drive power permit in this block is in use: `MAIN` takes it from the ladder.

Limits: monitoring and permits only. The safety relay stops the machine, not this logic.
