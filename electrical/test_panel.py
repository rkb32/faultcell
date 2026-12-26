"""The design must pass every check, and each check must catch a planted drawing error."""
import csv, re
import pytest
import model, panel, calcs

HERE = model.Path(__file__).parent


@pytest.mark.parametrize("check", model.CHECKS, ids=lambda f: f.__name__)
def test_design_passes(check): assert check(model.load()) == []


def edit(p, old, new, count=1):
    """Change the text of the one circuit that contains `old`"""
    hits = [c for c in p.C if old in c["text"]]
    assert len(hits) == count, f"{old!r} found {len(hits)} times"
    for c in hits: c["text"] = c["text"].replace(old, new)


def circuit(p, text): return next(c for c in p.C if text in c["text"])


def drop_feedback(p): edit(p, "X2:10 -322- K1:21/22 -323- K2:21/22 -324- SR1:Y2", "X2:10 -322- SR1:Y2")
def sto_both_from_k1(p): edit(p, "K2:13/14 -342- DRV1:STO2", "K1:13/14 -342- DRV1:STO2")
def estop_bypassed(p): edit(p, "ES1:21/22 -312- X2:4", "ES1:21/21 -312- X2:4")
def ps_too_small(p): p.CALC["ps_out_a"] = 6.0
def second_bond(p): p.C.append(dict(circuit(p, "XPE:4"), text="XPE:5 -0V- X0:18"))
def io_removed(p): del p.IO["Di.xLimitNegOk"]
def move(p, row, name, x): p.ROWS[row] = [(n, x if n == name else y) for n, y in p.ROWS[row]]
def colour(p): circuit(p, "RC1:FEN1")["colour"] = "BLU"
def thin_wire(p): circuit(p, "TB1:L1a")["awg"] = 18
def big_fuse(p): p.DEVICES["FU16"]["trip"] = 10
def not_drawn(p): p.C.remove(circuit(p, "X1:3 -405- DI1:5"))
def no_earth(p): p.C.remove(circuit(p, "PS1:PE"))
def deep_part(p): p.DEVICES["SW1"]["d"] = 240      # the switch sits behind the operator panel

PLANTED = [
    ("wire to a terminal that does not exist", "check_ends", lambda p: edit(p, "X1:4 -406- DI1:6", "X1:9 -406- DI1:6")),
    ("wire with a loose end", "check_ends", lambda p: edit(p, "-403- DI1:3", "-403-")),
    ("two wires on one terminal", "check_one_wire_per_point", lambda p: edit(p, "X2:4 -312- SR1:S22", "X2:2 -312- SR1:S22")),
    ("one wire number on two nodes", "check_numbers", lambda p: edit(p, "-405- X1:3 -405-", "-406- X1:3 -406-")),
    ("18 AWG behind a 15 A breaker", "check_wire_size", thin_wire),
    ("10 A fuse on 18 AWG", "check_wire_size", big_fuse),
    ("robot-powered wire in blue", "check_colours", colour),
    ("both STO inputs driven by one relay", "check_safety_logic", sto_both_from_k1),
    ("channel B coil fed from channel A", "check_channels", lambda p: edit(p, "SR1:23/24 -341- K2", "SR1:13/14 -331- K2")),
    ("e-stop missing from channel B", "check_safety_logic", estop_bypassed),
    ("feedback contacts left out", "check_safety_logic", drop_feedback),
    ("input in types.st without a PLC channel", "check_io", io_removed),
    ("input assigned but not drawn", "check_io", not_drawn),
    ("gate contact that reads healthy on a broken wire", "check_io",
     lambda p: p.CONTACTS.__setitem__(p.CONTACTS.index(("GS1", "31", "32", "NC")), ("GS1", "31", "32", "NO"))),
    ("24 V supply too small", "check_24v", ps_too_small),
    ("parts overlap", "check_layout", lambda p: move(p, "R1", "CB2", 200)),
    ("drive too close to a duct", "check_layout", lambda p: p.DEVICES["DRV1"].__setitem__("h", 200)),
    ("part behind the operator panel too deep", "check_door", deep_part),
    ("0 V earthed twice", "check_earth", second_bond),
    ("power supply without an earth wire", "check_earth", no_earth),
    ("robot envelope reaches the fence", "check_cell", lambda p: p.CELL.__setitem__("robot_reach", 1150)),
    ("pedestal too low for the arm to reach a pallet top", "check_cell", lambda p: p.CELL.__setitem__("robot_base", 300)),
]


@pytest.mark.parametrize("name,check,plant", PLANTED, ids=[x[0] for x in PLANTED])
def test_planted_error_is_caught(name, check, plant):
    p = model.load(); plant(p)
    assert getattr(model, check)(p), f"{check} missed: {name}"


def test_new_plc_input_is_noticed(tmp_path):
    """A field added to ST_Inputs must fail until it is wired"""
    t = model.TYPES_ST.read_text(encoding="utf-8").replace("xHomeSwitch  : BOOL;", "xHomeSwitch  : BOOL; xAirOk : BOOL;")
    f = tmp_path / "types.st"; f.write_text(t, encoding="utf-8")
    assert any("xAirOk" in x for x in model.check_io(model.load(), f))


