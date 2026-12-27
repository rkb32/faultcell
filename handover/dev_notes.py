"""Hand-written dev notes for the baseline. None of them is a test note.

Each entry: note, then what must be read from it as (kind, alarm number, status) for faults and
(kind, still in place) for bypass and lock, or (running,).
"""
DEV = [
    ("estop got hit around 1am, reset it. line running", [("fault", 1, "fixed"), ("running",)]),
    ("gate alarm x3 tonite. closed it each time, all good", [("fault", 2, "fixed")]),
    ("breaker popped on the motor. reset. fine", [("fault", 3, "fixed")]),
    ("had a jam on the slide @ 23:40, cleared it", [("fault", 4, "fixed")]),
    ("axis overtravel, jogged off, sorted", [("fault", 5, "fixed")]),
    ("wouldnt home. replaced prox, good now", [("fault", 6, "fixed")]),
    ("safety relay kicked out. still down, couldnt reset it", [("fault", 7, "open")]),
    ("robot faulted twice, cleared", [("fault", 8, "fixed")]),
    ("robot hung mid cycle. freed it", [("fault", 9, "fixed")]),
    ("bot dropped a part about 3, picked it up n restarted", [("fault", 10, "fixed")]),
    ("camera froze. rebooted it", [("fault", 11, "fixed")]),
    ("bunch of no reads, cleaned lens", [("fault", 12, "fixed")]),
    ("robot not showing home, fixed the signal", [("fault", 13, "fixed")]),
    ("servo drive quit, maint swapped it. done", [("fault", 14, "fixed")]),
    ("e-stop. reset it, running fine now", [("fault", 1, "fixed"), ("running",)]),
    ("jumpered the door switch, still in!!", [("bypass", True)]),
    ("home sensor is taped up, watch it", [("bypass", True)]),
    ("forced the gate input, never took it off", [("bypass", True)]),
    ("had a jumper in for testing. pulled it out after", [("bypass", False)]),
    ("my lock is still on the gate", [("lock", True)]),
    ("put my lock on to clear it, took it off after", [("lock", False)]),
    ("forgot to pull my padlock off the disconnect", [("lock", True)]),
    ("quiet night nothing to report", []),
    ("left it stopped at end of shift", []),
    ("no faults. machine is running", [("running",)]),
]
