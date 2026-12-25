# Ladder block for Studio 5000

`FB_PanelLogic.L5X` is an Add-On Instruction made from the same rungs as the TwinCAT ladder (`ladder/panel.rungs`).
**It has not been imported into Studio 5000 or run on a controller.** The proof so far is a scan simulator on a PC.

- `python rockwell/to_l5x.py`: writes the L5X file
- `python rockwell/sim.py`: compares the rungs read back from the file with the rung tree and with hand-written equations
- `python -m pytest -q rockwell`

| Check (2026-12-24) | Result |
|---|---|
| All 2048 input combinations from 32 earlier states | 65,536 scans, 0 differences |
| Random run, 10 ms scan, button held up to 4 s | 30,000 scans, timer finished 43 times, 0 differences |
| Planted errors: every contact swapped, every branch leg dropped, 4 wrong presets | 43 of 43 caught |

Differences from TwinCAT that the file handles:

| Topic | What the file does |
|---|---|
| Timer | `FB_Delay` counts scans, TON measures time. Preset is 3000 ms, written by a MOV rung so existing instances get a change |
| Timer done bit | TON and the `.DN` contact are two legs of one branch, TON first, so the rung uses this scan's done bit |
| Power-up | Prescan clears OTE bits and the TON, so the horn seal-in starts off, as in TwinCAT |
| Fault already there at power-up | The one-shot is rung logic, not ONS, so the horn sounds in both |
| Block not called | EnableInFalse switches every permit off. Without it a permit keeps its last value (tested) |

Unverified, check at the first import: the XML layout and attribute names, `TON(tag,?,?)` as operand text, scan-mode
routines listed under `Routines`, EnableInFalse rungs running with power, and a TON adding no time on its first true scan.
