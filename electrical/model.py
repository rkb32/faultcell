"""Reads panel.py, turns the circuit text into wires, and checks the design. No drawing code here."""
import copy, math, re, types
from collections import defaultdict
from pathlib import Path
import panel

TYPES_ST = Path(__file__).resolve().parent.parent / "plc" / "types.st"
# Largest overcurrent device per copper wire size, A. NEC 240.4(D), values from secondary sources, see CALCS.md
MAX_OCP = {18: 7, 16: 10, 14: 15, 12: 20, 10: 30}


def load():
    """A private copy of the source, so tests can plant errors in it."""
    return types.SimpleNamespace(**{k: copy.deepcopy(v) for k, v in vars(panel).items()
                                    if not k.startswith("_") and not callable(v)})


def dev(pin): return pin.split(":")[0]


def parse(c):
    """One circuit -> (nodes, wires). node = (device, pin in, pin out)."""
    tok = c["text"].split()
    nodes, wires = [], []
    for t in tok[0::2]:
        d, pins = t.split(":")
        a, _, b = pins.partition("/")
        nodes.append((d, a, b or a))
    for t in tok[1::2]:
        f = t.strip("-").split("/")
        wires.append(dict(no=f[0], awg=int(f[1]) if len(f) > 1 else c["awg"],
                          colour=f[2].replace(":", "/") if len(f) > 2 else c["colour"],
                          prot=f[3] if len(f) > 3 else c["prot"]))
    return nodes, wires


def wires(p):
    """Every conductor, with both ends. Terminals get a side: p = panel, f = field."""
    out = []
    for i, c in enumerate(p.C):
        nodes, ws = parse(c)
        for (a, w, b) in zip(nodes, ws, nodes[1:]):
            ea, eb = f"{a[0]}:{a[2]}", f"{b[0]}:{b[1]}"
            field = lambda n: p.DEVICES.get(n[0], {}).get("loc") == "field"
            sa = ("." + ("f" if field(b) else "p")) if a[0] in p.STRIPS else ""
            sb = ("." + ("f" if field(a) else "p")) if b[0] in p.STRIPS else ""
            out.append(dict(w, a=ea, b=eb, pa=ea + sa, pb=eb + sb, rung=i, page=c["page"], ch=c["ch"], ext=c["ext"],
                            bond=c["bond"], length=c["length"], note=c["note"]))
    return out


class Net:
    """Electrical nodes: joins everything connected by wires, bridges and closed contacts."""
    def __init__(self): self.up = {}
    def find(self, x):
        self.up.setdefault(x, x)
        while self.up[x] != x: self.up[x] = self.up[self.up[x]]; x = self.up[x]
        return x
    def join(self, a, b): self.up[self.find(a)] = self.find(b)
    def same(self, a, b): return self.find(a) == self.find(b)


def net(p, closed=(), extra=()):
    n = Net()
    for w in wires(p):
        if not w["bond"]: n.join(w["a"], w["b"])
    for b in p.BRIDGES:
        for x in b[1:]: n.join(b[0], x)
    for s, d in p.STRIPS.items():
        if d.get("bridged"):
            for k in range(2, d["n"] + 1): n.join(f"{s}:1", f"{s}:{k}")
    for d, a, b in closed: n.join(f"{d}:{a}", f"{d}:{b}")
    for a, b in extra: n.join(a, b)
    return n


