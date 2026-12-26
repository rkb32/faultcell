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

**On TwinCAT.** `commissioning/tc_silent.py` jams 0.63 to 6.92 mm short of both targets: every case raised the following-error
alarm about 2 s later and recovered. The same script loses the robot's at-home signal mid-move, makes it flicker, and starts
with it off: each raised alarm 13 and recovered. 15 of 15 passed (`commissioning/results/tc_silent.jsonl`).

**What is not proven.** The timer covers moves to a position only. The jams and signal faults are simulated, on a simulated
axis, and the failing first run's evidence file was not kept.
