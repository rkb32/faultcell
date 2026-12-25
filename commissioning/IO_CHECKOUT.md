# I/O checkout

Made by `io_sheet.py` from `plc/types.st` and `ladder/panel.rungs`. Do not edit the signal columns by hand.
Motion power off, robot in teach mode, camera offline. Terminal numbers come from the electrical package. Nothing on this sheet has been tested on hardware.

## Field inputs (TRUE = healthy, a broken wire must read as a fault)

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 1 | `Di.xEStopOk` | Field, PLC | Press every e-stop in turn, release it, lift one wire | FALSE while pressed and with the wire off |  |  |  |
| 2 | `Di.xGateClosed` | Field, PLC | Open the gate, close it, lift one wire | FALSE while open and with the wire off |  |  |  |
| 3 | `Di.xRelayOn` | Field, PLC | With e-stop and gate healthy, press and hold reset, then release | TRUE only after the button is released |  |  |  |
| 4 | `Di.xBreakerOk` | Field, PLC | Switch the drive breaker off and on | FALSE while off |  |  |  |
| 5 | `Di.xLimitPosOk` | Field, PLC | Drive off: operate the positive limit by hand, lift one wire | FALSE while operated and with the wire off |  |  |  |
| 6 | `Di.xLimitNegOk` | Field, PLC | Drive off: operate the negative limit by hand, lift one wire | FALSE while operated and with the wire off |  |  |  |
| 7 | `Di.xHomeSwitch` | Field, PLC | Drive off: operate the home switch by hand | TRUE only while operated |  |  |  |
| 8 | `Di.xResetBtn` | Field, PLC | Press and release the safety reset button | TRUE only while pressed |  |  |  |

## Panel outputs (from the ladder block)

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 9 | `xResetLamp` | PLC, reset lamp | Force on, then off | Only this one switches |  |  |  |
| 10 | `xHorn` | PLC, horn | Force on, then off | Only this one switches |  |  |  |
| 11 | `xRed` | PLC, red light | Force on, then off | Only this one switches |  |  |  |
| 12 | `xAmber` | PLC, amber light | Force on, then off | Only this one switches |  |  |  |
| 13 | `xGreen` | PLC, green light | Force on, then off | Only this one switches |  |  |  |

## PLC to Robot

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 14 | `RobotCmd.xEnable` ENBL | PLC, Robot | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 15 | `RobotCmd.xHold` HOLD, here TRUE = hold | PLC, Robot | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 16 | `RobotCmd.xFaultReset` FAULT RESET | PLC, Robot | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 17 | `RobotCmd.xStart` START / PROD_START | PLC, Robot | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 18 | `RobotCmd.nProgram` program select, 0 = none and also acknowledges done | PLC, Robot | Send 1, 4, 0 | Same number arrives |  |  |  |

## Robot to PLC

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 19 | `RobotSts.xReady` CMDENBL | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 20 | `RobotSts.xRunning` PROGRUN | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 21 | `RobotSts.xFault` FAULT | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 22 | `RobotSts.xAtHome` ATPERCH | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 23 | `RobotSts.xDone` set by the robot program, not a UOP signal | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 24 | `RobotSts.xGripOk` gripper sensor: part held | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 25 | `RobotSts.xMoving` the arm is moving, read by the motion monitor | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 26 | `RobotSts.xAway` the arm is away from home, read by the motion monitor | Robot, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 27 | `RobotSts.nProgramEcho` selected program number sent back | Robot, PLC | Send 1, 4, 0 | Same number arrives |  |  |  |
| 28 | `RobotSts.nBeat` an external robot adds 1 with every status it writes | Robot, PLC | Send 1, 4, 0 | Same number arrives |  |  |  |

## PLC to Camera

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 29 | `VisionCmd.xTrigger` | PLC, Camera | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 30 | `VisionCmd.nJob` | PLC, Camera | Send 1, 4, 0 | Same number arrives |  |  |  |
| 31 | `VisionCmd.nRequest` goes up by one for every picture asked for | PLC, Camera | Send 1, 4, 0 | Same number arrives |  |  |  |

## Camera to PLC

| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |
|---|---|---|---|---|---|---|---|
| 32 | `VisionSts.xReady` | Camera, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 33 | `VisionSts.xBusy` | Camera, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 34 | `VisionSts.xDone` | Camera, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 35 | `VisionSts.xPass` | Camera, PLC | Set, then clear | Follows both ways, nothing else changes |  |  |  |
| 36 | `VisionSts.nCode` 0 = no read | Camera, PLC | Send 1, 4, 0 | Same number arrives |  |  |  |
| 37 | `VisionSts.rX` mm | Camera, PLC | Send -12.5, then 0 | Same value and unit |  |  |  |
| 38 | `VisionSts.rY` | Camera, PLC | Send -12.5, then 0 | Same value and unit |  |  |  |
| 39 | `VisionSts.rAngle` deg | Camera, PLC | Send -12.5, then 0 | Same value and unit |  |  |  |
| 40 | `VisionSts.nError` | Camera, PLC | Send 1, 4, 0 | Same number arrives |  |  |  |
| 41 | `VisionSts.nRequest` the request this result answers | Camera, PLC | Send 1, 4, 0 | Same number arrives |  |  |  |

Tested by: ____________  Checked by: ____________  Date: ____________
