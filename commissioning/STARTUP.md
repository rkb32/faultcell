# Startup and energisation checklist

For a real panel. **Not carried out: this project has no hardware.** Qualified persons only, with the site's lockout rules.
Stop at the first step that fails.

| No | Step | Accept when | Done, by, date |
|---|---|---|---|
| | **Power off** | | |
| 1 | Main switch locked off, absence of voltage proven | Meter checked before and after |  |
| 2 | Panel against drawings: devices, ratings, wire sizes, labels, torque marks | No open difference |  |
| 3 | Protective earth to door, back plate, motor and guard | Limit from the drawing set met |  |
| 4 | Insulation test with electronics disconnected | Limit from the drawing set met |  |
| 5 | Each safety channel wired separately, no bridge between channels | Continuity test per channel |  |
| | **Control power, drive breaker off** | | |
| 6 | Switch on supply only | Voltage and phase order correct |  |
| 7 | 24 V with loads off, then one branch at a time | Within the tolerance of the supply, no branch trips |  |
| 8 | Load the PLC program, compare version and checksum | Same as in `LOGS.md` |  |
| 9 | `IO_CHECKOUT.md` | All signals passed |  |
| 10 | E-stop, gate and relay with drive power still off | FAT D2 and D3 passed |  |
| | **Motion, nobody inside the guard** | | |
| 11 | Drive on, no command | No movement, no fault |  |
| 12 | Jog at the lowest speed, hand on the e-stop | Direction and scale correct |  |
| 13 | Both limits at low speed | Axis stops, only moves away |  |
| 14 | Home three times | Same position each time |  |
| 15 | Following error at production speed | Clear distance to the alarm limit |  |
| 16 | Robot in teach mode, low speed, all programs | Path clear, home signal correct |  |
| 17 | Axis and robot together at reduced speed | FAT D1 passed |  |
| | **Production** | | |
| 18 | FAT sections B to D | All passed with a witness |  |
| 19 | Backup of PLC, HMI, drive, robot and camera | Restored once on a test system |  |
