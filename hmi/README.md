# Operator screens (Ignition 8.3 Perspective)

`build.py` writes all of this from `plc/types.st`, `ladder/panel.rungs` and `alarms.json`:

| File | Content |
|---|---|
| `tags.json` | one tag per published PLC field, one alarm per fault, the recovery steps inside each alarm |
| `project/` | the Perspective project: Overview, Alarm and recovery, Diagnostics, Production, Manual |
| `preview.html` | the same screens drawn in a browser, with made-up values. Not Ignition |

    python hmi/build.py        # after any change to the PLC types or alarms.json
    python hmi/check.py        # prints every mismatch
    python -m pytest hmi       # includes planted errors that check.py must find

## Import
1. Gateway: add an OPC UA connection named `TwinCAT`. TwinCAT's server advertises the computer name, so the endpoint
   URL must be `opc.tcp://<computer name>:4840`, not `localhost`.
2. Copy `project/` to `data/projects/faultcell` on the gateway and rescan projects.
3. Import `tags.json` into the `default` provider. The node ids (`ns=4;s=GVL.Hmi.nState`) read correctly from TwinCAT.

## How it works
- **One source for the steps.** The alarm stores step codes. The screen reads them from the alarm and turns each code into
  text. No step text is typed into a screen.
- **Live value beside each step.** It shows what the signal says now, never "done": when a jam starts the gate is already
  closed, although the operator still has to open and close it.
- **The fault stays visible after Clear.** Clear empties `nFirstOut` while steps such as Home are still open, so the tag
  `Recovery/nFault` keeps the fault until the machine runs again.
- **Buttons are gated by machine state only.** If the PLC refuses a command for another reason, the screen shows that reason.
- **Read only.** Every tag is read only except the command and jog bits. That is enforced in Ignition, not in the PLC: over
  OPC UA the whole `Hmi` struct is writable.

## Recovery time
`Hmi/nFirstOut` alarms end at Clear, before homing and restart. So `Recovery/nFault` has its own low alarm per fault,
which stays active until the machine runs again. Active-to-clear in the alarm journal is the recovery time.
1. Gateway: Services > Alarming > Journals > Create Alarm Journal, type **Internal**, name `faultcell`, minimum priority
   Low. Turn data pruning on so it cannot fill the disk. Only events after this are stored.
2. Designer script console: `for r in faultcell.recovery_times(): print(r)` (last 8 hours; `recovery_times(24)` for more).

The same fault again before the machine ran is one recovery. Run against the journal on 2026-12-25: all 12 faults recorded (fault 13 did not exist yet). Compared with the C++ log, 10 agree within 1 s; OVERTRAVEL
differs by 1.8 s and VISION_TIMEOUT by 1.1 s (likely the tag rate, not checked).

## Alarm priorities
<!-- priorities -->
| ID | Alarm | Priority | Why |
|---|---|---|---|
| 1 | E-stop pressed | Medium | Pressed by a person on purpose; the machine is stopped |
| 2 | Guard gate open | Low | Often opened on purpose; the machine is stopped |
| 3 | Motor breaker tripped | High | Possible short circuit or overload; resetting without finding the cause can do damage |
| 4 | Following error: axis blocked | Medium | Something blocks the pallet; the drive is already off |
| 5 | Overtravel limit hit | High | Position was lost: the machine moved further than it knew |
| 6 | Homing failed | Medium | The machine cannot find its zero; it stays stopped |
| 7 | Safety relay dropped | High | The safety circuit dropped although E-stop and gate are fine: possible fault in the safety circuit |
| 8 | Robot fault | High | The robot may have hit something |
| 9 | Robot did not finish its program | Medium | The robot stopped partway, possibly over the pallet |
| 10 | Robot lost the part | Medium | A loose part is lying in the machine |
| 11 | Camera does not answer | Low | Production waits; no danger and no damage |
| 12 | Three labels in a row not readable | Low | Production waits; labels or lens need attention |
| 13 | Robot not at home, axis waiting | Medium | The robot may be over the pallet; the axis is held |
| 14 | Servo drive not responding | Medium | The drive does not do what it is told; the machine is stopped |
| - | Unexpected motion | Critical | The machine moved when it should not have. Do not run it. Call maintenance |
<!-- end -->

## Jog
The jog bit is only obeyed while `Hmi.nJogBeat` keeps counting (stops after 0.5 s without it), one press is limited to
5 s, and the safety relay dropping cancels it. A press must be new after the relay is reset.
**Limit:** the beat is sent by a script on the gateway, so it covers a lost gateway-to-PLC link but not a lost browser.
A lost browser is bounded by the 5 s limit (about 250 mm). A real machine needs a wired enabling switch.

## Run so far
In Ignition 8.3.11 the Overview screen showed live values from TwinCAT, including a gate fault.
On 2026-12-24 all 12 faults were recovered from the Recovery screen with `drill/screen_drill.py` (screen buttons clicked in a
browser), and Overview, Diagnostics and Production showed live values. The Stop button and the far-end jog were checked in a later run.
On 2026-12-26 all 14 faults and both Stop cases passed the same way, and an alarm on an axis that had lost its position
listed Home and recovered (`commissioning/home_step.py`).