def simulate(p, operated=(), welded=(), shorts=(), pressed=False, relay_on=True):
    """What the wiring does. operated = e-stop pressed / gate open. welded = contacts stuck closed.
    Force-guided relays: if a NO contact is welded, the NC feedback contact cannot close."""
    s = p.SAFETY
    on = {}                                   # energised relays
    def closed():
        out = []
        for c in p.CONTACTS:
            d, a, b, kind = c
            if d in ("SR1", *s["relays"]):
                stuck = any(w[0] == d for w in welded) and d != "SR1"
                state = on.get(d, False) if kind == "NO" else not (on.get(d, False) or stuck)
            elif kind == "NC": state = d not in operated
            else: state = pressed if d == s["reset"][2] else True
            if state or c in welded: out.append((d, a, b))
        return out
    for _ in range(4):                        # settle
        n = net(p, closed(), shorts)
        on["SR1"] = relay_on and all(n.same(a, b) for a, b, _ in s["loops"])
        n = net(p, closed(), shorts)
        for k in s["relays"]: on[k] = n.same(f"{k}:A1", s["plus"]) and n.same(f"{k}:A2", s["zero"])
    n = net(p, closed(), shorts)
    return dict(sto=[n.same(x, s["plus"]) for x in s["sto"]], robot=[n.same(a, b) for a, b in s["robot"]],
                reset=n.same(s["reset"][0], s["reset"][1]), relays=dict(on))


def single_faults(p):
    """Every contact in the safety path welded, and every safety wire shorted to +24 V."""
    s = p.SAFETY
    keep = {"SR1", *s["relays"], *s["demands"]}
    for c in p.CONTACTS:
        if c[0] in keep and c[3] == "NO" or c[0] in s["demands"]: yield f"{c[0]} {c[1]}-{c[2]} stuck closed", dict(welded=[c])
    seen = set()
    for w in wires(p):
        if w["page"] == 3 and w["ch"] and not w["ext"] and w["no"] not in seen and w["no"] not in s["shared_wires"]:
            seen.add(w["no"]); yield f"wire {w['no']} shorted to +24 V", dict(shorts=[(w["a"], s["plus"])])
    for a, b in s["robot"]: yield f"{a} shorted to {b}", dict(shorts=[(a, b)])


def found_by(p, name, f):
    """Which part notices the fault. Items marked * are product features to confirm on the chosen part."""
    if not simulate(p, pressed=True, relay_on=False, **f)["reset"]: return "feedback loop blocks reset"
    if name.startswith("RC1"): return "robot controller compares its two inputs *"
    if name[:3] in p.SAFETY["demands"]:
        return "not in a safety channel (PLC monitoring contact)" if " 31-32 " in name else "safety relay compares both channels *"
    if name[:2] in p.SAFETY["relays"]: return "NOT FOUND"
    if name.startswith("SR1 33"): return "not in a safety channel (PLC monitoring contact)"
    w = next((w for w in wires(p) if name.startswith("wire") and w["no"] == name.split()[1]), None)
    if not w: return "NOT FOUND"
    if "DRV1:STO" in w["a"] + w["b"]: return "drive compares both STO inputs *"
    return "safety relay test pulses *"


def fault_table(p):
    rows = []
    for name, f in single_faults(p):
        for d in p.SAFETY["demands"]:
            r = simulate(p, operated=[d], **f)
            after = simulate(p, pressed=True, relay_on=False, **f)
            rows.append(dict(fault=name, demand=d, safe=not all(r["sto"]) and not all(r["robot"]),
                             blocks_reset=not after["reset"], found=found_by(p, name, f)))
    return rows


def st_inputs(path=TYPES_ST):
    t = re.sub(r"\(\*.*?\*\)", "", Path(path).read_text(encoding="utf-8"), flags=re.S)
    body = re.search(r"TYPE\s+ST_Inputs\s*:\s*STRUCT(.*?)END_STRUCT", t, re.S).group(1)
    return re.findall(r"(\w+)\s*:\s*BOOL", body)


# ---------------------------------------------------------------- checks: each returns a list of problems

def check_ends(p):
    out = []
    for c in p.C:
        nodes, ws = parse(c)
        if len(nodes) != len(ws) + 1: out.append(f"open wire: {c['text']}")
        for d, a, b in nodes:
            if d in p.STRIPS:
                if not (a.isdigit() and 1 <= int(a) <= p.STRIPS[d]["n"]): out.append(f"no terminal {d}:{a}")
            elif d not in p.DEVICES: out.append(f"no device {d}")
            else:
                pins = p.PINS.get(d, "").split()
                out += [f"no pin {d}:{x}" for x in {a, b} if x not in pins]
                if d in ("K1", "K2", "SR1", "ES1", "GS1", "PB1", "LS1", "LS2") and a != b and a != "A1" \
                        and (d, a, b) not in {k[:3] for k in p.CONTACTS}: out.append(f"no contact {d}:{a}/{b}")
    return out


