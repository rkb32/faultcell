"""Makes every document in out/ from panel.py. Stops if a design check fails."""
import csv, math, sys
from collections import defaultdict
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib import colors as rc
import model
from model import parse, wires, boxes, dev

OUT = Path(__file__).parent / "out"
W, H = 1224, 792                       # ANSI B, 17 x 11 in, in points
INK, GREY, RED = rc.HexColor("#111111"), rc.HexColor("#666666"), rc.HexColor("#b00020")
WIRE = {"BLK": rc.HexColor("#111111"), "BLU": rc.HexColor("#1b4fd6"), "WHT/BLU": rc.HexColor("#6fa0ff"),
        "GRN/YEL": rc.HexColor("#1f8a3b"), "ORG": rc.HexColor("#e06c00")}
CONTACT_DEVS = {"ES1", "GS1", "PB1", "LS1", "LS2", "SR1", "K1", "K2", "CB2"}


class Sheet:
    def __init__(self, c, p, no, total):
        self.c, self.p, self.no = c, p, no
        c.setLineWidth(1); c.setStrokeColor(INK); c.rect(18, 18, W - 36, H - 36)
        c.rect(18, 18, W - 36, 44)
        for x in (330, 760, 1000, 1110): c.line(x, 18, x, 62)
        self.text(28, 44, p.META["project"], 11, bold=True); self.text(28, 28, f"Supply {p.META['supply']}", 7.5)
        self.text(340, 44, f"Sheet {no}: {p.PAGES[no]}", 12, bold=True); self.text(340, 28, f"Control {p.META['control']}", 7.5)
        self.text(770, 44, "DESIGN EXERCISE - NOT VALIDATED", 9, RED, bold=True); self.text(770, 28, "NOT FOR CONSTRUCTION", 9, RED, bold=True)
        self.text(1010, 44, f"Rev {p.META['rev']}", 9); self.text(1010, 28, p.META["date"], 9)
        self.text(1120, 36, f"{no} / {total}", 13, bold=True)

    def text(self, x, y, s, size=8, color=INK, bold=False, anchor="l"):
        self.c.setFillColor(color); self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        {"l": self.c.drawString, "m": self.c.drawCentredString, "r": self.c.drawRightString}[anchor](x, y, s)

    def line(self, x1, y1, x2, y2, color=INK, w=1, dash=None):
        self.c.setStrokeColor(color); self.c.setLineWidth(w); self.c.setDash(*(dash or ([],))) if dash else self.c.setDash()
        self.c.line(x1, y1, x2, y2); self.c.setDash()


def kind_of(p, d, a, b):
    if d in p.STRIPS: return "term"
    if a == "A1" and b == "A2": return "coil"
    for c in p.CONTACTS:
        if c[:3] == (d, a, b): return c[3]
    if p.DEVICES[d]["kind"] == "breaker" and a != b: return "pole"
    if p.DEVICES[d]["kind"] == "fuse" and a != b: return "fuse"
    return "two" if a != b else "end"


def symbol(s, k, x, y, d, a, b):
    """Draws one element centred on x. Returns half its width."""
    c = s.c; c.setStrokeColor(INK); c.setLineWidth(1.2); c.setFillColor(rc.white)
    if k == "term": c.circle(x, y, 4, fill=1); return 4
    if k in ("NO", "NC", "pole"): c.setStrokeColor(rc.white); c.rect(x - 14, y - 2, 28, 4, fill=1, stroke=0); c.setStrokeColor(INK)
    if k in ("NO", "NC"):
        c.line(x - 14, y, x - 6, y); c.line(x + 6, y, x + 14, y); c.line(x - 6, y - 7, x - 6, y + 7); c.line(x + 6, y - 7, x + 6, y + 7)
        if k == "NC": c.line(x - 9, y - 7, x + 9, y + 7)
        return 14
    if k == "pole":
        c.line(x - 14, y, x - 8, y); c.line(x + 8, y, x + 14, y); c.line(x - 8, y, x + 7, y + 7); c.line(x + 5, y - 3, x + 11, y + 3); c.line(x + 5, y + 3, x + 11, y - 3); return 14
    if k == "fuse": c.rect(x - 11, y - 4, 22, 8, fill=1); c.line(x - 14, y, x + 14, y); return 14
    if k == "coil": c.circle(x, y, 10, fill=1); return 10
    if k == "two": c.rect(x - 22, y - 9, 44, 18, fill=1); return 22
    c.rect(x - 22, y - 8, 44, 16, fill=1); return 22


