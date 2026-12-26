# Factory acceptance test

Rule: a step has a result only with a date and evidence. Empty means not tested.
The results below are from the run of 2026-12-25 on TwinCAT 3.1 (usermode runtime, simulated axis, sensors, robot and camera).
They were run by script without a witness. The robot in these tests is a model inside the PLC, not a robot or a robot
program. Repeat them after every software change.

`python commissioning/fat.py --repeat 10` on the TwinCAT machine runs A4, B1 to B10, C1 to C16, D1, D6 and D7 and writes the
evidence to `results/fat.jsonl`, one line per row. It does not fill in this table: copy a result only where `pass` is true or
false. A4 stays blank on the TwinCAT machine: run it in Linux or WSL with `python3 commissioning/fat.py --only A4`.
A1 to A3, D2 to D5 and D8 need hardware or a person.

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
| B1 | Power up | ABORTED, no movement | ABORTED, speed 0 (PLC cold reset, not a power cycle) | 2026-12-25 | E4 |  |
| B2 | Press Clear before the safety relay reset | Refused with "safety not reset" | Refused: ABORTED, speed 0, code 1 (SAFETY_NOT_RESET) | 2026-12-25 | E4 |  |
| B3 | Press the relay reset button, then Clear | STOPPED, no movement | STOPPED, speed 0 | 2026-12-25 | E4 |  |
| B4 | Press Reset before homing | Refused with "not homed" | Refused: STOPPED, speed 0, code 3 (NOT_HOMED) | 2026-12-25 | E4 |  |
| B5 | Press Home | Moves to the switch, position 0 | Homed True, position 0.0 mm | 2026-12-25 | E4 |  |
| B6 | Press Reset | IDLE, no movement | IDLE, speed 0 (after robot reset and robot home) | 2026-12-25 | E4 |  |
| B7 | Press Start | Moves between 100 and 950 mm | 4 moves in 12.9 s between 100.0 and 950.0 mm | 2026-12-25 | E4 |  |
| B8 | Press Stop while moving | Controlled stop, STOPPED | Stop at -246.37 mm/s: STOPPED, speed 0, drive power kept while slowing | 2026-12-25 | E4 |  |
| B9 | Hold a jog button into an active limit | Refused | xLimitPos active, xJogPos held 1 s: ABORTED, speed 0, code 5 (JOG_INTO_LIMIT) | 2026-12-25 | E4 |  |
| B10 | Hold relay reset for more than 3 s | "Reset button stuck", lamp off | **FAILED** in the full run: stuck bit False, lamp on after 3.5 s (HMI text not read). Passed 3 of 3 run alone (see below) | 2026-12-25 | E4 |  |

## C. Faults: cause it while running, follow only the steps on the alarm, then Reset and Start
Expect for every row: right alarm first, machine stops, restarts by its own steps, no movement before Start.

| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| C1 | E-stop pressed | Alarm 1, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C2 | Gate opened | Alarm 2, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C3 | Motor breaker tripped | Alarm 3, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C4 | Pallet jammed | Alarm 4, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C5 | Encoder slip into the limit | Alarm 5, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C6 | Home switch broken | Alarm 6, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C7 | Safety relay drops by itself | Alarm 7, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C8 | Robot fault | Alarm 8, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C9 | Robot stalls in its program | Alarm 9, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C10 | Robot drops the part | Alarm 10, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C11 | Camera dead | Alarm 11, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C12 | Three unreadable labels in a row | Alarm 12, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C13 | Following error while running without a jam | Below the 10 mm alarm limit | Worst 1.95 mm | 2026-12-25 | E4 |  |
| C14 | Repeat C1 to C12 and C15 ten times | Same result every time | 130 of 130 runs as expected | 2026-12-25 | E4 |  |
| C15 | Robot at-home signal lost | Alarm 13, see above | As expected, 10 run(s) | 2026-12-25 | E4 |  |
| C16 | Servo drive does not respond | Alarm 14, see above |  |  |  |  |

## D. Interlocks, HMI and data
| No | Do | Expect | Actual | Date | Evidence | Witness |
|---|---|---|---|---|---|---|
| D1 | Command an axis move while the robot is in the pallet area | Axis stays, robot finishes | Home command during robot motion: code 7 (ROBOT_NOT_HOME), axis travel 0.0 mm, robot finished | 2026-12-25 | E4 |  |
| D2 | Break one safety channel at a time | Relay drops, cannot be reset until both are healthy |  |  |  |  |
| D3 | Tape down the relay reset button, then close the gate | Relay stays off |  |  |  |  |
| D4 | Give the alarm screen to a person who does not know the machine | Restarts it with the screen alone |  |  |  |  |
| D5 | Pull the HMI network cable while jogging | Jog stops |  |  |  |  |
| D6 | Reject and no-read parts | Go to reject, right result in the database | Reject program used: True; database {'nGood': 2, 'nReject': 1, 'nNoRead': 1}, PLC {'nGood': 2, 'nReject': 1, 'nNoRead': 1} | 2026-12-25 | E4 |  |
| D7 | Trace one serial number | All events of that part found | FC-001-0000004: 1 fault, 8 of 8 recovery steps, 1 made record (part not put on the test station) | 2026-12-25 | E4 |  |
| D8 | Power off while running, power on | ABORTED, no movement, no part lost or counted twice |  |  |  |  |

Evidence: E4 `commissioning/fat.py --repeat 10` on TwinCAT, 2026-12-25, saved in `results/fat.jsonl`: 27 rows passed, 1 failed, 9 blank.
B10 failed in that run. Run alone it passed 3 of 3 (`results/fat_b10.jsonl`). The program counts time in PLC cycles, and a timing
probe showed this usermode runtime sometimes running slow (the 3 s timer took up to 3.4 s of clock time), close to the 3.5 s
the test waits. That this caused the failure is an inference. It also means every timeout in the program can run late here.
Before this run the same day, a jam in the last 2 mm of a move raised no alarm. It was fixed (`drill/test_late_jam.py`), and
`results/tc_silent.jsonl` shows 15 of 15 late-jam and lost at-home signal cases passing on TwinCAT.
A4 is blank because it cannot be measured on the TwinCAT machine.

Accepted by: ____________  Date: ____________
