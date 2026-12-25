# Factory acceptance test

Rule: a step has a result only with a date and evidence. Empty means not tested.
**The results below belong to the software of that date: servo axis, 7 faults, no robot, no camera, no ladder. Repeat them after
every software change.** They were run by script on a simulated machine, one run each, without a witness.

## A. Before the test
| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| A1 | Note the software version and the changes since the last FAT | Version written in `LOGS.md` |  |  |  |  |
| A2 | Check TwinCAT and Ignition licences | Valid for the whole test day |  |  |  |  |
| A3 | Complete `IO_CHECKOUT.md` | Every signal passed |  |  |  |  |
| A4 | Run the PC tests | All pass |  |  |  |  |

## B. States and operator commands
| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| B1 | Power up | ABORTED, no movement | ABORTED, speed 0 | 2026-12-24 | E1 |  |
| B2 | Press Clear before the safety relay reset | Refused with "safety not reset" | Refused, code 1 (SAFETY_NOT_RESET) | 2026-12-24 | E1 |  |
| B3 | Press the relay reset button, then Clear | STOPPED, no movement | STOPPED, speed 0 | 2026-12-24 | E1 |  |
| B4 | Press Reset before homing | Refused with "not homed" |  |  |  |  |
| B5 | Press Home | Moves to the switch, position 0 | Homed, position 0.0 mm | 2026-12-24 | E1 |  |
| B6 | Press Reset | IDLE, no movement | IDLE, speed 0 | 2026-12-24 | E1 |  |
| B7 | Press Start | Moves between 100 and 950 mm | EXECUTE, 4 moves counted in 10.1 s | 2026-12-24 | E1 |  |
| B8 | Press Stop while moving | Controlled stop, STOPPED |  |  |  |  |
| B9 | Hold a jog button into an active limit | Refused |  |  |  |  |
| B10 | Hold relay reset for more than 3 s | "Reset button stuck", lamp off |  |  |  |  |

## C. Faults: cause it while running, follow only the steps on the alarm, then Reset and Start
Expect for every row: right alarm first, machine stops, restarts by its own steps, no movement before Start.

| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| C1 | E-stop pressed | Alarm 1, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C2 | Gate opened | Alarm 2, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C3 | Motor breaker tripped | Alarm 3, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C4 | Pallet jammed | Alarm 4, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C5 | Encoder slip into the limit | Alarm 5, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C6 | Home switch broken | Alarm 6, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C7 | Safety relay drops by itself | Alarm 7, see above | As expected | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C8 | Robot fault | Alarm 8, see above |  |  |  |  |
| C9 | Robot stalls in its program | Alarm 9, see above |  |  |  |  |
| C10 | Robot drops the part | Alarm 10, see above |  |  |  |  |
| C11 | Camera dead | Alarm 11, see above |  |  |  |  |
| C12 | Three unreadable labels in a row | Alarm 12, see above |  |  |  |  |
| C13 | Following error while running without a jam | Below the 10 mm alarm limit | Worst 1.95 mm | 2026-12-23, 2026-12-24 | E2, E3 |  |
| C14 | Repeat C1 to C12 ten times | Same result every time |  |  |  |  |

## D. Interlocks, HMI and data
| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| D1 | Command an axis move while the robot is in the pallet area | Axis stays, robot finishes |  |  |  |  |
| D2 | Break one safety channel at a time | Relay drops, cannot be reset until both are healthy |  |  |  |  |
| D3 | Tape down the relay reset button, then close the gate | Relay stays off |  |  |  |  |
| D4 | Give the alarm screen to a person who does not know the machine | Restarts it with the screen alone |  |  |  |  |
| D5 | Pull the HMI network cable while jogging | Jog stops |  |  |  |  |
| D6 | Reject and no-read parts | Go to reject, right result in the database |  |  |  |  |
| D7 | Trace one serial number | All events of that part found |  |  |  |  |
| D8 | Power off while running, power on | ABORTED, no movement, no part lost or counted twice |  |  |  |  |

Evidence: E1 `twincat/check_cycle.ps1`, 2026-12-24. E2 `twincat/check_faults.ps1`, 2026-12-23, "7 of 7". E3 the same script on the
rebuilt project, 2026-12-24, "7 of 7". The outputs were read on screen and are not saved in the project: save them next time.

Accepted by: ____________  Date: ____________