def lines_of(p):
    """Sheet.line number for every circuit"""
    n, out = defaultdict(int), []
    for c in p.C: n[c["page"]] += 1; out.append(f"{c['page']}.{n[c['page']]:02d}")
    return out


def xref(p, num):
    """Where else each device appears"""
    where = defaultdict(list)
    for c, l in zip(p.C, num):
        for d, a, b in parse(c)[0]: where[d].append((l, a, b))
    return where


def circuit_sheet(s, p, page, num, where):
    signal = {v: k for k, v in p.IO.items()}
    rows = [(i, c) for i, c in enumerate(p.C) if c["page"] == page]
    cols = [rows]
    if page == 2: cols = [[r for r in rows if parse(r[1])[1][0]["no"] != "0V"], [r for r in rows if parse(r[1])[1][0]["no"] == "0V"]]
    top, bottom, cw = H - 62, 78, (W - 56) / len(cols)
    for ci, rs in enumerate(cols):
        x_left = 28 + ci * cw; pitch = min(58, (top - bottom) / len(rs))
        note_w = 205 if len(cols) == 1 else 128
        x0, x1 = x_left + 78, x_left + cw - note_w - 70
        s.text(x_left, H - 40, "LINE", 7, GREY); s.text(x_left + cw - note_w - 28, H - 40, "FUNCTION", 7, GREY)
        prev, late = {}, []
        def ref(x, y, t): late.append((x, y, t))
        for ri, (i, c) in enumerate(rs):
            y = top - pitch * (ri + 0.5)
            s.text(x_left, y - 3, num[i], 9, bold=True)
            nodes, ws = parse(c); n = len(nodes)
            xs = [x0 + (x1 - x0) * k / (n - 1) for k in range(n)]
            half, now = [], {}
            for x, w, x2 in zip(xs, ws, xs[1:]): s.line(x, y, x2, y, WIRE[w["colour"]], 1.6)
            for x, (d, a, b) in zip(xs, nodes):
                k = kind_of(p, d, a, b); now[(d, round(x))] = y
                if (d, round(x)) in prev and k in ("NO", "NC", "pole", "fuse", "end", "two") and prev[(d, round(x))][1] == k:
                    y2 = prev[(d, round(x))][0]
                    if k in ("end", "two"): s.line(x - 22, y, x - 22, y2, INK, 1.2); s.line(x + 22, y, x + 22, y2, INK, 1.2)
                    else: s.line(x, y + 5, x, y2 - (5 if k == "fuse" else 1), GREY, 0.7, ([3, 2],))
                half.append(symbol(s, k, x, y, d, a, b))
                lab = f"{d}:{a}" if k == "term" else d
                late.append((x, y + 13, lab, 7.5, INK, True))
                if k == "two": s.text(x, y - 3, f"{a}  {b}", 7, anchor="m")
                elif k == "end": s.text(x, y - 3, a, 7.5, anchor="m")
                elif k != "term":
                    s.text(x - 15, y + 3, a, 5.5, GREY, anchor="r"); s.text(x + 15, y + 3, b, 5.5, GREY)
                kinds = {q[:3]: q[3] for q in p.CONTACTS}
                if k == "coil":
                    ref(x, y - 18, "contacts: " + ", ".join(f"{l} ({kinds[(d, a2, b2)]})" for l, a2, b2 in where[d] if (d, a2, b2) in kinds))
                elif k in ("NO", "NC") and d in ("K1", "K2", "SR1"):
                    ref(x, y - 15, ("coil " if d != "SR1" else "relay ") + next(l for l, a2, _ in where[d] if a2 == "A1"))
                elif k in ("NO", "NC", "pole"):
                    o = sorted({l for l, _, _ in where[d] if l != num[i] and (k != "pole" or l[0] != num[i][0])})
                    if o: ref(x, y - 15, "also " + ", ".join(o))
                elif k == "fuse" and page == 2: ref(x, y - 13, "input 200, bridged " + next(l for l, a2, b2 in where["FU11"] if a2 == b2))
                elif k == "term" and x == xs[0]:
                    feed = {"X24": "FU14", "X24S": "FU16"}.get(d)
                    if feed: ref(x, y - 12, "from " + next(l for l, _, _ in where[feed]))
            prev = {k2: (v, kind_of(p, *next(nn for nn, xx in zip(nodes, xs) if nn[0] == k2[0] and round(xx) == k2[1]))) for k2, v in now.items()}
            for a, b, w, h1, h2 in zip(xs, xs[1:], ws, half, half[1:]):
                m = (a + h1 + b - h2) / 2
                s.text(m, y + 3.5, w["no"], 7.5, bold=True, anchor="m"); s.text(m, y - 8.5, f"{w['awg']} {w['colour']}", 5.5, GREY, anchor="m")
            tx = x_left + cw - note_w - 28
            sig = next((signal[f"{d}:{a}"] for d, a, _ in nodes if f"{d}:{a}" in signal), None)
            if sig: s.text(tx, y + 2, sig, 8.5, bold=True); s.text(tx, y - 8, c["note"], 7, GREY)
            else: s.text(tx, y - 3, c["note"], 7.5)
            if c["ch"]: s.text(tx + note_w + 6, y - 3, c["ch"], 9, RED, bold=True)
        for q in late:
            x, y, t, size, col, bold = q if len(q) == 6 else (*q, 5.8, GREY, False)
            tw = s.c.stringWidth(t, "Helvetica-Bold" if bold else "Helvetica", size)
            s.c.setFillColor(rc.white); s.c.rect(x - tw / 2 - 1, y - 1.5, tw + 2, size + 0.5, fill=1, stroke=0)
            s.text(x, y, t, size, col, bold, "m")