def check_one_wire_per_point(p):
    n = defaultdict(list)
    for w in wires(p):
        for e in (w["pa"], w["pb"]): n[e].append(w["no"])
    return [f"{e} has {len(v)} wires" for e, v in n.items() if len(v) > (2 if e in p.TWO_WIRES else 1)]


def check_numbers(p):
    """Same number = same node, and one node has one number."""
    n = net(p); by_no, by_node = defaultdict(set), defaultdict(set)
    for w in wires(p):
        if w["bond"]: continue
        r = n.find(w["a"]); by_no[w["no"]].add(r); by_node[r].add(w["no"])
    return [f"wire number {k} is used on {len(v)} separate nodes" for k, v in by_no.items() if len(v) > 1] + \
           [f"one node has numbers {sorted(v)}" for v in by_node.values() if len(v) > 1]


def trip(p, name): return p.EXTERNAL_TRIP.get(name) or p.DEVICES[name]["trip"]


def check_wire_size(p):
    return [f"wire {w['no']} {w['a']}-{w['b']}: {w['awg']} AWG behind {trip(p, w['prot'])} A"
            for w in wires(p) if trip(p, w["prot"]) > MAX_OCP[w["awg"]]]


def check_colours(p):
    out = []
    for w in wires(p):
        want = "GRN/YEL" if w["no"] == "PE" else "WHT/BLU" if w["no"] == "0V" else "ORG" if w["ext"] \
            else "BLK" if w["page"] == 1 else "BLU"
        if w["bond"]: want = "GRN/YEL"
        if w["colour"] != want: out.append(f"wire {w['no']} is {w['colour']}, should be {want}")
        if w["prot"] == "RC1" and not w["ext"]: out.append(f"wire {w['no']} is powered by the robot but not marked external")
    return out


def check_channels(p):
    """A and B share no pin, terminal or wire number except the common supply."""
    use = {"A": set(), "B": set()}
    for w in wires(p):
        if w["ch"]:
            for e in (w["a"], w["b"]):
                use[w["ch"]].add(e)
            if w["no"] not in p.SAFETY["shared_wires"]: use[w["ch"]].add("wire " + w["no"])
    return [f"channel A and B share {x}" for x in sorted(use["A"] & use["B"])]


def check_safety_logic(p):
    out, z = [], p.SAFETY
    r = simulate(p)
    if not (all(r["sto"]) and all(r["robot"])): out.append("healthy circuit does not release the drive and robot")
    for d in z["demands"]:
        r = simulate(p, operated=[d])
        if any(r["sto"]) or any(r["robot"]): out.append(f"{d} does not open both channels")
    if simulate(p, pressed=False, relay_on=False)["reset"]: out.append("reset path is closed without the button")
    if not simulate(p, pressed=True, relay_on=False)["reset"]: out.append("reset button does not work")
    for k in z["relays"]:
        c = next(c for c in p.CONTACTS if c[0] == k and c[3] == "NO")
        if simulate(p, pressed=True, relay_on=False, welded=[c])["reset"]: out.append(f"welded {k} does not block reset")
    out += [f"single fault loses the function: {r['fault']}, demand {r['demand']}" for r in fault_table(p) if not r["safe"]]
    return out


