# Change log, open points, handover

## Changes
| Date | Change | Checked by |
|---|---|---|
| 2026-12-23 | PC build: control, simulated axis, 7 faults, recovery drill | 14 of 14 tests passed on the PC |
| 2026-12-23 | Same control code in TwinCAT 3.1 build 4026 on a cloud PC | One cycle and a gate fault |
| 2026-12-23 | NC axis replaces the simple axis in TwinCAT | Cycle check, 7 of 7 faults once |
| 2026-12-23 | Machine data published over OPC UA, symbol file copied to the runtime | Port open, no client connected yet |
| 2026-12-23 | Ignition 8.3.11 installed on the second try | Service and web page answer |
| 2026-12-24 | Project rebuilt after the restart problem (risk R3) | Cycle check, 7 of 7 faults once more |
| 2026-12-24 | Allen-Bradley version of the ladder block | PC simulation, 43 of 43 planted errors caught, not imported |
| 2026-12-24 | Recovery drill on TwinCAT, all 184 variants in 401 runs, repeats, one planted defect | 0 differences from the PC, raw results saved |
| 2026-12-24 | Camera picture to PLC part record | 13 parts, stopped link raises an alarm |
| 2026-12-24 | All 12 faults recovered through the Ignition screens by a script; held jog button fixed | 12 of 12 after the fix |
| 2026-12-25 | Production and fault records written from a live TwinCAT run | Counts match the PLC |
| 2026-12-25 | Second ladder block (jog interlocks); move and robot permits now used by the control code | Both blocks on TwinCAT, 0 differences |
| 2026-12-25 | Robot bridge and RoboDK station with a Fanuc arm; C++ fault logger; alarm journal | Each run against TwinCAT |
| 2026-12-25 | A move that stops short now raises the following-error alarm (found by FAT row C4) | 10 new PC tests, FAT run again: 27 passed, 0 failed |
| 2026-12-25 | Alarm 13: robot not at home while a move is commanded or the machine is stopped | PC tests; 15 of 15 cases on TwinCAT (`tc_silent.py`); FAT 27 passed, 1 failed (B10) |
| 2026-12-25 | Robot changed to LR Mate 200iD/7L on a 600 mm pedestal so its reach stays inside the fence | 47 electrical tests; robot live check 5 of 5 on TwinCAT + RoboDK |
| 2026-12-26 | Alarm 14: drive not enabled, or axis not coming to rest. Alarm 13 also when at-home is lost during homing. Both now need homing again (open points 20 to 22, then a second review) | PC tests; 6 drive cases on TwinCAT (`tc_silent.py drive`): 5 passed first time, the sixth showed open point 26 and the test now expects it. Then all 21 cases of `tc_silent.py` passed |
| 2026-12-26 | Recovery screen adds a Home step when the axis has lost its position (was open point 26) | PC screen tests; run in Ignition with TwinCAT, recovered |
| 2026-12-26 | Alarm 13 steps now include a check of where the arm is, before the signal repair, so a correct signal is not repaired (was open point 23) | PC drill and screen tests; run in Ignition with TwinCAT, recovered |
| 2026-12-26 | A flickering drive enable raises alarm 14 at the third drop. It showed as a jam while moving, as failed homing while homing, and as nothing in Idle (was open point 25) | 6 PC tests that failed before the change; TwinCAT silent-stop cases 22 of 22 |

## Open points
| No | Point | Needed from | By |
|---|---|---|---|
| 1 | TwinCAT trial licence ends about 2026-12-31 | Owner types the code | 2026-12-30 |
| 8 | Ladder file not imported into Studio 5000 | A licence |  |
| 10 | Safety design not validated | Qualified person |  |
| 11 | No LabVIEW program built | LabVIEW installation |  |
| 17 | FAT rows that need hardware or a person are blank, and there is no witness | A person, hardware |  |
| 18 | Robot targets are placeholders: no chute positions, gripper, or reach and collision check. Gripper length is not in the fence margin | RoboDK station work |  |
| 19 | FAT row B10 (stuck reset button) failed once in the full run and passed 3 of 3 alone. Likely the usermode runtime running late; not proven | Real-time runtime |  |
| 27 | The 1 s drive enable limit has only run against a simulated axis; a real drive with a brake may need longer | A real drive |  |

## Handover
| Item | Where | Handed over |
|---|---|---|
| PLC source and how to build it | `plc/`, `twincat/`, `README.md` |  |
| Ladder source, Allen-Bradley version | `ladder/`, `rockwell/` |  |
| Alarm list with recovery steps, drill report | `alarms.json`, `drill/` |  |
| Drawings, parts list, safety package | `electrical/` |  |
| Robot and camera interface | `robot/`, `vision/` |  |
| Database and test station | `mes/` |  |
| Signed FAT, I/O checkout and startup list | `commissioning/` |  |
| Backups, licences, passwords handed over in person, never in a file | Owner |  |
| Operator training: every alarm recovered once by each operator | FAT section C |  |
| Open points accepted by the customer | This page |  |
