# faultcell

A simulated servo transfer cell, with a **recovery drill** that tests the alarm instructions themselves.
It breaks the machine, does only what the alarm says, and checks that the machine restarts without unexpected motion.

The control code runs two ways: on a PC with a test compiler, and in TwinCAT 3.1 (build 4026, usermode runtime),
where TwinCAT NC generates every move.

## Example: the pallet jams

The screen shows **Following error: axis blocked** and lists these steps, then Reset and Start:

![The Recovery screen during a jam, Ignition with TwinCAT](hmi/recovery_screen.jpg)

1. Open the guard gate
2. Hang your personal lock on the open gate
3. Remove what blocks the pallet
4. Take your lock off the gate
5. Check that nobody is inside the guarded area
6. Leave the guarded area and close the gate
7. Press and release the safety reset button
8. Press Clear
9. Press Home and wait until the axis is homed
10. Press Robot reset
11. Press Robot home and wait until the robot is at home

The drill follows them on the running control code and the machine restarts. Then it runs the list again with one step
left out, or two swapped. Without step 2 the machine still restarts, so a test of the machine alone would pass. The drill
reports **EXPOSED**: someone reached into the cell without a lock on the gate.

## What has been checked

| Checked | Result | Where |
|---|---|---|
| Recovery drill: 1,080 runs, each step left out and swapped | every correct list recovers; skipping a protective step is caught | PC only |
| Recovery drill on earlier code (13 faults): all 204 variants in 256 runs, then each correct list 10 more times | 255 of 256 match the PC in result, alarm and reason; the other differed once and matched in 6 of 6 reruns (cause not known). 130 of 130 repeats recover | TwinCAT, simulated axis |
| Planted defect (machine restarts by itself after Clear), run on earlier code | reported UNSAFE | TwinCAT |
| Camera picture to PLC part record, including the pass limits and a stopped camera link | 13 parts recorded correctly; stopped link raises VISION_TIMEOUT | TwinCAT |
| Each of the 14 faults recovered using only the Ignition screens (current code): steps read from the Recovery page, screen buttons clicked in a browser, hands-on steps done on the simulated hardware | 14 of 14 (earlier runs found two screen problems, since fixed: a held jog button moved only briefly, and it was greyed out in one homing fault) | Ignition 8.3 + TwinCAT |
| Part and fault records written from a live run, then compared with the PLC's counters | counts match, none missing; recovery time and every step stored for both faults | TwinCAT |
| 13 faults detected, stopped and recovered by following `alarms.json`, ten times each | 130 of 130 | TwinCAT |
| Factory acceptance test run by script (`commissioning/FAT.md`) | 27 rows passed, 1 failed, 9 need hardware or a person. The failure is a 3 s button timer that ran late; it passed 3 of 3 run alone | TwinCAT |
| Stops that once had no alarm: late jams, the robot's at-home signal lost, and a drive that does not respond (`commissioning/tc_silent.py`, current code; includes a flickering drive enable) | 22 of 22 alarm and recover; in one, Reset first says the axis is not homed (the Recovery screen lists Home for this, and recovered it in Ignition) | TwinCAT |
| Fanuc LR Mate 200iD/7L arm in RoboDK doing the robot side of the handshake; fault and lost link | parts made, both recovered; Fanuc `.LS` programs exported | RoboDK 6.2.6 + TwinCAT |
| C++ program timing each fault over ADS | 12 of 12 logged as recovered | TwinCAT |
| Stop button (moving and idle) and jog off a limit, on the screens | passed | Ignition 8.3 + TwinCAT |
| Recovery time in the Ignition alarm journal against the C++ log | all 12 recorded; 10 within 1 s, the other 2 within 1.8 s | Ignition 8.3 + TwinCAT |
| Both ladder blocks against their text versions | 194,200 and 200,200 steps, 0 differences | TwinCAT |
| Ignition screens reading the running PLC over OPC UA | pallet position, part counts and a gate fault seen live | Ignition 8.3 |
| Inspection camera (synthetic pictures) | 0 of 220 bad parts passed, 0 of 150 good rejected | PC only |
| Saved fault log checked by a LabVIEW screen (`labview/`): all rows recovered, then one row changed to `STUCK` | light on, then off | LabVIEW 2026 Q3 Community |

The full TwinCAT drill predates fault 14 and the current form of fault 13. Faults 13 and 14 are also newer than the factory
acceptance, alarm journal, C++ and RoboDK runs in this table.
On TwinCAT they have had the targeted cases in `commissioning/tc_silent.py` and the Ignition screen run above. The C++ and
ladder comparison runs are older still.

Not done: every variant at all five moments on TwinCAT (done on the PC), importing the Rockwell file in Studio 5000,
and a blind test by a person. The screen runs were made by a script, not a person. The robot targets are placeholders,
with no pallet, gripper or collision check, and no real Fanuc controller has run the programs. The load (lag, jam, slip) is
our own model and does not feed back into NC. This is not a validated safety function. Not affiliated with or endorsed by any vendor named here.

![The guarded cell in the CAD model](electrical/out/cad_cell.png)

## Added checks (PC simulation only)

All run on the PC test build, not TwinCAT. None has been tried by an operator or engineer.

