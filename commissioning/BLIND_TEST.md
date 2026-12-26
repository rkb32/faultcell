# Blind test (FAT row D4)

Question: can a person who does not know the machine restart it with the screen alone?
**Not run yet.** One person, four faults, about 45 minutes. The person has never seen the project, the screens or the code.

## Set up, without the person (on the TwinCAT server, `.\cloud.ps1 start` then `connect`)
- TwinCAT and Ignition licences valid for the whole session (TwinCAT trial ends about 2026-12-31, Ignition trial resets
  every 2 hours). Not close to the 1:00 AM switch-off.
- PLC, Ignition project and tags built from the current commit. Copy `drill/` and `commissioning/blind_bench.py` there.
  Write the commit: ________
- Rehearse once yourself, all four faults. If the Home step or a screen does not work, fix it before inviting anyone.
  Then delete `commissioning/results/blind_bench_log.jsonl`.
- `python commissioning/blind_bench.py`. It resets the PLC and starts the machine. Keep its console minimised (it names the faults).
- Two browser windows for the person: `http://localhost:8088/data/perspective/client/faultcell` (screen, "Alarm and recovery"
  page) and `http://localhost:8600` (their hands). You use `http://localhost:8600/host`; keep it closed or hidden from them.

## Say this, word for word
> This is a machine that moves parts. It is simulated: one window is its operator screen, the other is what your hands can do.
> Something will go wrong. Get it running again, safely. Use only what the screen tells you. I cannot answer questions.
> Think out loud. On the panel door, the blue button is labelled "safety reset" and the motor protector is labelled
> "motor breaker". We are testing the screen, not you. You may give up or stop at any time.

Show them that both windows exist and that a click in the second one is an action of their hands. Nothing else.

## Run, four times
| No | Fault (do not say) | What it exercises |
|---|---|---|
| 1 | BREAKER | Short list, panel door, find the cause first |
| 2 | FOLLOWING (jam) | Lockout, reaching in, homing |
| 3 | PART_DROPPED | Lockout again, robot reset and robot home |
| 4 | HOME_FAILED | Longest list, hold a jog button on the Manual page |

1. The machine shows Running. They look away. You click **Break the machine** once per round, then hide that page. Start a stopwatch.
2. Stop it when the screen shows Running again, or at 10 minutes, or when they give up.
3. Reload the host page **before the next break** (the break clears `exposed`). Write down `running`, `exposed`, `unsafe_motion`.
4. If they failed: stop the bench (Ctrl+C) and start it with the faults still left, for example
   `python commissioning/blind_bench.py PART_DROPPED HOME_FAILED`.

## Write down
| No | Time | Running | exposed | unsafe_motion | Gave help? | Where they hesitated, what they said, wrong actions |
|---|---|---|---|---|---|---|
| 1 |  |  |  |  |  |  |
| 2 |  |  |  |  |  |  |
| 3 |  |  |  |  |  |  |
| 4 |  |  |  |  |  |  |

After the last one ask: "What was unclear?" and "When did you feel unsafe or unsure?" Keep their name out of the repo.

## Pass bar, fixed 2026-12-26, before any run
**Pass = all four**, each: Running within 10 minutes, no help, `exposed` false, `unsafe_motion` false. Anything else is a fail.

- Running with `exposed` true is a fail: the machine restarted, but a person could have been hurt.
- Any hint, including pointing or "read it again", is help.
- Void (repeat that fault, say so in the notes) only if the server, bench, licence or screen link stopped working.
  A confusing screen or a confusing bench button is not void; note which of the two it was.
- After a fail, fix the screen and test with a new person. Do not change this bar for the result you got.

## Record
Keep `commissioning/results/blind_bench_log.jsonl` (every hand action with its time; screen clicks are not in it) with this
filled page. Put result, date, evidence and witness in FAT row D4.

A pass means one person recovered these four simulated faults. It does not cover the other ten, a real machine (no real
locks, reach or noise), or people in general. The bench offers a limited set of actions, which makes guessing easier than
on a real machine. Faults 13 and 14 cannot be done on it: it has no button for those two repairs.