def terminal_rows(p):
    side = defaultdict(dict)
    for w in wires(p):
        for me, other in ((w["pa"], w["b"]), (w["pb"], w["a"])):
            if dev(me) in p.STRIPS: t, sd = me.rsplit(".", 1); side[t].setdefault(sd, []).append((w["no"], other))
    rows = []
    for st, v in p.STRIPS.items():
        for k in range(1, v["n"] + 1):
            u = side.get(f"{st}:{k}", {}); f = lambda q: "; ".join(f"{n} {o}" for n, o in u.get(q, []))
            rows.append((st, k, f("p"), f("f"), v["desc"]))
    return rows


def terminal_sheet(s, p):
    rows = terminal_rows(p); x, y, last = 30, H - 44, None
    for st, k, a, b, desc in rows:
        if st != last:
            left = sum(1 for r in rows if r[0] == st)
            if y - 12 * (min(left, 20) + 3) < 74: x += 294; y = H - 44
            y -= 6; s.text(x, y, st, 11, bold=True); s.text(x + 34, y, desc + (" (bridged)" if p.STRIPS[st].get("bridged") else ""), 7, GREY)
            y -= 11; s.text(x + 24, y, "PANEL SIDE", 6, GREY); s.text(x + 160, y, "FIELD SIDE", 6, GREY); y -= 4; s.line(x, y, x + 280, y, GREY, 0.6); last = st; y -= 9
        s.text(x + 14, y, str(k), 8, bold=True, anchor="r"); s.text(x + 24, y, a or ("spare" if not b else "-"), 7.5, INK if a or b else GREY); s.text(x + 160, y, b, 7.5)
        s.line(x, y - 3, x + 280, y - 3, rc.HexColor("#dddddd"), 0.4); y -= 12


