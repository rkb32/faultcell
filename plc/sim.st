(* Simulated hardware and the independent motion monitor. Not part of the machine control. *)

(* Dual-channel safety relay with monitored manual reset: turns on when the button is RELEASED.
   Behaviour model only. *)
FUNCTION_BLOCK FB_SimRelay
VAR_INPUT  xCh1, xCh2, xResetBtn, xDrop : BOOL; END_VAR
VAR_OUTPUT xOn : BOOL; END_VAR
VAR xBtnOld, xArmed : BOOL; END_VAR
IF NOT (xCh1 AND xCh2) OR xDrop THEN
    xOn := FALSE;
    xArmed := FALSE;
ELSE
    IF xResetBtn AND NOT xBtnOld THEN xArmed := TRUE; END_IF
    IF NOT xResetBtn AND xBtnOld AND xArmed THEN xOn := TRUE; xArmed := FALSE; END_IF
END_IF
xBtnOld := xResetBtn;
END_FUNCTION_BLOCK

(* Servo axis. rPhys is where the pallet really is; the encoder can disagree after a slip. *)
FUNCTION_BLOCK FB_SimAxis
VAR_INPUT  xPower, xJam, xSlip : BOOL; END_VAR
VAR_OUTPUT rPhys : LREAL := 300.0; END_VAR
VAR
    rShift, rSetPos, rSetVel, rWant, rDist, rStep : LREAL;
    xSlipOld, xInit : BOOL;
END_VAR
VAR CONSTANT cAcc : LREAL := 2000.0; cCoast : LREAL := 5000.0; END_VAR
IF NOT xInit THEN
    (* After power-up the encoder has no reference *)
    rShift := 37.0;
    rSetPos := rPhys - rShift;
    xInit := TRUE;
END_IF
IF xSlip AND NOT xSlipOld THEN
    rShift := rShift + 80.0;
    rSetPos := rSetPos - 80.0;
END_IF
xSlipOld := xSlip;

AxisSts.xEnabled := xPower AND AxisCmd.xEnable;
IF AxisCmd.xSetZero THEN
    rShift := rPhys;
    rSetPos := 0.0;
END_IF

IF AxisSts.xEnabled THEN
    rWant := 0.0;
    IF AxisCmd.nMode = E_AxisMode.VELOCITY THEN
        rWant := AxisCmd.rVel;
    ELSIF AxisCmd.nMode = E_AxisMode.MOVE_ABS THEN
        rDist := AxisCmd.rTarget - rSetPos;
        rWant := MIN(MIN(AxisCmd.rVel, SQRT(1.6 * cAcc * ABS(rDist))), ABS(rDist) / cTs);
        IF rDist < 0.0 THEN rWant := -rWant; END_IF
    END_IF
    IF AxisCmd.nMode = E_AxisMode.MOVE_ABS AND ABS(rDist) < 0.2 THEN
        rSetVel := rWant;
    ELSE
        rSetVel := LIMIT(rSetVel - cAcc * cTs, rWant, rSetVel + cAcc * cTs);
    END_IF
    rSetPos := rSetPos + rSetVel * cTs;
    rStep := (rSetPos - (rPhys - rShift)) * 0.7;
ELSE
    (* Power removed: the axis brakes to rest and the setpoint follows it *)
    rSetVel := LIMIT(AxisSts.rVel - cCoast * cTs, 0.0, AxisSts.rVel + cCoast * cTs);
    rStep := rSetVel * cTs;
END_IF
IF xJam THEN rStep := 0.0; END_IF
rPhys := rPhys + rStep;
AxisSts.rVel := rStep / cTs;
AxisSts.rPos := rPhys - rShift;
IF NOT AxisSts.xEnabled THEN rSetPos := AxisSts.rPos; rSetVel := AxisSts.rVel; END_IF
AxisSts.rFollowErr := rSetPos - AxisSts.rPos;
AxisSts.xInPos := AxisSts.xEnabled AND ABS(AxisSts.rVel) < cStandstill;
END_FUNCTION_BLOCK

(* Robot. rPath is where the arm really is: 0 = home, 1 = at the pallet or chute. Behaviour model only.
   The safety relay is wired to the robot itself, so it stops even if the PLC keeps xEnable on. *)
