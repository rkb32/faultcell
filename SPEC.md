# Stages 1 and 2: servo axis, robot, camera and recovery drill

Status of each stage: see README.md. Not a validated safety function.

## Machine
A servo transfer conveyor moves a pallet between 100 mm and 950 mm inside a guarded area.
Travel limits are at -30 mm and 1000 mm, the home switch at 0 mm.
At 100 mm (A) a camera checks the part, and a robot picks it and puts it in the good or the reject chute.

One part: MOVE_A, INSPECT, PICK, PLACE, MOVE_B. The axis moves only in the MOVE steps, the robot only in PICK and PLACE.
Signals, handshake and interlock: `robot/README.md`. Every finished part gets one record (`Part`).

States (PackML subset): ABORTING, ABORTED, CLEARING, STOPPED, RESETTING, IDLE, EXECUTE, STOPPING.

| Command | Accepted in | Needs |
|---|---|---|
| Clear | ABORTED | safety relay on, no fault condition still present |
| Home | STOPPED | safety relay on, robot at home |
| Robot reset | STOPPED | safety relay on |
| Robot home | STOPPED | robot not faulted, axis at rest |
| Reset | STOPPED | axis homed, robot not faulted, robot homed since the last fault |
| Start | IDLE | nothing else |
| Jog | ABORTED or STOPPED | safety relay on, robot at home, only away from an active limit |

A refused command gives a reason code. The PLC never resets the safety relay: that is a physical button.

## Faults
| ID | Fault | Homing lost |
|---|---|---|
| 1 | E-stop pressed | no |
| 2 | Guard gate open | no |
| 3 | Motor breaker tripped | no |
| 4 | Following error (jam) | yes |
| 5 | Overtravel limit hit | yes |
| 6 | Homing failed | yes |
| 7 | Safety relay dropped with E-stop and gate healthy | no |
| 8 | Robot fault while the safety relay is on | no |
| 9 | Robot job not finished in 5 s, or ended without done | no |
| 10 | Robot lost the part | no |
| 11 | Camera gave no answer in 2 s | no |
| 12 | Three labels in a row not readable | no |
| 13 | Robot not at home for 2 s while an axis move waits for it, or at-home lost for 0.2 s during homing | yes |
| 14 | Drive not enabled 1 s after being told to, enable lost 3 times with under 10 s between drops, or axis not at rest 5 s after Stop or a fault; power is cut | yes |

Every fault stops the robot too, and it must be homed again. A robot fault caused by the relay is not a new alarm.

The first fault is latched and stays on screen until Clear succeeds.

## Drill
1. Run the machine, inject a fault at one of five moments (three in an axis move, robot picking, robot placing),
   and read the alarm the PLC raised.
2. Do only the steps stored with that alarm, then Reset and Start.
3. Pass = runs two more full moves with no fault, and no motion was latched outside an allowed state.
4. Repeat with each step left out, and with each neighbouring pair swapped.

Results: OK, GAP (steps do not restart the machine), UNSAFE (motion when not allowed), NO_ALARM, EXPOSED (power on with a
person inside the fence, or hands in the machine without the personal lock on the gate). The PLC cannot see people, so
only the instructions prevent EXPOSED. The simulation tracks the person; a real cell has no such signal.
A step the machine does not need is listed separately. Inspection steps are expected there.

## Pass bar, set before the first run
- Correct instructions: every fault OK at every moment, no false alarm.
- Every required step left out is caught.
- Planted PLC defects that cause unexpected motion are reported UNSAFE.
- Same result in 10 runs.

## Known limits
- Steps come from `alarms.json`, the same text the Ignition Recovery page is built from.
- On the PC the axis is a simple model. On TwinCAT, TwinCAT NC moves a simulated axis. The code is structured text; the ladder part is built in TwinCAT.
- The robot and camera are behaviour models. A part interrupted by a fault gets no record.
- If the axis is on a limit while the arm is out, jog is refused: a person has to move the robot with its own pendant.
- The drill proves instructions are enough for the simulated causes. One alarm can have other causes.
