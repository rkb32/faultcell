"""drill/bench.py with the faults of the blind test in a fixed order (see BLIND_TEST.md).

Usage, on the TwinCAT machine, from the repo folder:
    python commissioning/blind_bench.py                        all four faults
    python commissioning/blind_bench.py PART_DROPPED HOME_FAILED    only the ones left, after a failed one
Cold resets the PLC, starts the machine, then serves the bench on port 8600.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drill"))

from bench import Bench, serve
from drill import ROOT, START_UP, Operator, wait_running

FAULTS = ("BREAKER", "FOLLOWING", "PART_DROPPED", "HOME_FAILED")
LOG = ROOT / "commissioning/results/blind_bench_log.jsonl"


def prepare(plc, faults, log=LOG):
    """Start a freshly reset machine and return a bench that breaks it in this order."""
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    if not wait_running(plc, op, 2):
        raise SystemExit(f"the machine did not start: {op.state()}")
    bench = Bench(plc, log)
    bench.order = list(reversed(faults))  # Bench takes from the end
    return bench


def main():
    faults = sys.argv[1:] or list(FAULTS)
    if not set(faults) <= set(FAULTS):
        raise SystemExit(f"choose from {' '.join(FAULTS)}")
    from tc_drill import TwinCatPlc
    plc = TwinCatPlc(ROOT / "plc/types.st")
    plc.reset()
    bench = prepare(plc, faults)
    print("tester: http://localhost:8600   host: http://localhost:8600/host", flush=True)
    print(f"Break the machine {len(faults)} times, no more. Order: {' '.join(faults)}", flush=True)
    serve(bench, 8600).serve_forever()


if __name__ == "__main__":
    main()