FUNCTION_BLOCK FB_SimRobot
VAR_INPUT  xSafetyOk, xFaultCause, xStall, xDropPart : BOOL; END_VAR
VAR_OUTPUT xMoving, xAway : BOOL; rPath : LREAL; END_VAR
VAR nProg : DINT; xOut, xStartOld, xGo, xEarly : BOOL; rVel, rDist, rWant : LREAL; fbMinRun : FB_Delay; END_VAR
VAR CONSTANT cVel : LREAL := 2.0; cAcc : LREAL := 10.0; cBrake : LREAL := 20.0; END_VAR
IF NOT xSafetyOk OR xFaultCause THEN
    RobotSts.xFault := TRUE;
ELSIF RobotCmd.xFaultReset THEN
    RobotSts.xFault := FALSE;
END_IF
RobotSts.xReady := RobotCmd.xEnable AND NOT RobotCmd.xHold AND NOT RobotSts.xFault;
IF xDropPart THEN RobotSts.xGripOk := FALSE; END_IF

IF RobotSts.xFault OR NOT RobotCmd.xEnable THEN
    nProg := 0;                       (* the program is aborted, the arm stays where it is *)
    RobotSts.xDone := FALSE;
ELSIF RobotCmd.nProgram = 0 THEN
    RobotSts.xDone := FALSE;
ELSIF RobotCmd.xStart AND NOT xStartOld AND RobotSts.xReady AND nProg = 0 AND NOT RobotSts.xDone THEN
    nProg := RobotCmd.nProgram;
    xOut := nProg <> E_RobotProg.GO_HOME;
END_IF
xStartOld := RobotCmd.xStart;

(* The robot program checks the gripper while it carries a part, and ends without done if the part is gone *)
xEarly := NOT RobotSts.xGripOk AND ((nProg = E_RobotProg.PICK AND NOT xOut)
          OR ((nProg = E_RobotProg.PLACE_GOOD OR nProg = E_RobotProg.PLACE_REJECT) AND xOut));
IF xEarly THEN nProg := 0; END_IF

xGo := nProg <> 0 AND RobotSts.xReady AND NOT xStall;
fbMinRun(xIn := nProg <> 0, rTime := 0.1);
IF xGo THEN
    rDist := SEL(xOut, 0.0, 1.0) - rPath;
    rWant := MIN(MIN(cVel, SQRT(1.6 * cAcc * ABS(rDist))), ABS(rDist) / cTs);
    IF rDist < 0.0 THEN rWant := -rWant; END_IF
    rVel := LIMIT(rVel - cAcc * cTs, rWant, rVel + cAcc * cTs);
    IF ABS(rDist) < 0.02 THEN rVel := rWant; END_IF
ELSE
    rVel := LIMIT(rVel - cBrake * cTs, 0.0, rVel + cBrake * cTs);
END_IF
rPath := LIMIT(0.0, rPath + rVel * cTs, 1.0);

IF xGo AND xOut AND rPath > 0.999 THEN
    RobotSts.xGripOk := nProg = E_RobotProg.PICK AND NOT xDropPart;   (* grip, or release at the chute *)
    xOut := FALSE;
ELSIF xGo AND NOT xOut AND rPath < 0.001 AND fbMinRun.xQ THEN
    IF nProg = E_RobotProg.GO_HOME THEN RobotSts.xGripOk := FALSE; END_IF
    rPath := 0.0;
    rVel := 0.0;
    nProg := 0;
    RobotSts.xDone := TRUE;
END_IF
xMoving := ABS(rVel) > 0.01;
xAway := rPath > 0.01;
RobotSts.xRunning := nProg <> 0;
RobotSts.xAtHome := NOT xAway;
RobotSts.xMoving := xMoving;
RobotSts.xAway := xAway;
RobotSts.nProgramEcho := RobotCmd.nProgram;
IF NOT RobotSts.xReady THEN RobotSts.nProgramEcho := 0; END_IF
END_FUNCTION_BLOCK

(* Camera: trigger -> busy for 0.15 s -> done with results until the trigger drops *)
FUNCTION_BLOCK FB_SimVision
VAR_INPUT  xDead, xNoRead, xReject : BOOL; END_VAR
VAR fbExposure : FB_Delay; xTrigOld, xBusy : BOOL; nPart : DINT; END_VAR
IF xDead THEN
    xBusy := FALSE;
    VisionSts.xDone := FALSE;
ELSIF VisionCmd.xTrigger AND NOT xTrigOld THEN
    xBusy := TRUE;
ELSIF NOT VisionCmd.xTrigger THEN
    VisionSts.xDone := FALSE;
