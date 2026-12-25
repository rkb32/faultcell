"""The ONLY source for the faultcell control panel: drawings, wire list, terminal plan, BOM, calculations,
layout and CAD are all generated from this file. Pure data, no imports.

Design exercise. Ratings marked "example" are placeholders, not a chosen product. Not a validated safety function.

Circuit text:  "X24:1 -300- ES1:31/32 -501- X1:1 -501- DI1:1"
  DEV:PIN        one connection point          DEV:IN/OUT   a two-pole element in series (contact, coil, fuse)
  -NUMBER-       a wire. Same number = same electrical node. Optional -NUMBER/AWG/COLOUR/PROTECTION- overrides the default.
"""

META = dict(project="faultcell servo transfer cell", rev="A", date="2026-12-24",
            supply="480 V 3-phase 60 Hz + PE", control="24 V DC, 0 V bonded to PE at one point",
            note="DESIGN EXERCISE - NOT VALIDATED - NOT FOR CONSTRUCTION")

# loc: panel = on the backplate, door = panel door, field = on the machine
# kind picks the symbol. w,h,d in mm, heat in W, i24 = 24 V load in A, sccr in kA (power circuit only)
DEVICES = {
    "SUPPLY": dict(desc="Plant feeder, 20 A upstream protection (by others)", loc="field", kind="source"),
    "CB1":  dict(desc="Main circuit breaker 3P with door-interlocked, lockable handle", rating="15 A, 480 V (example)",
                 loc="panel", kind="breaker", w=90, h=130, d=90, heat=4, sccr=14, trip=15),
    "TB1":  dict(desc="Power distribution block 3P", rating="65 A, 600 V (example)", loc="panel", kind="block",
                 w=60, h=80, d=50, heat=1, sccr=10),
    "CB2":  dict(desc="Motor-protective breaker 3P with 1 NO auxiliary contact", rating="4-6.3 A, set 5.0 A (example)",
                 loc="panel", kind="breaker", w=45, h=100, d=80, heat=5, sccr=5, trip=5.0),
    "FU1":  dict(desc="Fuse holder 3P, Class CC", rating="3 A fuses (example)", loc="panel", kind="fuse",
                 w=54, h=80, d=65, heat=2, sccr=200, trip=3),
    "DRV1": dict(desc="Servo drive, 3-phase input, dual-channel STO, EtherCAT", rating="1.5 kW, 4.0 A input (example)",
                 loc="panel", kind="box", w=70, h=180, d=190, heat=45, i24=1.0, sccr=5, gap=40),
    "M1":   dict(desc="Servo motor, transfer axis, absolute encoder", rating="1.5 kW, 3.0 A (example)", loc="field", kind="motor"),
    "PS1":  dict(desc="Power supply, 3-phase in, 24 V DC out, current limited", rating="10 A, 240 W (example)",
                 loc="panel", kind="box", w=65, h=125, d=125, heat=20, sccr=5, gap=40),
    "FU11": dict(desc="Fuse terminal", rating="2 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=2),
    "FU12": dict(desc="Fuse terminal", rating="3 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=3),
    "FU13": dict(desc="Fuse terminal", rating="3 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=3),
    "FU14": dict(desc="Fuse terminal", rating="2 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=2),
    "FU15": dict(desc="Fuse terminal", rating="3 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=3),
    "FU16": dict(desc="Fuse terminal", rating="2 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=2),
    "FU17": dict(desc="Fuse terminal", rating="3 A", loc="panel", kind="fuse", w=8.2, h=75, d=60, heat=0.3, trip=3),
    "PLC1": dict(desc="PLC controller, EtherCAT master, 2 x Ethernet", rating="24 V DC (example)", loc="panel", kind="box",
                 w=100, h=100, d=90, heat=12, i24=1.0),
    "DI1":  dict(desc="Digital input card, 8 channels, 24 V DC", rating="machine inputs", loc="panel", kind="card",
                 w=24, h=100, d=70, heat=1, i24=0.05),
    "DI2":  dict(desc="Digital input card, 16 channels, 24 V DC", rating="robot and camera inputs", loc="panel", kind="card",
                 w=24, h=100, d=70, heat=1.5, i24=0.10),
    "DO1":  dict(desc="Digital output card, 16 channels, 24 V DC, 0.5 A", rating="robot, camera, stack light", loc="panel",
                 kind="card", w=24, h=100, d=70, heat=2, i24=0.10),
    "SW1":  dict(desc="Ethernet switch, 8 ports", rating="24 V DC (example)", loc="panel", kind="box",
                 w=50, h=100, d=90, heat=5, i24=0.30),
    "HMI1": dict(desc="Operator panel, 12 inch", rating="24 V DC (example)", loc="door", kind="box",
                 w=310, h=230, d=60, heat=15, i24=1.2),
    "SR1":  dict(desc="Safety relay, 2 separate dual-channel inputs, cross-fault detection, monitored manual reset, 3 NO",
                 rating="category and PL per chosen product", loc="panel", kind="box", w=23, h=110, d=115, heat=3, i24=0.15),
    "K1":   dict(desc="Safety contactor relay, force-guided, 2 NO + 1 NC", rating="24 V DC coil (example)", loc="panel",
                 kind="coil", w=45, h=80, d=80, heat=3, i24=0.13),
    "K2":   dict(desc="Safety contactor relay, force-guided, 2 NO + 1 NC", rating="24 V DC coil (example)", loc="panel",
                 kind="coil", w=45, h=80, d=80, heat=3, i24=0.13),
    "ES1":  dict(desc="E-stop button, latching, 3 direct-opening NC contacts", loc="field", kind="contact"),
    "GS1":  dict(desc="Guard gate interlock switch, 3 NC contacts (closed = gate shut)", loc="field", kind="contact"),
    "PB1":  dict(desc="Safety reset button, blue, illuminated, outside the guard, 2 NO", loc="field", kind="contact", i24=0.02),
    "LS1":  dict(desc="Overtravel limit switch, positive end, 1 NC", loc="field", kind="contact"),
    "LS2":  dict(desc="Overtravel limit switch, negative end, 1 NC", loc="field", kind="contact"),
    "PRX1": dict(desc="Home proximity sensor, 3-wire PNP, NO", loc="field", kind="box", i24=0.02),
    "RC1":  dict(desc="Robot controller (own supply and disconnect)", loc="field", kind="box", i24=0.10),
    "CAM1": dict(desc="Smart camera with ring light", loc="field", kind="box", i24=1.5),
    "SL1":  dict(desc="Stack light red/amber/green with horn", loc="field", kind="box", i24=0.25),
}

# Terminal strips: count, width per terminal, circuit
STRIPS = {
    "XPE": dict(n=8,  pitch=8.2, desc="Protective earth", bridged=True),
    "X0":  dict(n=20, pitch=5.2, desc="0 V distribution", bridged=True),
    "X24": dict(n=10, pitch=5.2, desc="+24 V field supply, fused by FU14", bridged=True),
    "X1":  dict(n=8,  pitch=5.2, desc="Machine inputs"),
    "X2":  dict(n=10, pitch=6.2, desc="Safety circuit (yellow covers)"),
    "X3":  dict(n=20, pitch=5.2, desc="Robot interface. 1-4 are powered by the robot: ORANGE"),
    "X4":  dict(n=12, pitch=5.2, desc="Camera and stack light"),
}

# Connection points joined without a wire (insertion bridges, internal links)
BRIDGES = [
    ["DRV1:PE", "DRV1:PEM"],
    ["TB1:L1", "TB1:L1a", "TB1:L1b"], ["TB1:L2", "TB1:L2a", "TB1:L2b"], ["TB1:L3", "TB1:L3a", "TB1:L3b"],
    ["FU11:1", "FU12:1", "FU13:1", "FU14:1", "FU15:1", "FU16:1", "FU17:1"],
    ["X24S:1", "X24S:2", "X24S:3", "X24S:4", "X24S:5", "X24S:6"],
]
STRIPS["X24S"] = dict(n=6, pitch=5.2, desc="+24 V safety supply, fused by FU16", bridged=True)

# Contacts for the logic checks: device, in, out, type. NC = closed when healthy.
CONTACTS = [
    ("ES1", "11", "12", "NC"), ("ES1", "21", "22", "NC"), ("ES1", "31", "32", "NC"),
    ("GS1", "11", "12", "NC"), ("GS1", "21", "22", "NC"), ("GS1", "31", "32", "NC"),
    ("PB1", "13", "14", "NO"), ("PB1", "23", "24", "NO"), ("LS1", "11", "12", "NC"), ("LS2", "11", "12", "NC"),
    ("SR1", "13", "14", "NO"), ("SR1", "23", "24", "NO"), ("SR1", "33", "34", "NO"),
    ("K1", "13", "14", "NO"), ("K1", "33", "34", "NO"), ("K1", "21", "22", "NC"),
    ("K2", "13", "14", "NO"), ("K2", "33", "34", "NO"), ("K2", "21", "22", "NC"),
    ("CB2", "13", "14", "NO"),
]
# Healthy machine = these energised contacts are closed, so their NO contact reads TRUE when healthy
ENERGISED_WHEN_HEALTHY = {"SR1", "K1", "K2", "CB2"}

PAGES = {
    1: "Power distribution", 2: "24 V DC distribution", 3: "Safety circuit",
    4: "PLC inputs - machine", 5: "PLC inputs - robot and camera", 6: "PLC outputs",
    7: "Terminal plan", 8: "Panel layout", 9: "Bill of materials and cables",
}

# (page, channel, protection device, default AWG, default colour, comment, circuit)
# channel A / B marks the two safety channels. ext = powered from outside the panel.
C = []
def _c(page, prot, awg, colour, note, text, ch=None, ext=False, length=2.0, bond=False):
    C.append(dict(page=page, prot=prot, awg=awg, colour=colour, note=note, text=text, ch=ch, ext=ext, length=length, bond=bond))

for p, (a, b) in enumerate((("1", "2"), ("3", "4"), ("5", "6")), 1):
    _c(1, "SUPPLY", 12, "BLK", f"Phase L{p} in, straight to the disconnect",
       f"SUPPLY:L{p} -L{p}- CB1:{a}/{b} -10{p}/14/BLK/CB1- TB1:L{p}")
for p, (a, b) in enumerate((("1", "2"), ("3", "4"), ("5", "6")), 1):
    _c(1, "CB1", 14, "BLK", f"Drive supply and motor, phase {p}",
       f"TB1:L{p}a -10{p}- CB2:{a}/{b} -11{p}- DRV1:L{p}/{'UVW'[p-1]} -12{p}- M1:{'UVW'[p-1]}", length=10)
for p, (a, b) in enumerate((("1", "2"), ("3", "4"), ("5", "6")), 1):
    _c(1, "CB1", 14, "BLK", f"24 V supply primary, phase {p}", f"TB1:L{p}b -10{p}- FU1:{a}/{b} -13{p}- PS1:L{p}")
_c(1, "SUPPLY", 12, "GRN/YEL", "Protective earth in", "SUPPLY:PE -PE- XPE:1")
_c(1, "SUPPLY", 12, "GRN/YEL", "Drive and motor frame", "XPE:2 -PE- DRV1:PE")
_c(1, "SUPPLY", 12, "GRN/YEL", "Motor frame, in the motor cable", "DRV1:PEM -PE- M1:PE")
_c(1, "SUPPLY", 12, "GRN/YEL", "Power supply frame", "XPE:3 -PE- PS1:PE")
_c(1, "SUPPLY", 12, "GRN/YEL", "0 V bonded to earth, one point only", "XPE:4 -0V- X0:1", bond=True)

_c(2, "PS1", 14, "BLU", "24 V out to the fuse row", "PS1:+ -200- FU11:1")
_c(2, "PS1", 14, "WHT/BLU", "0 V", "PS1:- -0V- X0:2")
_c(2, "FU11", 18, "BLU", "PLC controller and cards", "FU11:1/2 -201- PLC1:24V")
_c(2, "FU12", 18, "BLU", "Servo drive control power", "FU12:1/2 -202- DRV1:24V")
_c(2, "FU13", 18, "BLU", "Operator panel", "FU13:1/2 -203- HMI1:24V")
_c(2, "FU13", 18, "BLU", "Ethernet switch", "HMI1:24V -203- SW1:24V")
_c(2, "FU14", 18, "BLU", "Field inputs and robot outputs", "FU14:1/2 -204- X24:10")
_c(2, "FU15", 18, "BLU", "PLC output card load supply", "FU15:1/2 -205- DO1:L+")
_c(2, "FU16", 18, "BLU", "Safety circuit supply", "FU16:1/2 -206- X24S:1")
_c(2, "FU17", 16, "BLU", "Camera and light", "FU17:1/2 -207- X4:1 -207- CAM1:24V", length=20)
for i, (pin, what) in enumerate((("PLC1:0V", "PLC controller"), ("DRV1:0V", "Servo drive"), ("HMI1:0V", "Operator panel"),
                                 ("SW1:0V", "Ethernet switch"), ("DI1:M", "Input card 1"), ("DI2:M", "Input card 2"),
                                 ("DO1:M", "Output card")), 3):
    _c(2, "PS1", 14, "WHT/BLU", f"0 V {what}", f"X0:{i} -0V- {pin}")
_c(2, "PS1", 14, "WHT/BLU", "0 V camera", "X0:10 -0V- CAM1:0V", length=20)

_c(3, "FU16", 18, "BLU", "Safety relay supply", "X24S:2 -206- SR1:A1/A2 -0V/18/WHT:BLU- X0:11")
# E-stop and gate have their own input pairs. In series, one device can hide a fault in the other (ISO/TR 24119).
_c(3, "FU16", 18, "BLU", "E-stop, channel A", "SR1:S11 -301- X2:1 -301- ES1:11/12 -302- X2:2 -302- SR1:S12", ch="A", length=15)
_c(3, "FU16", 18, "BLU", "E-stop, channel B", "SR1:S21 -311- X2:3 -311- ES1:21/22 -312- X2:4 -312- SR1:S22", ch="B", length=15)
_c(3, "FU16", 18, "BLU", "Guard gate, channel A", "SR1:S31 -303- X2:5 -303- GS1:11/12 -304- X2:6 -304- SR1:S32", ch="A", length=15)
_c(3, "FU16", 18, "BLU", "Guard gate, channel B", "SR1:S41 -313- X2:7 -313- GS1:21/22 -314- X2:8 -314- SR1:S42", ch="B", length=15)
_c(3, "FU16", 18, "BLU", "Monitored reset in series with both feedback contacts",
   "SR1:Y1 -321- X2:9 -321- PB1:13/14 -322- X2:10 -322- K1:21/22 -323- K2:21/22 -324- SR1:Y2", length=15)
_c(3, "FU16", 18, "BLU", "Channel A output", "X24S:3 -206- SR1:13/14 -331- K1:A1/A2 -0V/18/WHT:BLU- X0:12", ch="A")
_c(3, "FU16", 18, "BLU", "Channel B output", "X24S:4 -206- SR1:23/24 -341- K2:A1/A2 -0V/18/WHT:BLU- X0:13", ch="B")
_c(3, "FU16", 18, "BLU", "Safe torque off, channel A", "X24S:5 -206- K1:13/14 -332- DRV1:STO1", ch="A")
_c(3, "FU16", 18, "BLU", "Safe torque off, channel B", "X24S:6 -206- K2:13/14 -342- DRV1:STO2", ch="B")
_c(3, "FU16", 18, "WHT/BLU", "Safe torque off common", "DRV1:STO0 -0V- X0:14")
_c(3, "RC1", 18, "ORG", "Robot fence stop, channel A. Live when the panel is OFF",
   "RC1:FEN1 -351- X3:1 -351- K1:33/34 -352- X3:2 -352- RC1:FEN2", ch="A", ext=True, length=15)
_c(3, "RC1", 18, "ORG", "Robot fence stop, channel B. Live when the panel is OFF",
   "RC1:FEN3 -361- X3:3 -361- K2:33/34 -362- X3:4 -362- RC1:FEN4", ch="B", ext=True, length=15)

_c(4, "FU14", 18, "BLU", "Monitoring only, not the safety function", "X24:1 -204- ES1:31/32 -401- X1:1 -401- DI1:1", length=15)
_c(4, "FU14", 18, "BLU", "Monitoring only, not the safety function", "X24:2 -204- GS1:31/32 -402- X1:2 -402- DI1:2", length=15)
_c(4, "FU14", 18, "BLU", "Monitoring only, not the safety function", "X24:3 -204- SR1:33/34 -403- DI1:3")
_c(4, "FU14", 18, "BLU", "Closed while the breaker is on", "X24:4 -204- CB2:13/14 -404- DI1:4")
_c(4, "FU14", 18, "BLU", "Broken wire reads as overtravel", "X24:5 -204- LS1:11/12 -405- X1:3 -405- DI1:5", length=15)
_c(4, "FU14", 18, "BLU", "Broken wire reads as overtravel", "X24:6 -204- LS2:11/12 -406- X1:4 -406- DI1:6", length=15)
_c(4, "FU14", 18, "BLU", "Closes at the home position", "X24:7 -204- PRX1:1/4 -407- X1:5 -407- DI1:7", length=15)
_c(4, "FU14", 18, "BLU", "Reset button second contact, monitoring only", "X24:9 -204- PB1:23/24 -408- X1:6 -408- DI1:8", length=15)
_c(4, "FU14", 18, "WHT/BLU", "Sensor 0 V", "PRX1:3 -0V- X0:15", length=15)

_c(5, "FU14", 18, "BLU", "Supply for the robot's outputs", "X24:8 -204- RC1:DO+", length=15)
_c(5, "FU14", 18, "WHT/BLU", "Robot I/O common", "RC1:M -0V- X0:16", length=15)
ROBOT_IN = ["xReady", "xRunning", "xFault", "xAtHome", "xDone", "xGripOk"]
CAMERA_IN = ["xReady", "xBusy", "xDone", "xPass"]
for i, s in enumerate(ROBOT_IN, 1):
    _c(5, "FU14", 18, "BLU", "Robot to PLC", f"RC1:DO{i} -50{i}- X3:{4+i} -50{i}- DI2:{i}", length=15)
for i, s in enumerate(CAMERA_IN, 1):
    _c(5, "FU17", 18, "BLU", "Camera to PLC", f"CAM1:OUT{i} -51{i}- X4:{1+i} -51{i}- DI2:{6+i}", length=20)

ROBOT_OUT = ["xEnable", "xHold", "xFaultReset", "xStart", "nProgram.0", "nProgram.1", "nProgram.2"]
for i, s in enumerate(ROBOT_OUT, 1):
    _c(6, "FU15", 18, "BLU", "PLC to robot", f"DO1:{i} -60{i}- X3:{10+i} -60{i}- RC1:DI{i}", length=15)
_c(6, "FU15", 18, "BLU", "PLC to camera", "DO1:8 -608- X4:6 -608- CAM1:TRIG", length=20)
for i, (pin, what) in enumerate((("R", "Red: aborted"), ("A", "Amber: stopped or resetting"), ("G", "Green: running"),
                                 ("H", "Horn: before start")), 9):
    _c(6, "FU15", 18, "BLU", what, f"DO1:{i} -{600+i}- X4:{i-2} -{600+i}- SL1:{pin}", length=10)
_c(6, "FU15", 18, "BLU", "Reset lamp", "DO1:13 -613- X4:11 -613- PB1:X1", length=15)
_c(6, "FU15", 18, "WHT/BLU", "Reset lamp 0 V", "PB1:X2 -0V- X0:19", length=15)
_c(6, "FU15", 18, "WHT/BLU", "Stack light 0 V", "SL1:M -0V- X0:17", length=10)

# What the safety circuit must do. Checked by simulating the wiring, one fault at a time.
SAFETY = dict(
    loops=[("SR1:S11", "SR1:S12", "ES1"), ("SR1:S21", "SR1:S22", "ES1"), ("SR1:S31", "SR1:S32", "GS1"), ("SR1:S41", "SR1:S42", "GS1")],
    demands=["ES1", "GS1"], reset=("SR1:Y1", "SR1:Y2", "PB1"), relays=["K1", "K2"],
    sto=["DRV1:STO1", "DRV1:STO2"], robot=[("RC1:FEN1", "RC1:FEN2"), ("RC1:FEN3", "RC1:FEN4")],
    plus="X24S:1", zero="X0:1", shared_wires=["206", "0V"],
)

# Pins that exist on each part (contacts and strips are listed above)
PINS = {
    "SUPPLY": "L1 L2 L3 PE", "CB1": "1 2 3 4 5 6", "TB1": "L1 L2 L3 L1a L1b L2a L2b L3a L3b", "CB2": "1 2 3 4 5 6 13 14",
    "FU1": "1 2 3 4 5 6", "DRV1": "L1 L2 L3 U V W PE PEM 24V 0V STO1 STO2 STO0", "M1": "U V W PE", "PS1": "L1 L2 L3 PE + -",
    "PLC1": "24V 0V", "SW1": "24V 0V", "HMI1": "24V 0V", "PRX1": "1 3 4", "SL1": "R A G H M",
    "SR1": "A1 A2 S11 S12 S21 S22 S31 S32 S41 S42 Y1 Y2 13 14 23 24 33 34", "K1": "A1 A2 13 14 33 34 21 22", "K2": "A1 A2 13 14 33 34 21 22",
    "RC1": "FEN1 FEN2 FEN3 FEN4 DO+ M DO1 DO2 DO3 DO4 DO5 DO6 DI1 DI2 DI3 DI4 DI5 DI6 DI7", "CAM1": "24V 0V OUT1 OUT2 OUT3 OUT4 TRIG",
    "ES1": "11 12 21 22 31 32", "GS1": "11 12 21 22 31 32", "PB1": "13 14 23 24 X1 X2", "LS1": "11 12", "LS2": "11 12",
    "DI1": "M " + " ".join(map(str, range(1, 9))), "DI2": "M " + " ".join(map(str, range(1, 17))),
    "DO1": "L+ M " + " ".join(map(str, range(1, 17))),
}
PINS.update({f"FU{n}": "1 2" for n in range(11, 18)})

# 24 V load carried by each fuse
LOADS = {"FU11": ["PLC1", "DI1", "DI2"], "FU12": ["DRV1"], "FU13": ["HMI1", "SW1"], "FU14": ["PRX1", "RC1"],
         "FU15": ["DO1", "SL1", "PB1"], "FU16": ["SR1", "K1", "K2"], "FU17": ["CAM1"]}
EXTERNAL_TRIP = {"SUPPLY": 20, "PS1": 15, "RC1": 2}   # SUPPLY and RC1: to be confirmed by the plant / robot maker

# PLC address of every signal. Di.* must match ST_Inputs in ../plc/types.st (checked).
IO = {
    "Di.xEStopOk": "DI1:1", "Di.xGateClosed": "DI1:2", "Di.xRelayOn": "DI1:3", "Di.xBreakerOk": "DI1:4",
    "Di.xLimitPosOk": "DI1:5", "Di.xLimitNegOk": "DI1:6", "Di.xHomeSwitch": "DI1:7", "Di.xResetBtn": "DI1:8",
}
IO.update({f"Robot.{s}": f"DI2:{i}" for i, s in enumerate(ROBOT_IN, 1)})
IO.update({f"Camera.{s}": f"DI2:{6+i}" for i, s in enumerate(CAMERA_IN, 1)})
IO.update({f"Robot.{s}": f"DO1:{i}" for i, s in enumerate(ROBOT_OUT, 1)})
IO.update({"Camera.xTrigger": "DO1:8", "Light.xRed": "DO1:9", "Light.xAmber": "DO1:10", "Light.xGreen": "DO1:11",
           "Light.xHorn": "DO1:12", "Light.xResetLamp": "DO1:13"})
CHANNELS = {"DI1": 8, "DI2": 16, "DO1": 16}
# Interface signals the PLC code must exchange, by direction
INTERFACE = {
    "robot_out": ["xEnable", "xHold", "xFaultReset", "xStart", "nProgram"], "robot_in": ROBOT_IN,
    "camera_out": ["xTrigger"], "camera_in": CAMERA_IN,
}

# Connection points that may take two wires (the part must be listed for two conductors of that size)
TWO_WIRES = {"HMI1:24V": "supply looped to the Ethernet switch"}

# Data cables: from, to, type
CABLES = [
    ("PLC1:X1", "DRV1:X1", "EtherCAT, shielded"), ("PLC1:X2", "SW1:1", "Ethernet"), ("HMI1:LAN", "SW1:2", "Ethernet"),
    ("CAM1:LAN", "SW1:3", "Ethernet, M12"), ("RC1:LAN", "SW1:4", "Ethernet"), ("M1:ENC", "DRV1:ENC", "Encoder, shielded, 10 m"),
]

# --- Layout, mm, origin = bottom left of the backplate ---
ENCLOSURE = dict(w=800, h=1000, d=300, plate_w=750, plate_h=950, wall=1.5, plate_t=3, colour="light grey")
DUCTS = [  # x, y, w, h (all 60 deep)
    (0, 0, 40, 950), (710, 0, 40, 950),
    (40, 910, 670, 40), (40, 600, 670, 40), (40, 400, 670, 40), (40, 200, 670, 40), (40, 0, 670, 40),
]
DUCT_DEPTH = 60
RAILS = {"R1": 775, "R2": 520, "R3": 320, "R4": 120}      # centre height of each 35 mm DIN rail
RAIL_X = (45, 705)
ROWS = {   # left edge x of each item; items are centred on the rail
    "R1": [("CB1", 60), ("TB1", 170), ("CB2", 260), ("FU1", 330), ("PS1", 430), ("DRV1", 560)],
    "R2": [("PLC1", 80), ("DI1", 182), ("DI2", 208), ("DO1", 234), ("SW1", 320)],
    "R3": [("FU11", 60), ("FU12", 68.2), ("FU13", 76.4), ("FU14", 84.6), ("FU15", 92.8), ("FU16", 101), ("FU17", 109.2),
           ("X0", 140), ("X24", 260), ("SR1", 420), ("K1", 480), ("K2", 540), ("X24S", 610)],
    "R4": [("XPE", 60), ("X1", 160), ("X2", 230), ("X3", 340), ("X4", 470)],
}
STRIP_H, STRIP_D = 60, 50
MIN_DUCT_GAP = 20       # mm between any part and a duct above or below, unless the part has its own "gap"
DOOR = {"HMI1": (245, 560)}   # x, y of the lower left corner on the door

# --- Calculation inputs ---
CALC = dict(
    drive_input_a=4.0, motor_fla=3.0, ps_input_a=0.6, volts=480,
    ps_out_a=10.0, ps_limit_a=15.0, ps_max_load=0.80, v24=24.0, drop_limit=0.05,
    ambient_c=40.0, inside_limit_c=55.0, k_steel=5.5,
    fault_transformer_kva=75, fault_transformer_z=0.05,
)

# --- Simple guarded cell for the CAD model, mm ---
CELL = dict(travel_a=100, travel_b=950, limit_neg=-30, limit_pos=1000, home=0,     # same numbers as ../plc/types.st
            pallet=(200, 200, 40), rail_h=800, fence_x=(-800, 1800), fence_y=(-500, 1700), fence_h=2000, fence_t=40, gate_x=(500, 1400),
            robot_xy=(475, 600), robot_reach=850, robot_base=300, fence_margin=100, panel_at=(-1800, -300))
