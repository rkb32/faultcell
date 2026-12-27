"""An alarm with no Home step of its own, on an axis that lost its position. Recover using only the screen."""
import sys, time
sys.path.insert(0, r"C:\faultcell\repo\drill")
import screen_drill as s

plc = s.TwinCatPlc(s.ROOT / "plc/types.st")
with s.sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 1280, "height": 900})
    page, manual = ctx.new_page(), ctx.new_page()
    page.goto(s.URL + "/recovery")
    manual.goto(s.URL + "/manual")
    s.button(page, "Start").wait_for(timeout=60000)
    op = s.Operator(plc)
    plc.reset()
    time.sleep(3)
    for step in s.START_UP:
        s.do(step, page, manual, op)
    print("started", s.wait_running(plc, op, 2), flush=True)
    time.sleep(2)
    plc.write("Sim.xDriveNoStop", True)
    plc.write("Sim.xRobotFault", True)
    s.wait_for(lambda: plc.read("Hmi.nFirstOut"), "an alarm", 20)
    time.sleep(12)
    print("alarm", plc.read("Hmi.nFirstOut"), "homed", plc.read("Hmi.xHomed"), flush=True)
    steps = s.listed_steps(page)
    print("screen steps", steps, flush=True)
    page.screenshot(path=r"C:\faultcell\run\shots\home_step.png", full_page=True)
    op.settle()
    for step in steps:
        s.do(step, page, manual, op, [])
        print("did", step, flush=True)
    print("running again", s.wait_running(plc, op, 2), "exposed", plc.read("Sim.xExposed"),
          "violation", plc.read("Mon.xViolation"), flush=True)
    b.close()