END_IF
xTrigOld := VisionCmd.xTrigger AND NOT xDead;
fbExposure(xIn := xBusy, rTime := 0.15);
IF fbExposure.xQ THEN
    xBusy := FALSE;
    nPart := nPart + 1;
    VisionSts.nCode := SEL(xNoRead, 10000 + nPart, 0);
    VisionSts.xPass := NOT xNoRead AND NOT xReject;
    VisionSts.rX := DINT_TO_LREAL(nPart MOD 7 - 3) * 0.4;
    VisionSts.rY := DINT_TO_LREAL(nPart MOD 5 - 2) * 0.3;
    VisionSts.rAngle := DINT_TO_LREAL(nPart MOD 3 - 1) * 1.5;
    VisionSts.nRequest := VisionCmd.nRequest;
    VisionSts.xDone := TRUE;
END_IF
VisionSts.xReady := NOT xDead;
VisionSts.xBusy := xBusy;
END_FUNCTION_BLOCK

(* Watches the real speed of the axis and the arm. Does not use any decision made by FB_Cell except the
   state it reports. EXECUTE, robot homing and jog only count as allowed after a fresh press of their button,
   and a jog press only counts while the safety relay is on. So a stuck button is caught. *)
FUNCTION_BLOCK FB_MotionMonitor
VAR_INPUT xStartBtn, xHomeBtn, xJogBtn, xRobotMoving, xRobotAway : BOOL; END_VAR   (* buttons sampled before FB_Cell clears them *)
VAR
    xAuto, xStateOk, xRobotOk, xAxisMoves, xBtnOld, xHomeBtnOld, xJogBtnOld, xStarted, xHomeStarted, xJogStarted : BOOL;
    fbRest, fbRobotRest, fbSafe : FB_Delay;
    eCause : E_Violation;
END_VAR
IF xStartBtn AND NOT xBtnOld THEN xStarted := TRUE;
ELSIF Hmi.nState <> E_State.EXECUTE THEN xStarted := FALSE; END_IF
xBtnOld := xStartBtn;
IF xHomeBtn AND NOT xHomeBtnOld THEN xHomeStarted := TRUE;
ELSIF NOT Hmi.xRobotHoming THEN xHomeStarted := FALSE; END_IF
xHomeBtnOld := xHomeBtn;
IF NOT Di.xRelayOn OR NOT xJogBtn THEN xJogStarted := FALSE;
ELSIF NOT xJogBtnOld THEN xJogStarted := TRUE; END_IF
xJogBtnOld := xJogBtn;

xAuto := (Hmi.nState = E_State.EXECUTE AND xStarted) OR Hmi.nState = E_State.STOPPING
      OR Hmi.nState = E_State.ABORTING;
xStateOk := xAuto OR (Hmi.nState = E_State.STOPPED AND Hmi.xHoming)
         OR ((Hmi.nState = E_State.STOPPED OR Hmi.nState = E_State.ABORTED)
             AND xJogStarted);
xRobotOk := xAuto OR (Hmi.nState = E_State.STOPPED AND Hmi.xRobotHoming AND xHomeStarted);
fbRest(xIn := NOT xStateOk, rTime := cStopGrace);
fbRobotRest(xIn := NOT xRobotOk, rTime := cStopGrace);
fbSafe(xIn := NOT Di.xRelayOn, rTime := cStopGrace);

xAxisMoves := ABS(AxisSts.rVel) > cStandstill;
eCause := E_Violation.NONE;
IF xAxisMoves AND xRobotAway THEN eCause := E_Violation.BOTH_IN_AREA; END_IF
IF xRobotMoving AND (fbRobotRest.xQ OR fbSafe.xQ) THEN eCause := E_Violation.ROBOT_MOVED; END_IF
IF xAxisMoves AND (fbRest.xQ OR fbSafe.xQ) THEN eCause := E_Violation.AXIS_MOVED; END_IF
IF eCause <> E_Violation.NONE AND NOT Mon.xViolation THEN
    Mon.xViolation := TRUE;
    Mon.nState := Hmi.nState;
    Mon.rVel := AxisSts.rVel;
    Mon.nCause := eCause;
END_IF
END_FUNCTION_BLOCK

PROGRAM MAIN
VAR
    fbRelay : FB_SimRelay;
    fbAxis  : FB_SimAxis;
    fbCell  : FB_Cell;
    fbMon   : FB_MotionMonitor;
    xStartBtn, xHomeBtn : BOOL;
    fbRobotSim : FB_SimRobot;
    fbRobotLink : FB_RobotLink;
    fbCamera   : FB_SimVision;
    fbPanel    : FB_PanelLogic;   (* made from ladder/panel.rungs; real ladder in TwinCAT *)
    xJogBtn    : BOOL;
