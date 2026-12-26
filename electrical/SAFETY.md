# Safety package

**Design exercise. Not validated, not a certified safety function, not for use on a real machine.**
A qualified person must repeat the risk assessment on the real machine and fill in the checklist at the end.
Drawings: `out/drawings.pdf`, sheet 3. "UNVERIFIED" = from memory or a secondary source, check the standard itself.

## Limits of the machine
Automatic pallet transfer by a horizontal servo axis (100 to 950 mm, 400 mm/s) with one robot, inside a 2.6 x 2.2 m fence with
one gate. People enter only to clear jams and for service. No gravity load on the axis.

## Risk assessment
S = severity, F = exposure, P = avoidance. PLr from the ISO 13849-1 risk graph: S2 F1 P1 = c, S2 F1 P2 = d, S2 F2 P1 = d, S2 F2 P2 = e
(only S2 F2 P1 = d was confirmed in a secondary source, the rest is UNVERIFIED).

| # | Hazard | S | F | P | PLr | Reasoning | Measure |
|---|---|---|---|---|---|---|---|
| H1 | Crushing between moving pallet and frame | S2 | F1 | P2 | d | Can break bones; entry is rare and short; 400 mm/s is too fast to avoid reliably | Fence, gate interlock, safe torque off |
| H2 | Robot strikes or traps a person | S2 | F1 | P2 | d | As H1, and the path is hard to predict | Fence, gate interlock to the robot's two stop inputs |
| H3 | Machine starts while someone is inside | S2 | F1 | P2 | d | The person does not expect it | Safe torque off, reset outside the fence, reset does not start the machine |
| H4 | Person reaches the hazard before it has stopped | S2 | F1 | P2 | d | Depends on stopping time and distance | **Open, see below** |
| H5 | Part falls from the gripper when power is lost | S2 | F1 | P1 | c | Falls straight down, area is fenced | Gripper that holds without power. Robot side, not in this panel |
| H6 | Electric shock, 480 V | - | - | - | - | Not a control function | Door-interlocked lockable breaker, earth wires, warning label |
| H7 | Live robot circuit with the panel off | - | - | - | - | Two sources feed this panel | Orange wires, door label, lock out both sources |
| H8 | Charge left in the drive after switch-off | - | - | - | - | Drive capacitors | Wait the time given in the drive manual, then measure |

If people enter often or stay long, F becomes F2 and H1 to H4 rise to PL e. That would need a redesign (category 4).

## Safety functions
| # | Function | Trigger | Reaction | PLr |
|---|---|---|---|---|
| SF1 | Gate interlock | GS1 opens | STO on both drive channels, both robot stop inputs open | d |
| SF2 | Emergency stop | ES1 pressed | Same as SF1. Extra measure, does not replace the guard | d (a maker's guide to ISO 13850 gives c as the minimum) |
| SF3 | Monitored manual reset | PB1 pressed and released, K1 and K2 both off | Allows the outputs again. Never starts motion | must not lower SF1 or SF2 |
| SF4 | No unexpected start | Relay not reset | STO stays off whatever the PLC or drive command says | d |

Stop category is 0: torque goes at once and the axis coasts. The controlled stop in `plc/control.st` cannot act once STO has opened.
If the coasting distance is too long, use a relay with delayed outputs (stop category 1) and measure again.

## Circuit: argued as category 3
- **Two channels.** Separate contacts in ES1 and GS1, separate relay inputs, K1 for channel A, K2 for channel B, separate STO
  and robot inputs. `check_channels` proves they share no contact, terminal or wire except the supply.
- **One fault does not lose the function.** `model.py` simulates the drawn wiring with 27 single faults (contact stuck closed, wire
  shorted to +24 V, robot input shorted), each with e-stop and gate: all 54 cases still stop. List: `out/single_faults.csv`.
- **Faults are found where practical.** A welded K1 or K2 keeps its feedback contact open and blocks reset. Other faults are found
  only if the chosen parts have the feature (marked * in the list): relay test pulses, drive comparing both STO inputs, robot
  comparing both stop inputs.
- **Why not category 4.** Several undetected faults can add up. With K1 and K2 both welded the stop fails (tested).
- **Why e-stop and gate have separate inputs.** In series, one device can hide a fault in the other. A trade article on
  ISO/TR 24119 says this can push diagnostic coverage below 60%.
- **Not done:** the PL calculation. It needs B10d, MTTFd, diagnostic coverage and common-cause points for real products.

## What the PLC does
It only monitors: `Di.xEStopOk`, `Di.xGateClosed`, `Di.xRelayOn`. It cannot hold STO on and cannot reset the relay.
`Robot.xFault` is TRUE on a fault, so a broken wire hides it. The PLC must also treat `Robot.xReady` = FALSE as not ready.

## Open points, with the fix
1. **Gate distance.** In the CAD model the gate is 189 mm from the reach of the arm (LR Mate 200iD/7L, 911 mm to the wrist; the
   flange and gripper add to that and are not modelled), and 400 mm from the edge of the pallet at B. At 1600 mm/s walking speed
   (ISO 13855, UNVERIFIED) that is 0.12 s and 0.25 s, less than most robots need to stop. Fix: guard locking released at standstill, or a larger fence.
2. **Someone inside with the gate shut.** The gate switch cannot see a person. Today only the recovery instructions cover
   this: check the area before every safety reset, personal lock on the open gate before reaching in. The drill checks
   that leaving either out is noticed. The gate lock is not energy lockout (OSHA 1910.147); the site procedure decides when
   that is needed. Fix: reset button placed with a full view of the
   cell, padlock hole on the gate, inside release; an area scanner if any corner is hidden.
3. **Robot stop inputs.** Confirm voltage, test pulses and discrepancy time with the robot controller manual.

## Validation checklist (empty on purpose)
| # | Check | Expected | Result | Name | Date |
|---|---|---|---|---|---|
| 1 | Wiring matches sheet 3, every wire number | No difference | | | |
| 2 | Press ES1 while the axis moves | STO1 and STO2 off, robot stops | | | |
| 3 | Open the gate while the axis moves | Same as 2 | | | |
| 4 | Stopping time and distance, full load and speed, 10 runs | Below the value from open point 1 | | | |
| 5 | Release ES1 or shut the gate, no reset | Outputs stay off | | | |
| 6 | Hold PB1 down, or tie it down | No reset until released | | | |
| 7 | Reset | No motion until Reset and Start on the operator panel | | | |
| 8 | Lift one wire: ES1 11, 21, GS1 11, 21 in turn | Stops, reset blocked | | | |
| 9 | Short X2:2 to X2:4, then X2:6 to X2:8 | Relay trips or blocks reset | | | |
| 10 | Lift the feedback wire at K1:22, then K2:22 | Reset blocked | | | |
| 11 | Lift STO1 only, then STO2 only | Drive has no torque and reports a fault | | | |
| 12 | Open one robot stop input only | Robot stops and reports a fault | | | |
| 13 | Main breaker off | Only orange wires live, label present | | | |
| 14 | Lock out panel and robot, try to start | No motion | | | |
| 15 | Earth continuity and insulation tests | Per the standard used | | | |
| 16 | PL calculation with real product data | PL d or higher for SF1, SF2, SF4 | | | |

## Standards to check
ISO 12100, ISO 13849-1 and -2, ISO 13850, ISO 13855, ISO 14119 with ISO/TR 24119, IEC 61800-5-2 (STO), ANSI/A3 R15.06, NFPA 79,
OSHA 1910.147 and 1910.212. None of them was read for this package.
