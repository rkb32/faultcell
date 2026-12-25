# faultcell

A simulated servo transfer cell, with a **recovery drill** that tests the alarm instructions themselves.
It breaks the machine, does only what the alarm says, and checks that the machine restarts without unexpected motion.

The control code runs two ways: on a PC with a test compiler, and in TwinCAT 3.1 (build 4026, usermode runtime),
where TwinCAT NC generates every move.

| Checked | Result | Where |
|---|---|---|
| Recovery drill: 920 runs, each step left out and swapped | every correct list recovers; skipping a protective step is caught | PC only |
| Recovery drill: all 184 variants in 401 runs, then each correct list 10 more times | same result, alarm and reason as the PC in every run; 120 of 120 repeats recover | TwinCAT, simulated axis |
| Planted defect (machine restarts by itself after Clear) | reported UNSAFE | TwinCAT |
| Camera picture to PLC part record, including the pass limits and a stopped camera link | 13 parts recorded correctly; stopped link raises VISION_TIMEOUT | TwinCAT |
| Each of the 12 faults recovered using only the Ignition screens: steps read from the Recovery page, screen buttons clicked in a browser, hands-on steps done on the simulated hardware | 12 of 12 after one screen bug was fixed (the jog button moved only briefly when held) | Ignition 8.3 + TwinCAT |
| Part and fault records written from a live run, then compared with the PLC's counters | counts match, none missing; recovery time and every step stored for both faults | TwinCAT |
| 12 faults detected, stopped and recovered by following `alarms.json` | 12 of 12, one run each | TwinCAT |
| Ladder block against its text version | 188,800 steps, 0 differences | TwinCAT |
| Ignition screens reading the running PLC over OPC UA | pallet position, part counts and a gate fault seen live | Ignition 8.3 |
| Inspection camera (synthetic pictures) | 0 of 220 bad parts passed, 0 of 150 good rejected | PC only |

Not done: every variant at all five moments on TwinCAT (done on the PC), recovery time in the Ignition alarm journal (the
production database does store it), the
Stop button and the far-end jog on screen, importing the Rockwell file in Studio 5000, a LabVIEW VI, and a blind test
by a person. The screen run was made by a script, not a person. The load (lag, jam, slip) is our own model and does
not feed back into NC. This is not a validated safety function.

| Folder | Content |
|---|---|
| `plc/`, `drill/`, `alarms.json` | control code, the drill, the recovery steps |
| `ladder/`, `rockwell/` | interlock logic as ladder, and an Allen-Bradley version |
| `hmi/` | Ignition Perspective screens and tags, built from the PLC types |
| `vision/`, `robot/` | simulated inspection camera and robot |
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
- `twincat/check_cycle.ps1`: one cycle and a gate fault. `check_faults.ps1`: all 12 faults with recovery (about 2 minutes)
- `plc/nc/nc_axis.st`: the NC axis block, used in place of `FB_SimAxis`