def check_io(p, path=TYPES_ST):
    out = []
    fields = st_inputs(path)
    drawn = {e for w in wires(p) for e in (w["a"], w["b"])}
    kinds = {(c[0], c[1]): c[3] for c in p.CONTACTS}
    for f in fields:
        pin = p.IO.get(f"Di.{f}")
        if not pin: out.append(f"{f} from types.st has no PLC input"); continue
        rung = next((parse(c)[0] for c in p.C if f"{pin}" in c["text"].split()), None)
        if rung is None: out.append(f"{f} ({pin}) is not drawn"); continue
        if re.search(r"(Ok|Closed|On)$", f):      # TRUE must mean healthy
            d, a, _ = rung[1]
            k = kinds.get((d, a))
            if not (k == "NC" or (k == "NO" and d in p.ENERGISED_WHEN_HEALTHY)): out.append(f"{f}: a broken wire would read healthy")
    for k in p.IO:
        if k.startswith("Di.") and k[3:] not in fields: out.append(f"{k} is not in types.st")
    for group, prefix in (("robot_out", "Robot."), ("robot_in", "Robot."), ("camera_out", "Camera."), ("camera_in", "Camera.")):
        for s in p.INTERFACE[group]:
            hits = [v for k, v in p.IO.items() if k == prefix + s or k.startswith(prefix + s + ".")]
            card = "DO1" if group.endswith("out") else "DI2"
            if not any(dev(h) == card for h in hits): out.append(f"{prefix}{s} is not assigned")
    pins = list(p.IO.values())
    out += [f"{x} is assigned twice" for x in set(pins) if pins.count(x) > 1]
    out += [f"{k} on {v} is not drawn" for k, v in p.IO.items() if v not in drawn]
    out += [f"{v} does not exist" for v in pins if int(v.split(":")[1]) > p.CHANNELS[dev(v)]]
    return out


def load24(p): return {f: sum(p.DEVICES[d]["i24"] for d in ds) for f, ds in p.LOADS.items()}


def check_24v(p):
    out, l = [], load24(p)
    total, c = sum(l.values()), p.CALC
    if total > c["ps_out_a"] * c["ps_max_load"]: out.append(f"24 V load {total:.1f} A is above {c['ps_max_load']:.0%} of the supply")
    out += [f"{f}: {a:.2f} A is above 80% of {p.DEVICES[f]['trip']} A" for f, a in l.items() if a > 0.8 * p.DEVICES[f]["trip"]]
    listed = [d for ds in p.LOADS.values() for d in ds]
    out += [f"{d} is missing from the load list" for d, v in p.DEVICES.items() if v.get("i24") and listed.count(d) != 1]
    return out


def boxes(p):
    """name -> x, y, w, h, depth on the backplate"""
    out = {}
    for r, items in p.ROWS.items():
        for name, x in items:
            if name in p.STRIPS: w, h, d = p.STRIPS[name]["n"] * p.STRIPS[name]["pitch"], p.STRIP_H, p.STRIP_D
            else: v = p.DEVICES[name]; w, h, d = v["w"], v["h"], v["d"]
            out[name] = (x, p.RAILS[r] - h / 2, w, h, d)
    return out


def handle(p):
    """Centre of the breaker handle on the door: straight in front of CB1"""
    e, (x, y, w, h, _) = p.ENCLOSURE, boxes(p)["CB1"]
    return x + w / 2 + (e["w"] - e["plate_w"]) / 2, y + h / 2 + (e["h"] - e["plate_h"]) / 2


def check_door(p):
    """Door parts clear the parts behind them, the handle, and each other"""
    out, e = [], p.ENCLOSURE; ox, oy = (e["w"] - e["plate_w"]) / 2, (e["h"] - e["plate_h"]) / 2; hx, hy = handle(p)
    for n, (dx, dy) in p.DOOR.items():
        v = p.DEVICES[n]
        for m, (x, y, w, h, d) in boxes(p).items():
            if dx < x + ox + w and x + ox < dx + v["w"] and dy < y + oy + h and y + oy < dy + v["h"] and d + v["d"] + e["plate_t"] + 20 > e["d"]:
                out.append(f"{n} on the door hits {m}")
        if dx < hx + 40 and hx - 40 < dx + v["w"] and dy < hy + 40 and hy - 40 < dy + v["h"]: out.append(f"{n} covers the breaker handle")
    return out


