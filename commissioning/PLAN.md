# Project plan

Simulated cell on a PC and a cloud PC. No hardware. Status on 2026-12-25.

## Scope
| In | Out |
|---|---|
| Servo pallet axis, guard gate, e-stop, safety relay (monitored by the PLC) | Any validated safety function |
| Robot and camera handshake, HMI alarms with recovery steps | Real robot, camera, drive or panel |
| Panel drawings, database, test station, Allen-Bradley port of the ladder | CE or UL approval |
| Recovery drill: do the alarm instructions really restart the machine? | Cycle time guarantees |

Assumptions: one operator, one part type at a time, reset button outside the guard with a full view, 10 ms PLC task.
Pass bar: every alarm restarts the machine by its own steps, no movement before Start, same result in 10 runs.

## Work breakdown
Hours are estimates for one engineer, not measured.

| ID | Work | Needs | Hours | Status |
|---|---|---|---|---|
| 1 | Machine description, states, faults, pass bar | - | 8 | Done |
| 2 | PLC control with simulated axis, PC tests | 1 | 40 | Done |
| 3 | Recovery drill on the PC | 2 | 24 | Done, 920 runs over 12 faults (fault 13 added later) |
| 4 | TwinCAT runtime on a cloud PC | 2 | 12 | Done |
| 5 | NC axis in TwinCAT | 4 | 16 | Done |
| 6 | Ladder block, compared with its text version on the PLC | 5 | 12 | Done, 0 differences |
| 7 | OPC UA and Ignition: tags, alarms, recovery screen | 5 | 40 | Done, run by script |
| 8 | Robot handshake, faults, recovery | 3 | 32 | PLC handshake done; RoboDK station with placeholder targets, no reach or collision check |
| 9 | Camera station | 3 | 32 | Done with synthetic pictures |
| 10 | Panel drawings, calculations, safety package | 1 | 60 | In work |
| 11 | Production database and test station | 8, 9 | 32 | In work |
| 12 | Allen-Bradley port of the ladder block | 6 | 16 | Simulated, not imported |
| 13 | Full drill on TwinCAT, all faults | 5, 8, 9 | 16 | Done, results in `results/` (before fault 13); rerun after control changes |
| 14 | FAT with a witness | 7, 10, 11, 13 | 16 | Open |
| 15 | Handover | 14 | 8 | Open |

Total: 364 h. Longest chain: 160 h (1, 2, 3, 8, 11, 14, 15).

## Risks
| ID | Risk | Happened here | Effect | Action |
|---|---|---|---|---|
| R1 | Trial licence missing or run out | 2026-12-23: the OPC UA server had no licence. New 7-day trial on 2026-12-24 | HMI link down, tests stop | Renew before 2026-12-31. Ignition trial needs a reset every 2 hours. Check licences before each test day |
| R2 | Cloud PC limits | Software runtime without timing guarantee, daily switch-off at 1:00 AM, new address after each stop | No cycle time claims, broken sessions | Save before 1:00 AM, count scans and not seconds, free credit ends 2027-03-21 |
| R3 | PLC does not come back after a restart | 2026-12-23 23:43: OPC UA server crashed during a TwinCAT restart, both PLC ports were gone | Machine dead until someone looks | Restart the TwinCAT service (worked at 23:44), then check state and ports before any test |
| R4 | Installer reports success but installs nothing | 2026-12-23 23:46: Ignition under the Windows system account, exit code 0, no service | Hours lost on a false "done" | Set the owner account. Always check the service and its web page, never only the exit code |
| R5 | Old project open in the editor while files change | 2026-12-23: editor asked to reload | Old code saved over new code | New folder for every build, close the editor without saving |
| R6 | Build script hides compiler messages | 2026-12-24: build failed with no reason shown | Guessing | Script now prints compiler messages |
| R7 | Simulation kinder than the real machine | Jam and slip do not feed back into the NC axis | Tests pass, machine fails | Marked in every report, repeat FAT on hardware |
| R8 | Safety design taken as validated | No | Injury | Label on every page, checklist for a qualified person |
| R9 | Studio 5000 refuses the ladder file | Not tried | Port delayed | Import at the first chance, the rungs can be typed in by hand |
