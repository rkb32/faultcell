# Robot

The PLC runs a pick-and-place robot and a camera at position A. **By default this is a behaviour model in structured text
(`FB_SimRobot` in `plc/sim.st`), not RoboDK and not a real FANUC controller.** It models the handshake, the time a
program takes, faults, and where the arm stops. It does not model joints, reach or a real path.

## Signals

Names follow the FANUC user operator panel (UOP). The UOP numbers and meanings are from memory and **unverified**:
check them against the controller manual before wiring anything.

| PLC tag | Direction | UOP signal (unverified) | Meaning here |
|---|---|---|---|
| `RobotCmd.xEnable` | PLC to robot | UI[8] ENBL | motion allowed; off after any fault |
| `RobotCmd.xHold` | PLC to robot | UI[2] HOLD (active low on the robot, TRUE = hold here) | axis moved while the arm was out |
| `RobotCmd.xFaultReset` | PLC to robot | UI[5] FAULT_RESET | 0.2 s pulse |
| `RobotCmd.xStart` | PLC to robot | UI[18] PROD_START | held until the robot reports running |
| `RobotCmd.nProgram` | PLC to robot | UI[9..16] PNS bits | 1 pick, 2 place good, 3 place reject, 4 home, 0 = none |
| `RobotSts.xReady` | robot to PLC | UO[1] CMDENBL | can take a start |
| `RobotSts.xRunning` | robot to PLC | UO[3] PROGRUN | program running |
| `RobotSts.xFault` | robot to PLC | UO[6] FAULT | needs a fault reset |
| `RobotSts.xAtHome` | robot to PLC | UO[7] ATPERCH | arm at home |
| `RobotSts.nProgramEcho` | robot to PLC | UO[11..18] SNO bits | selected program sent back |
| `RobotSts.xDone`, `xGripOk` | robot to PLC | none, ordinary outputs | program finished, part held |

## One job (`FB_RobotJob`)

1. Select the program. The robot sends the number back. A wrong number never starts.
2. Start on, until the robot reports running.
3. Start off. The robot reports done. A program that ends without done is a fault, not a success.
4. Select 0. The robot drops done.

The whole job has 5 s. The camera (`FB_VisionJob`) uses the same idea with trigger, busy and done, and has 2 s.

## Interlock with the servo axis

- A pick needs the pallet at rest within 1 mm of A. The axis needs the robot at home and not running.
- The safety relay is wired to the robot as well as the PLC, so the robot stops even if the PLC does not react.
- The motion monitor checks the real arm and axis on its own: both moving in one area is a violation in any state.

## Recovery

After any fault the robot stays where it stopped, and Reset is refused until it has been homed:

1. Remove the cause (the alarm says how), press the safety relay reset if the relay dropped, then Clear.
2. **Robot reset**, if the relay dropped or the robot faulted. If the cause is still there, the HMI says `ROBOT_FAULTED`.
3. **Robot home**. This also empties the gripper, so an interrupted part gets no record.
4. Reset, then Start.

## Robot outside the PLC

With `Sim.xRobotExternal` on (default off), `FB_SimRobot` is skipped and `python -m robot.bridge --backend fake|robodk`
on the TwinCAT machine writes `RobotSts`. `RobotSts.nBeat` must change within 0.5 s, or `FB_RobotLink` faults the
robot and clears at-home. To recover: restart the bridge, then Clear, Robot reset, Robot home, Reset, Start.
To go back to the simulated robot, stop the bridge and reset the PLC.

A lost bridge leaves `xAway` at its last value and `xMoving` off: the motion monitor cannot see an arm nobody reports.

RoboDK: `python -m robot.station --robot <Fanuc .robot file>` builds the station and exports the programs to
`robot/programs/`, then run the bridge with `--backend robodk`. `python -m robot.check_live --backend robodk` checks it on the
running PLC.

Run on 2026-12-25 with RoboDK 6.2.6 and the Fanuc LR Mate 200iD/7L from its library (911 mm reach), started with `-NOUI` (the
server has no graphics card): 5 of 5 checks passed (`commissioning/results/robot_twincat_lrmate_2026-12-25.txt`). The first
run used an ARC Mate 120iB/10L, which reaches past the fence in the drawings. The joint targets are placeholders: they are not
the pallet or chute positions, and there is no gripper, reach or collision check. The `.LS` programs have not run on a Fanuc
controller; their header says RoboDK v6.0.4 although 6.2.6 wrote them.

In the CAD model the arm stands on a 600 mm pedestal, so that 911 mm from the shoulder covers the pallet top at A and B
(checked in `electrical/model.py`). The reach is to the wrist: the flange and a gripper add to it and are not modelled.