def check_layout(p):
    out, b, e = [], boxes(p), p.ENCLOSURE
    placed = [n for r in p.ROWS.values() for n, _ in r]
    want = [d for d, v in p.DEVICES.items() if v["loc"] == "panel"] + list(p.STRIPS)
    out += [f"{d} is placed {placed.count(d)} times" for d in want if placed.count(d) != 1]
    it = list(b.items())
    for i, (n, (x, y, w, h, d)) in enumerate(it):
        if x < p.RAIL_X[0] or x + w > p.RAIL_X[1] or y < 0 or y + h > e["plate_h"]: out.append(f"{n} is off the rail or plate")
        for m, (x2, y2, w2, h2, _) in it[i + 1:]:
            if x < x2 + w2 - 1e-6 and x2 < x + w - 1e-6 and y < y2 + h2 and y2 < y + h: out.append(f"{n} overlaps {m}")
        gap = p.DEVICES.get(n, {}).get("gap", p.MIN_DUCT_GAP)
        for (dx, dy, dw, dh) in p.DUCTS:
            if x < dx + dw and dx < x + w and y - gap < dy + dh and dy < y + h + gap: out.append(f"{n} is closer than {gap} mm to a duct")
        if d + e["plate_t"] > e["d"] - 40: out.append(f"{n} is too deep for the enclosure")
    return out


def check_cell(p, path=TYPES_ST):
    """The robot reaches both pallet positions, stays inside the fence, and the travel matches the PLC code"""
    c, out = p.CELL, []; rx, ry = c["robot_xy"]; r = c["robot_reach"]; t = Path(path).read_text(encoding="utf-8")
    for x in (c["travel_a"], c["travel_b"]):
        if math.hypot(rx - x, ry, c["rail_h"] + c["pallet"][2] - c["robot_base"]) > r - 50: out.append(f"robot cannot reach the pallet at {x} mm")
    room = min(rx - c["fence_x"][0], c["fence_x"][1] - rx, ry - c["fence_y"][0], c["fence_y"][1] - ry) - r
    if room < c["fence_margin"]: out.append(f"robot envelope is {room:.0f} mm from the fence")
    for name, key in (("cPosA", "travel_a"), ("cPosB", "travel_b")):
        v = float(re.search(name + r"\s*:\s*LREAL\s*:=\s*([-\d.]+)", t).group(1))
        if v != c[key]: out.append(f"{key} is {c[key]} here but {name} is {v} in types.st")
    if c["panel_at"][0] + p.ENCLOSURE["w"] > c["fence_x"][0]: out.append("panel is not outside the fence")
    return out


def check_earth(p):
    ws = wires(p); has = {e for w in ws if w["no"] == "PE" for e in (w["a"], w["b"])}
    out = [f"{d} has no earth wire" for d in p.DEVICES if "PE" in p.PINS.get(d, "").split() and f"{d}:PE" not in has]
    bonds = [w for w in ws if w["bond"]]
    if len(bonds) != 1: out.append(f"0 V is bonded to earth {len(bonds)} times, must be once")
    n = net(p)
    if n.same("X0:1", "XPE:1"): out.append("0 V touches earth outside the marked bond")
    return out


CHECKS = [check_ends, check_one_wire_per_point, check_numbers, check_wire_size, check_colours, check_channels,
          check_safety_logic, check_io, check_24v, check_layout, check_door, check_earth, check_cell]


def check_all(p): return {f.__name__: f(p) for f in CHECKS}


if __name__ == "__main__":
    p = load()
    for k, v in check_all(p).items(): print("OK  " if not v else "FAIL", k, *v[:8], sep="\n     " if v else " ")
    t = fault_table(p); print(len(t), "single-fault cases,", sum(r["safe"] for r in t), "safe,",
                              len({r["fault"] for r in t if not r["blocks_reset"]}), "faults do not block reset")