def layout_sheet(s, p):
    k = 72 / 25.4 / 5; e = p.ENCLOSURE; ox, oy = 90, 110; c = s.c     # 1:5
    R = lambda x, y, w, h, fill, st=INK: (c.setStrokeColor(st), c.setFillColor(fill), c.setLineWidth(0.8), c.rect(ox + x * k, oy + y * k, w * k, h * k, fill=1))
    s.text(ox, H - 40, "BACKPLATE, SCALE 1:5 (mm)", 9, bold=True)
    R(0, 0, e["plate_w"], e["plate_h"], rc.HexColor("#f4f4f4"))
    for d in p.DUCTS: R(*d, rc.HexColor("#d9dde3"), GREY)
    for r, y in p.RAILS.items(): R(p.RAIL_X[0], y - 17.5, p.RAIL_X[1] - p.RAIL_X[0], 35, rc.HexColor("#c9b98a"), GREY); s.text(ox - 6, oy + y * k - 3, r, 8, GREY, anchor="r")
    for n, (x, y, w, h, _) in boxes(p).items():
        R(x, y, w, h, rc.HexColor("#ffe27a") if n in ("SR1", "K1", "K2", "X2", "X24S") else rc.white)
        cx, cy = ox + (x + w / 2) * k, oy + (y + h / 2) * k
        if w * k < 14: c.saveState(); c.translate(cx + (1.4 if w < 10 else 2), cy); c.rotate(90); s.text(0, 0, n, 3.9 if w < 10 else 5.5, bold=True, anchor="m"); c.restoreState()
        else: s.text(cx, cy - 3, n, min(9, w * k / max(len(n), 1) * 1.45), bold=True, anchor="m")
    dim = lambda x1, y1, x2, y2, t, dx, dy: (s.line(ox + x1 * k, oy + y1 * k, ox + x2 * k, oy + y2 * k, GREY, 0.6), s.text(ox + (x1 + x2) / 2 * k + dx, oy + (y1 + y2) / 2 * k + dy, t, 8, GREY, anchor="m"))
    dim(0, -18, e["plate_w"], -18, f"{e['plate_w']}", 0, -11); dim(-75, 0, -75, e["plate_h"], f"{e['plate_h']}", -14, 0)
    ox = 600; s.text(ox, H - 40, f"DOOR, OUTSIDE VIEW, SCALE 1:5. Enclosure {e['w']} x {e['h']} x {e['d']} mm", 9, bold=True)
    R(0, 0, e["w"], e["h"], rc.HexColor("#f4f4f4"))
    for n, (x, y) in p.DOOR.items(): v = p.DEVICES[n]; R(x, y, v["w"], v["h"], rc.HexColor("#cfe3ff")); s.text(ox + (x + v["w"] / 2) * k, oy + (y + v["h"] / 2) * k, n, 10, bold=True, anchor="m")
    hx, hy = model.handle(p); R(hx - 30, hy - 30, 60, 60, rc.HexColor("#ffcc00")); s.text(ox + hx * k, oy + (hy - 50) * k, "CB1 handle, lockable", 7, anchor="m")
    s.text(ox + e["w"] * k - 6, oy + 8, "hinges this side", 7, GREY, anchor="r")
    R(120, 180, 560, 150, rc.white); lx, ly = ox + 130 * k, oy + 305 * k
    for i, t in enumerate(("WARNING", "Orange wires stay live when the main breaker is off.", "They are powered by the robot controller.",
                           "Lock out both the panel and the robot controller.")): s.text(lx, ly - 13 * i, t, 9 if i == 0 else 7.5, RED if i == 0 else INK, bold=i == 0)
    x = 1080; s.text(x, H - 60, "KEY", 8, bold=True)
    for i, (col, t) in enumerate((("#ffe27a", "Safety parts"), ("#ffffff", "Other parts"), ("#d9dde3", "Wire duct"), ("#c9b98a", "DIN rail"))):
        c.setFillColor(rc.HexColor(col)); c.setStrokeColor(INK); c.rect(x, H - 82 - 16 * i, 12, 9, fill=1); s.text(x + 18, H - 81 - 16 * i, t, 8)


def bom_rows(p):
    rows = [(d, v["desc"], v.get("rating", ""), v["loc"]) for d, v in p.DEVICES.items() if d != "SUPPLY"]
    rows += [(k, f"Terminal strip, {v['n']} x {v['pitch']} mm: {v['desc']}", "", "panel") for k, v in p.STRIPS.items()]
    rows.append(("DUCT", f"Wire duct 40 x {p.DUCT_DEPTH} mm, {sum(max(d[2], d[3]) for d in p.DUCTS) / 1000:.1f} m", "", "panel"))
    rows.append(("RAIL", f"DIN rail 35 mm, {len(p.RAILS) * (p.RAIL_X[1] - p.RAIL_X[0]) / 1000:.2f} m", "", "panel"))
    e = p.ENCLOSURE; rows.append(("ENC1", f"Steel enclosure {e['w']} x {e['h']} x {e['d']} mm with backplate", "type rating per site", "panel")); return rows