| Tool | What it does | Result and limit |
|---|---|---|
| `drill/causes.py` | sets off an alarm from a second cause, then follows its steps | the written steps fix none of six, as expected; with the repair added, five of five recover. It found that alarm 5 homed the axis before the robot and could stick; the step order is fixed (checked on PC only; the TwinCAT and Ignition runs above used the old order). The causes are invented |
| `drill/changes.py` | says which alarms or protective steps a change broke | |
| `drill/suggest.py`, `mcp_server/` | offers step lists that pass the drill, for an engineer to approve | run once with a real model on one alarm: its lists were refused by the safety checks and plain search found the fix. The MCP server was used once by a real client |
| `drill/ai_write.py` | a model writes recovery steps from the PLC code, for 14 alarms and 6 second causes | **failed**: solved 17 of 20; a fixed hand recipe and plain search each solved 19. One run. The recipe was written by someone who had seen the steps |
| `web/llm_match.py` | a model (Claude Haiku) picks the alarm from an operator's own words | **passed**: 64 of 70 right, against 1 of 70 for the word matcher and 35 of 70 for a nearest-example match added after the run; all 10 injury or fire messages caught. The phrases were written by another AI, not by operators. In the web page only with `--ai` |
| `ml/explain.py` | a model (Claude Sonnet) reads the control code with comments and names removed and says which input is blocking an output | 40 of 40 right; a simple dependency trace got 5. The trace is weak: a tool that evaluates the logic would likely also get them all. One program, one scan, no timers. Deviation from the fixed rules: at most 2 questions per target and answer were allowed, but the code capped them per scenario, so 2 of the 40 are extra repeats; without them the score is 38 of 38 |
| `drill/hunt.py` | a model invents test scenarios to catch 12 planted control bugs the quick checks miss | **failed**: caught 0 of 12, as did random and hand-written scenarios, so it cannot rank them. No real bug found. Some planted changes may make no difference |
| `handover/` | a model (Claude Haiku) reads a shift note; code compares it with the fault log and flags contradictions, unreported faults, bypasses and locks left on | **failed** its bar by margin: F1 0.94 against 0.81 for keyword rules (needed +0.15). It flagged every planted bypass and lock, with 7 % false flags against 21 %; one of 60 model calls failed. Notes written by another AI, not operators |
| `drill/auto_recovery.py` | lists screen buttons worth reviewing for automation | passing in simulation does not make a step safe to automate |
| `byo/` | the same drill on a second, small machine (a press) | written by the same author as the runner |
| `web/` | picks the alarm from a description and shows the approved steps; checks a step list for risky order; counts which alarms followed the current one in a log you load | word matching; it can pick wrong or decline. Listens on this computer only |
| `drill/jam_warning.py` | learned early jam warning | no better than a fixed limit |
| `ml/voraus_check.py` | learned motor-current model on real robot data ([voraus-AD](https://github.com/vorausrobotik/voraus-ad-dataset), non-commercial, not included) | **failed**: caught 1 % of added friction and weight faults; a limit by program step caught 15 % |
| `ml/voraus_v2.py` | second look at the same test runs: a temporal network fed commanded motion only, each whole run scored | **failed** again: caught 28-30 % of added friction and weight faults at about 2 % false alarms; a limit by program step and time caught 38 % at 3.8 %. The network predicts normal current best but detects less. Whole-run scoring was chosen after seeing the first failure |
| `ml/alarm_rank.py` | ranks which alarm codes come in the next hour, on real packaging-machine logs ([ALPI](https://data.mendeley.com/datasets/4nhx2x67cd/1), CC BY 4.0, not included) | learned model **failed** its bar: mean average precision 0.671 against 0.661 for counting what followed the last alarm (needed +0.02). Use the counts. Not this cell's alarms |

| Folder | Content |
|---|---|
| `plc/`, `drill/`, `alarms.json` | control code, the drill, the recovery steps |
| `ladder/`, `rockwell/` | interlock logic as ladder, and an Allen-Bradley version |
| `hmi/` | Ignition Perspective screens and tags, built from the PLC types |
| `vision/`, `robot/` | simulated inspection camera, robot bridge and RoboDK station |
| `cpp/` | fault timing logger over ADS |
| `labview/` | pass/fail screen for a saved fault log |
| `byo/`, `web/`, `mcp_server/`, `ml/` | the added checks above |
| `electrical/` | schematics, panel layout, CAD, calculations, safety notes |
| `mes/` | orders, part records, SQL reports |
| `commissioning/` | plan, start-up, I/O checkout, acceptance test, logs |

- `SPEC.md`: machine, states, faults, pass bar, known limits
- `commissioning/results/`: raw TwinCAT drill results (all variants, repeats, planted defect, early trial)
- `plc/control.st`: machine control. `plc/sim.st`: simulated hardware and motion monitor
- `alarms.json`: recovery steps for each alarm
- `drill/drill.py`: the drill. `drill/plc.py`: PLC access

Run in WSL/Linux with [RuSTy](https://github.com/PLC-lang/rusty) 1.0.9 in `~/faultcell-tools/rusty`:

```
bash build.sh
python3 drill/drill.py
python3 -m pytest -q drill/test_drill.py
```

TwinCAT (on the TwinCAT machine, project in `C:\faultcell\tc_v2`; needs a TwinCAT licence or 7-day trial):

- `python twincat/convert.py > twincat/objects.json`: converts `plc/*.st`, which stays the only source
- `twincat/create.ps1 -Activate`: creates and builds the project, links the NC axis and loads it
- `twincat/check_cycle.ps1`: one cycle and a gate fault. `check_faults.ps1`: all 14 faults with recovery (about 2 minutes; not yet run with faults 13 and 14)
- `plc/nc/nc_axis.st`: the NC axis block, used in place of `FB_SimAxis`

Built with AI coding assistance; I set the requirements and reviewed the results. Licence: Apache-2.0 (`LICENSE`).
