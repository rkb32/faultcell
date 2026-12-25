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

## Open points
| No | Point | Needed from | By |
|---|---|---|---|
| 1 | TwinCAT trial licence ends about 2026-12-31 | Owner types the code | 2026-12-30 |
| 8 | Ladder file not imported into Studio 5000 | A licence |  |
| 10 | Safety design not validated | Qualified person |  |
| 11 | No LabVIEW program built | LabVIEW installation |  |
| 17 | FAT rows that need hardware or a person are blank, and there is no witness | A person, hardware |  |
| 18 | Robot targets are placeholders: no pallet, gripper, reach or collision check | RoboDK station work |  |
| 19 | A move held because the robot left home mid-move raised no alarm. Fixed in code (alarm 13, `drill/test_home_signal.py`, PC); TwinCAT test pending | Server time |  |
| 20 | Jam just short of a target not tested on TwinCAT | Server time |  |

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
