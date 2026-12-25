"""3D model of the panel and the guarded cell, from panel.py. Run in this folder:  freecadcmd cad.py
Writes STEP and FCStd files, reads the STEP back, and saves what it found for test_panel.py."""
import json, os, sys, traceback
sys.path.insert(0, os.getcwd())
import FreeCAD as App, Part
import model
V = App.Vector


def box(x, y, z, w, d, h): return Part.makeBox(w, d, h, V(x, y, z))


def panel_parts(p):
    """Back wall at y = 0, front towards -y, so seen from the front x runs left to right as on the layout sheet"""
    e, out = p.ENCLOSURE, []; w, h, d, t = e["w"], e["h"], e["d"], e["wall"]
    box = lambda x, y, z, bw, bd, bh: Part.makeBox(bw, bd, bh, V(x, -y - bd, z))
    shell = box(0, 0, 0, w, d, h).cut(box(t, t, t, w - 2 * t, d, h - 2 * t))        # open front
    ox, oz, y0 = (w - e["plate_w"]) / 2, (h - e["plate_h"]) / 2, t + e["plate_t"]
    out.append(("Enclosure", shell, (.75, .77, .8), .08)); out.append(("Backplate", box(ox, t, oz, e["plate_w"], e["plate_t"], e["plate_h"]), (.9, .9, .9), 1))
    for i, (x, y, dw, dh) in enumerate(p.DUCTS, 1): out.append((f"Duct{i}", box(x + ox, y0, y + oz, dw, p.DUCT_DEPTH, dh), (.62, .66, .72), 1))
    for n, y in p.RAILS.items(): out.append((f"Rail_{n}", box(p.RAIL_X[0] + ox, y0, y + oz - 17.5, p.RAIL_X[1] - p.RAIL_X[0], 7.5, 35), (.79, .72, .5), 1))
    for n, (x, y, bw, bh, bd) in model.boxes(p).items():
        out.append((n, box(x + ox, y0, y + oz, bw, bd, bh), (1, .85, .3) if n in ("SR1", "K1", "K2", "X2", "X24S") else (.45, .6, .85), 1))
    for n, (x, y) in p.DOOR.items():
        v = p.DEVICES[n]; out.append((n, box(x, d - v["d"], y, v["w"], v["d"], v["h"]), (.3, .5, .9), .35))
    return out


def cell_parts(p):
    c, e, out = p.CELL, p.ENCLOSURE, []; (x0, x1), (y0, y1), t, h = c["fence_x"], c["fence_y"], c["fence_t"], c["fence_h"]
    pw, pd, ph = c["pallet"]; zr = c["rail_h"]
    for s in (-1, 1): out.append((f"Conveyor_rail_{'A' if s < 0 else 'B'}", box(-150, s * 90 - 20, zr - 60, 1300, 40, 60), (.5, .5, .55), 1))
    for i, (x, y) in enumerate(((-150, -110), (-150, 70), (1110, -110), (1110, 70)), 1): out.append((f"Leg{i}", box(x, y, 0, 40, 40, zr - 60), (.5, .5, .55), 1))
    for n, x in (("Pallet_at_A", c["travel_a"]), ("Pallet_at_B", c["travel_b"])): out.append((n, box(x - pw / 2, -pd / 2, zr, pw, pd, ph), (.9, .6, .2), 1))
    for n, x in (("LS2_negative_limit", c["limit_neg"]), ("PRX1_home", c["home"]), ("LS1_positive_limit", c["limit_pos"])):
        out.append((n, box(x - 10, -150, zr - 60, 20, 30, 50), (.85, .1, .1), 1))
    rx, ry = c["robot_xy"]
    out.append(("Robot_base", Part.makeCylinder(120, c["robot_base"], V(rx, ry, 0)), (.95, .75, .1), 1))
    env = Part.makeSphere(c["robot_reach"], V(rx, ry, c["robot_base"])).common(box(rx - 2000, ry - 2000, 0, 4000, 4000, 4000))
    out.append(("Robot_envelope", env, (.95, .75, .1), .15))
    outer = box(x0, y0, 0, x1 - x0, y1 - y0, h).cut(box(x0 + t, y0 + t, -1, x1 - x0 - 2 * t, y1 - y0 - 2 * t, h + 2))
    gx0, gx1 = c["gate_x"]; opening = box(gx0, y0 - 1, 0, gx1 - gx0, t + 2, h)
    out.append(("Fence", outer.cut(opening), (.95, .85, .2), .1)); out.append(("Gate_GS1", box(gx0, y0, 0, gx1 - gx0, t, h), (.2, .7, .3), .3))
    px, py = c["panel_at"]; out.append(("Control_panel", box(px, py, 500, e["w"], e["d"], e["h"]), (.6, .63, .68), 1))
    return out


def save(name, parts):
    doc = App.newDocument(name); objs = []
    for n, s, col, a in parts:
        o = doc.addObject("Part::Feature", n); o.Shape = s; objs.append(o)
    doc.recompute(); doc.saveAs(f"out/{name}.FCStd"); Part.export(objs, f"out/{name}.step")


def bb(s): b = s.BoundBox; return [b.XMin, b.YMin, b.ZMin, b.XLength, b.YLength, b.ZLength]


def main():
    p = model.load(); view = {}
    bad = {k: v for k, v in model.check_all(p).items() if v}
    if bad: raise SystemExit(f"design checks failed: {bad}")
    for name, parts in (("panel", panel_parts(p)), ("cell", cell_parts(p))):
        save(name, parts)
        view[name] = [dict(name=n, color=col, alpha=a, mesh=[[list(v) for v in s.tessellate(8)[0]], s.tessellate(8)[1]]) for n, s, col, a in parts]
    back = Part.Shape(); back.read("out/panel.step"); cell = Part.Shape(); cell.read("out/cell.step")
    parts = {n: s for n, s, _, _ in cell_parts(p)}
    clash = [n for n, s in parts.items() if n not in ("Robot_envelope", "Fence", "Robot_base") and s.common(parts["Fence"]).Volume > 1]
    json.dump(dict(panel_step=[bb(s) for s in back.Solids], cell_step=[bb(s) for s in cell.Solids], plate_volume=dict((n, s) for n, s, _, _ in panel_parts(p))["Backplate"].Volume,
                   envelope_hits_fence=parts["Robot_envelope"].common(parts["Fence"]).Volume, clashes=clash), open("out/cad_check.json", "w"))
    json.dump(view, open("out/cad_view.json", "w"))
    print("CAD OK: panel solids", len(back.Solids), "cell solids", len(cell.Solids), "clashes with fence", clash,
          "envelope in fence mm3", round(parts["Robot_envelope"].common(parts["Fence"]).Volume))


try: main()
except BaseException: traceback.print_exc()
