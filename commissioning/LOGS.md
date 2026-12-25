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

## Open points
| No | Point | Needed from | By |
|---|---|---|---|
| 1 | TwinCAT trial licence ends about 2026-12-31 | Owner types the code | 2026-12-30 |
| 2 | OPC UA server needs one login user, Ignition needs its first user | Owner sets the passwords |  |
| 3 | Alarm screen in Ignition with the recovery steps | Points 1 and 2 |  |
| 4 | Ladder block compared with its text version on the PLC: result not known when this was written |  |  |
| 5 | Full drill (steps left out, steps swapped) has only run on the PC |  |  |
| 6 | One run per fault and date on TwinCAT, 10 are planned |  |  |
| 7 | The ladder reads the reset button, but `ST_Inputs` has no input for it | PLC and drawings |  |
| 8 | Ladder file not imported into Studio 5000 | A licence |  |
| 9 | Test outputs of 2026-12-23 and 2026-12-24 are not saved | Rerun and save |  |
| 10 | Safety design not validated | Qualified person |  |
| 11 | No LabVIEW program built | LabVIEW installation |  |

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