def test_reads_the_real_types_file():
    assert model.st_inputs() == ["xEStopOk", "xGateClosed", "xRelayOn", "xBreakerOk", "xLimitPosOk", "xLimitNegOk", "xHomeSwitch", "xResetBtn"]


def test_every_single_fault_still_stops():
    t = model.fault_table(model.load())
    assert len(t) >= 40 and all(r["safe"] for r in t) and not any(r["found"] == "NOT FOUND" for r in t)
    n = len({r["fault"] for r in t})
    assert f"{n} single faults" in (HERE / "SAFETY.md").read_text(encoding="utf-8")      # the text must follow the design


def test_two_faults_can_defeat_it():
    """Shows the simulation can fail: both contactors welded is not survivable"""
    p = model.load(); w = [("K1", "13", "14", "NO"), ("K2", "13", "14", "NO")]
    assert all(model.simulate(p, operated=["ES1"], welded=w)["sto"])


def test_calculations():
    r = calcs.results(model.load())
    assert abs(r["feeder"] - 5.6) < 1e-9 and 0 < r["i24"] < 8
    assert all(d[5] <= panel.CALC["drop_limit"] for d in r["drops"]) and r["inside"] <= panel.CALC["inside_limit_c"]
    assert abs(calcs.ohm_per_m(18, 20) * 1000 - 20.95) < 0.1      # published value for 18 AWG copper, ohm/km


def test_files_match_the_source():
    rows = list(csv.DictReader(open(HERE / "out/wires.csv", encoding="utf-8")))
    ws = model.wires(model.load())
    assert [(r["wire"], r["from"], r["to"]) for r in rows] == [(w["no"], w["a"], w["b"]) for w in ws]


def test_every_wire_number_is_in_the_pdf():
    pymupdf = pytest.importorskip("pymupdf")
    d = pymupdf.open(HERE / "out/drawings.pdf"); p = model.load()
    for page in range(1, 7):
        words = {w[4] for w in d[page - 1].get_text("words")}
        assert {w["no"] for w in model.wires(p) if w["page"] == page} <= words
    for sig in p.IO: assert any(sig in pg.get_text() for pg in d), sig


def test_cad_matches_the_source():
    """Boxes read back from the exported STEP file against panel.py"""
    f = HERE / "out/cad_check.json"
    if not f.exists(): pytest.skip("run cad.py with FreeCAD first")
    import json
    got = json.loads(f.read_text()); p = model.load(); e = p.ENCLOSURE
    ox, oz, y0 = (e["w"] - e["plate_w"]) / 2, (e["h"] - e["plate_h"]) / 2, e["wall"] + e["plate_t"]
    solids = [tuple(round(v, 1) for v in s) for s in got["panel_step"]]
    want = {n: tuple(round(v, 1) for v in (x + ox, -y0 - d, y + oz, w, d, h)) for n, (x, y, w, h, d) in model.boxes(p).items()}
    has = lambda b, solids: any(all(abs(i - j) <= 0.15 for i, j in zip(b, s)) for s in solids)
    missing = [n for n, b in want.items() if not has(b, solids)]
    c = p.CELL; pw, pd, ph = c["pallet"]; gx0, gx1 = c["gate_x"]
    cell = {"pallet at A": (c["travel_a"] - pw / 2, -pd / 2, c["rail_h"], pw, pd, ph), "pallet at B": (c["travel_b"] - pw / 2, -pd / 2, c["rail_h"], pw, pd, ph),
            "gate": (gx0, c["fence_y"][0], 0, gx1 - gx0, c["fence_t"], c["fence_h"]), "control panel": (*c["panel_at"], 500, e["w"], e["d"], e["h"])}
    (rx, ry), r, zb = c["robot_xy"], c["robot_reach"], c["robot_base"]
    cell["robot pedestal"] = (rx - 120, ry - 120, 0, 240, 240, zb)
    cell["robot envelope"] = (rx - r, ry - r, max(0, zb - r), 2 * r, 2 * r, zb + r - max(0, zb - r))
    missing += [n for n, b in cell.items() if not has(b, got["cell_step"])]
    # seen from the front (-y), right-handed axes put larger x on the right, so CB1 must be left of DRV1 and in front of the wall
    assert want["CB1"][0] < want["DRV1"][0] and want["CB1"][1] < 0
    assert not missing and got["clashes"] == [] and got["envelope_hits_fence"] == 0
    assert abs(got["plate_volume"] - e["plate_w"] * e["plate_h"] * e["plate_t"]) < 1


@pytest.mark.parametrize("change", [
    lambda p: p.CELL.__setitem__("travel_b", 955), lambda p: p.CELL.__setitem__("robot_reach", 900), lambda p: p.CELL.__setitem__("gate_x", (500, 1350)),
    lambda p: p.DEVICES["DRV1"].__setitem__("d", p.DEVICES["DRV1"]["d"] + 5)], ids=["pallet position", "robot reach", "gate width", "drive depth"])
def test_outdated_cad_is_caught(monkeypatch, change):
    """The source changed but cad.py was not run again"""
    p = model.load(); change(p); monkeypatch.setattr(model, "load", lambda: p)
    with pytest.raises(AssertionError): test_cad_matches_the_source()