def bom_sheet(s, p):
    y = H - 50; s.text(30, y, "BILL OF MATERIALS (generic parts, example ratings)", 9, bold=True); y -= 15
    for d, t, r, l in bom_rows(p):
        s.text(30, y, d, 7.5, bold=True); s.text(78, y, t, 7.5); s.text(440, y, r, 7.5, GREY); s.text(640, y, l, 7.5, GREY); y -= 13.4
    y = H - 50; s.text(720, y, "DATA CABLES", 9, bold=True); y -= 15
    for a, b, t in p.CABLES: s.text(720, y, f"{a}  to  {b}", 7.5, bold=True); s.text(880, y, t, 7.5); y -= 13.4
    y -= 14; s.text(720, y, "WIRE", 9, bold=True); y -= 15
    tot = defaultdict(int)
    for w in wires(p): tot[(w["awg"], w["colour"])] += 1
    for (a, col), n in sorted(tot.items()): s.line(720, y + 3, 745, y + 3, WIRE[col], 2.5); s.text(752, y, f"{a} AWG {col}", 7.5); s.text(880, y, f"{n} wire{'s' * (n > 1)}", 7.5); y -= 13.4


def write_csv(name, head, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as f: csv.writer(f).writerows([head, *rows])


def dxf(p):
    import ezdxf
    d = ezdxf.new("R2010", setup=True); d.units = 4; m = d.modelspace()
    for n, col in (("PLATE", 7), ("DUCT", 8), ("RAIL", 30), ("DEVICE", 5), ("SAFETY", 2), ("TEXT", 7)): d.layers.add(n, color=col)
    r = lambda x, y, w, h, l: m.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": l})
    r(0, 0, p.ENCLOSURE["plate_w"], p.ENCLOSURE["plate_h"], "PLATE")
    for q in p.DUCTS: r(*q, "DUCT")
    for y in p.RAILS.values(): r(p.RAIL_X[0], y - 17.5, p.RAIL_X[1] - p.RAIL_X[0], 35, "RAIL")
    for n, (x, y, w, h, _) in boxes(p).items():
        r(x, y, w, h, "SAFETY" if n in ("SR1", "K1", "K2", "X2", "X24S") else "DEVICE")
        m.add_text(n, height=6, dxfattribs={"layer": "TEXT", "rotation": 90 if w < 25 else 0}).set_placement((x + w / 2, y + h / 2), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    d.saveas(OUT / "layout.dxf")


def main():
    p = model.load(); bad = {k: v for k, v in model.check_all(p).items() if v}
    if bad: sys.exit(f"design checks failed, nothing written: {bad}")
    OUT.mkdir(exist_ok=True); num = lines_of(p); where = xref(p, num)
    c = canvas.Canvas(str(OUT / "drawings.pdf"), pagesize=(W, H)); c.setTitle("faultcell control panel")
    for no in p.PAGES:
        s = Sheet(c, p, no, len(p.PAGES))
        if no <= 6: circuit_sheet(s, p, no, num, where)
        elif no == 7: terminal_sheet(s, p)
        elif no == 8: layout_sheet(s, p)
        else: bom_sheet(s, p)
        c.showPage()
    c.save(); dxf(p)
    write_csv("wires.csv", ["wire", "from", "to", "AWG", "colour", "sheet.line", "protection", "channel", "live when panel off"],
              [(w["no"], w["a"], w["b"], w["awg"], w["colour"], num[w["rung"]], w["prot"], w["ch"] or "", "yes" if w["ext"] else "") for w in wires(p)])
    write_csv("terminals.csv", ["strip", "terminal", "panel side", "field side", "strip use"], terminal_rows(p))
    write_csv("bom.csv", ["tag", "description", "rating", "location"], bom_rows(p))
    write_csv("plc_io.csv", ["signal", "PLC pin", "sheet.line"], [(k, v, next(num[w["rung"]] for w in wires(p) if v in (w["a"], w["b"]))) for k, v in p.IO.items()])
    write_csv("single_faults.csv", ["fault", "demand", "still stops", "found by (* = product feature to confirm)"],
              [(r["fault"], r["demand"], "yes" if r["safe"] else "NO", r["found"]) for r in model.fault_table(p)])
    import calcs; calcs.write(p, Path(__file__).parent / "CALCS.md")
    print("wrote", ", ".join(sorted(f.name for f in OUT.iterdir())), "and CALCS.md;", len(wires(p)), "wires")


if __name__ == "__main__": main()
