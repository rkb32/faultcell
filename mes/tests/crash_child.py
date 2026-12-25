"""Child process for the crash test: records two parts, then dies halfway through writing the third."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import recorder  # noqa: E402

path, mode = sys.argv[1], sys.argv[2]
tags = {"Hmi.nState": 6, "Hmi.nFirstOut": 0, "Hmi.nMoves": 0, "Part.nSerial": 0, "Part.nCode": 101,
        "Part.nResult": 1, "Part.rCycle": 12.0, "Part.xNew": False}
clock = [0.0]
r = recorder.Recorder(path, lambda names: {n: tags[n] for n in names}, mono=lambda: clock[0], wall=lambda: 1e9 + clock[0])


def step(made):
    clock[0] += 1
    if made:
        tags["Part.nSerial"] += 1
        tags["Part.xNew"] = not tags["Part.xNew"]
    r.poll()


step(False), step(True), step(True)
if mode == "autocommit":            # planted defect: no transaction around the writes
    class NoTx:
        def __init__(self, c): self.c = c
        def __enter__(self): return self.c
        def __exit__(self, *a): return False
    recorder.db.tx = lambda c, wait_s=0: NoTx(c)
    r.conn.execute("PRAGMA foreign_keys = ON")
real = r._w_part


def die(*a):
    real(*a)
    os._exit(9)


r._w_part = die
if mode == "autocommit":
    r._write_all = lambda c: [r._write(e) for e in r.pending]
tags["Hmi.nState"] = 6
step(True)