END_VAR
IF Sim.xGateLocked THEN Sim.xGateOpen := TRUE; END_IF
fbRelay(xCh1 := NOT Sim.xEStopPressed AND NOT Sim.xGateOpen,
        xCh2 := NOT Sim.xEStopPressed AND NOT Sim.xGateOpen,
        xResetBtn := Sim.xRelayResetBtn, xDrop := Sim.xRelayDrop);
IF (Sim.xPersonInside AND fbRelay.xOn) OR (Sim.xHandsInside AND NOT Sim.xGateLocked) THEN Sim.xExposed := TRUE; END_IF
Di.xEStopOk    := NOT Sim.xEStopPressed AND NOT Sim.xEStopWire;
Di.xGateClosed := NOT Sim.xGateOpen AND NOT Sim.xGateSwitch;
Di.xRelayOn    := fbRelay.xOn;
IF Sim.xMotorShort AND AxisSts.xEnabled THEN Sim.xBreakerTrip := TRUE; END_IF
Di.xBreakerOk  := NOT Sim.xBreakerTrip;
Di.xLimitPosOk := fbAxis.rPhys < 1000.0 AND NOT Sim.xLimitWire;
Di.xLimitNegOk := fbAxis.rPhys > -30.0;
Di.xHomeSwitch := fbAxis.rPhys <= 0.0 AND NOT Sim.xHomeSwitchBroken;
Di.xResetBtn   := Sim.xRelayResetBtn;

(* Before anything reads RobotSts: a silent external robot is faulted and not at home *)
fbRobotLink(xExternal := Sim.xRobotExternal);
IF Sim.xHomeSignalLost THEN RobotSts.xAtHome := FALSE; END_IF

(* Drive permit, stack light, horn and reset lamp. Uses the machine state of the previous scan *)
fbPanel(xEStopOk := Di.xEStopOk, xGateClosed := Di.xGateClosed, xRelayOn := Di.xRelayOn, xBreakerOk := Di.xBreakerOk,
        xResetBtn := Di.xResetBtn, xFault := Hmi.nFirstOut <> 0, xExecute := Hmi.nState = E_State.EXECUTE,
        xIdle := Hmi.nState = E_State.IDLE, xHornAck := Hmi.xCmdClear, xRobotHome := RobotSts.xAtHome,
        xAxisAtPick := AxisSts.xInPos AND ABS(AxisSts.rPos - cPosA) < cParkWindow);
Light.xRed := fbPanel.xRed;
Light.xAmber := fbPanel.xAmber;
Light.xGreen := fbPanel.xGreen;
Light.xHorn := fbPanel.xHorn;
Light.xResetLamp := fbPanel.xResetLamp;

xStartBtn := Hmi.xCmdStart;
xHomeBtn := Hmi.xCmdRobotHome;
xJogBtn := Hmi.xJogPos OR Hmi.xJogNeg;
fbCell(xMovePermit := fbPanel.xMovePermit, xRobotPermit := fbPanel.xRobotPermit);
fbAxis(xPower := fbPanel.xAxisPermit AND NOT Sim.xDriveDead, xJam := Sim.xJam, xSlip := Sim.xSlip);
IF Sim.xDriveNoStop AND AxisSts.xEnabled
   AND (Hmi.nState = E_State.STOPPING OR Hmi.nState = E_State.ABORTING) THEN AxisSts.rVel := 5.0; END_IF
IF NOT Sim.xRobotExternal THEN
    fbRobotSim(xSafetyOk := Di.xRelayOn, xFaultCause := Sim.xRobotFault, xStall := Sim.xRobotStall,
               xDropPart := Sim.xPartDrop);
END_IF
IF Sim.xHomeSignalLost THEN RobotSts.xAtHome := FALSE; END_IF   (* the simulated robot has just written it *)
IF NOT Sim.xVisionExternal THEN
    fbCamera(xDead := Sim.xVisionDead, xNoRead := Sim.xVisionNoRead OR Sim.xBadLabels, xReject := Sim.xVisionReject);
END_IF
fbMon(xStartBtn := xStartBtn, xHomeBtn := xHomeBtn, xJogBtn := xJogBtn, xRobotMoving := RobotSts.xMoving, xRobotAway := RobotSts.xAway);
END_PROGRAM
