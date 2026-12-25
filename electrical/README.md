# Electrical, safety and CAD package

Everything is generated from **`panel.py`**: drawings, wire list, terminal plan, parts list, PLC addresses, calculations and the 3D
model. Change that file, never the output. Design exercise with example ratings, not for construction.

| File | Content |
|---|---|
| `out/drawings.pdf` | 9 sheets: power, 24 V, safety, PLC inputs (2), PLC outputs, terminals, layout 1:5, parts |
| `out/wires.csv`, `terminals.csv`, `plc_io.csv`, `bom.csv` | Lists for building and for the PLC project |
| `out/single_faults.csv` | Every simulated safety fault and what finds it |
| `out/layout.dxf` | Backplate layout in mm |
| `out/panel.step`, `cell.step` (and `.FCStd`) | 3D panel and guarded cell |
| `CALCS.md` | Loads, protection, voltage drop, heat, short-circuit rating |
| `SAFETY.md` | Risk assessment, safety functions, category argument, open points, empty validation checklist |

## Regenerate
Run inside this folder. If FreeCAD leaves a `>>>` prompt open, type `exit()`.
```
python build.py                 # drawings, lists, calculations. Stops if a check fails
freecadcmd cad.py               # 3D files (FreeCAD 1.1.4 was used)
python cad_view.py              # pictures of the 3D model
python -m pytest -q             # checks and planted errors
```
Needs reportlab, ezdxf, matplotlib, numpy, pytest and pymupdf.

## What is checked
Loose ends, one wire per terminal, wire numbers, wire size against protection, colours, separate safety channels, the safety
circuit by simulation, every `ST_Inputs` field in `../plc/types.st`, robot and camera signals, 24 V load, layout clearances, door
depth, earthing, robot reach and fence distance, and the STEP files against the source.
21 planted errors and 3 outdated 3D models prove the checks can fail.

## Limits
- Ratings and sizes are examples. Real part numbers, wire bending space and spacings are not chosen or checked.
- No standard was read directly. Code values come from secondary sources and are marked in `CALCS.md` and `SAFETY.md`.
- The safety circuit was simulated from the wire list, not built or measured. No PL calculation.
- The PLC code does not use the robot and camera signals from here unless they are added there with the same names.
