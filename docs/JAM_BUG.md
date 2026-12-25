# The jam the drill missed

**One line:** my acceptance test caught a fault my own drill had missed.

**What happened.** On 2026-12-25 the scripted factory acceptance test on TwinCAT jammed the pallet in ten runs at five
different delays. In one run the jam landed in the last 2 mm of a move. No alarm appeared: the machine stayed in EXECUTE, standing
still, with nothing for the operator to act on.

**Why.** A jam was detected only by following error: commanded position minus measured position above 10 mm. That close to
the target the difference can never reach 10 mm.

**Why the drill missed it.** It injects each fault at five fixed delays after start. None of them had landed in that last
stretch.

**Fix.** A move that is commanded but stands still short of its target for 2 s now raises the same alarm
(`fbStuckMove` in `plc/control.st`).

**Proof.** `drill/test_late_jam.py` jams 0.5, 2, 5, 9 and 40 mm short of both ends: with the timer disabled 8 of the 10
cases fail, with it all pass.

**What is not proven.** The late jam is tested on the PC build only. The acceptance test was run again on TwinCAT (27 rows
passed, 0 failed, 9 blank), but none of its jams landed just short of a target, so it shows the fix broke nothing, not that
the fix works there. The failing run's evidence file was not kept. The timer covers moves to a position only, and a move held
because the robot is no longer at home stopped with no alarm. That is now fixed in code (alarm 13, `drill/test_home_signal.py`, PC
build) and not yet tested on TwinCAT.
