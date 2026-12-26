(* Control code. Reads Di, AxisSts and HMI commands. Writes AxisCmd and HMI status. *)

(* On-delay counted in task cycles, so tests give the same result every run *)
FUNCTION_BLOCK FB_Delay
VAR_INPUT  xIn : BOOL; rTime : LREAL; END_VAR
VAR_OUTPUT xQ : BOOL; END_VAR
VAR        rElapsed : LREAL; END_VAR
IF NOT xIn THEN
    rElapsed := 0.0;
ELSIF rElapsed < rTime THEN
    rElapsed := rElapsed + cTs;
END_IF
xQ := xIn AND rElapsed >= rTime;
END_FUNCTION_BLOCK

(* Latches every fault and remembers which came first *)
FUNCTION_BLOCK FB_FirstOut
VAR_INPUT
    aCond  : ARRAY[1..cFaults] OF BOOL;
    xClear : BOOL;
END_VAR
VAR_OUTPUT
    xAny      : BOOL;   (* a fault is latched *)
    nFirst    : DINT;
    nPresent  : DINT;   (* lowest fault whose cause is still there, 0 = none *)
END_VAR
VAR aLatch : ARRAY[1..cFaults] OF BOOL; i : DINT; END_VAR
nPresent := 0;
FOR i := cFaults TO 1 BY -1 DO
    IF aCond[i] THEN nPresent := i; END_IF
END_FOR
IF xClear AND nPresent = 0 THEN
    FOR i := 1 TO cFaults DO aLatch[i] := FALSE; END_FOR
    nFirst := 0;
END_IF
IF nFirst = 0 THEN nFirst := nPresent; END_IF
xAny := FALSE;
FOR i := 1 TO cFaults DO
    aLatch[i] := aLatch[i] OR aCond[i];
    xAny := xAny OR aLatch[i];
END_FOR
END_FUNCTION_BLOCK

(* Moves to the home switch, stops, then sets position zero *)
FUNCTION_BLOCK FB_Homing
VAR_INPUT  xStart, xAbort, xSwitch, xLimitNegOk, xStandstill : BOOL; END_VAR
VAR_OUTPUT xBusy, xDone, xFailed, xMove, xSetZero : BOOL; END_VAR
VAR nStep : DINT; fbTimeout : FB_Delay; END_VAR
xDone := FALSE; xFailed := FALSE; xMove := FALSE; xSetZero := FALSE;
IF xStart AND nStep = 0 THEN nStep := 1; END_IF
IF xAbort THEN nStep := 0; END_IF
fbTimeout(xIn := nStep > 0, rTime := cHomeTimeout);
IF nStep > 0 AND (fbTimeout.xQ OR (NOT xLimitNegOk AND NOT xSwitch)) THEN
    xFailed := TRUE;
    nStep := 0;
END_IF
CASE nStep OF
    1: IF xSwitch THEN nStep := 2; ELSE xMove := TRUE; END_IF
    2: IF xStandstill THEN xSetZero := TRUE; nStep := 3; END_IF
    3: xDone := TRUE; nStep := 0;
END_CASE
xBusy := nStep > 0;
END_FUNCTION_BLOCK

(* Runs one robot program with a full handshake:
   1 select, robot echoes the number   2 start, robot reports running   3 start off, robot reports done
   4 select 0, robot drops done.
   The wrong program can never start, because the echo is checked first. The timeout covers the whole job. *)
FUNCTION_BLOCK FB_RobotJob
VAR_INPUT
    xExecute : BOOL;
    nProgram : DINT;
    xPermit  : BOOL;   (* the area is free *)
    xAbort   : BOOL;
    rTimeout : LREAL;
    Sts      : ST_RobotSts;
END_VAR
VAR_OUTPUT
    xBusy, xDone, xTimeout, xEndedEarly, xStart : BOOL;
    xStarted : BOOL;   (* past the point where it can be withdrawn *)
    nSelect : DINT;
END_VAR
VAR nStep : DINT; fbTimeout : FB_Delay; END_VAR
xDone := FALSE; xTimeout := FALSE; xEndedEarly := FALSE;
IF xAbort OR (nStep = 1 AND NOT xExecute) THEN
    nStep := 0;
ELSIF xExecute AND nStep = 0 THEN
    nStep := 1;
    nSelect := nProgram;
END_IF
fbTimeout(xIn := nStep > 0, rTime := rTimeout);
IF fbTimeout.xQ THEN
    xTimeout := TRUE;
    nStep := 0;
END_IF
CASE nStep OF
    1: IF xPermit AND Sts.xReady AND NOT Sts.xRunning AND NOT Sts.xDone
          AND Sts.nProgramEcho = nSelect THEN nStep := 2; END_IF
    2: IF Sts.xRunning OR Sts.xDone THEN nStep := 3; END_IF   (* a short program can finish between two updates *)
    3: IF NOT Sts.xRunning THEN
           IF Sts.xDone THEN nStep := 4; ELSE xEndedEarly := TRUE; nStep := 0; END_IF
       END_IF
    4: IF NOT Sts.xDone THEN xDone := TRUE; nStep := 0; END_IF
END_CASE
IF nStep = 0 OR nStep = 4 THEN nSelect := 0; END_IF
xStart := nStep = 2;
xStarted := nStep > 1;
xBusy := nStep > 0;
END_FUNCTION_BLOCK

(* One picture: trigger on until done, copy the results, trigger off until the camera drops done *)
FUNCTION_BLOCK FB_VisionJob
VAR_INPUT  xExecute, xAbort : BOOL; rTimeout : LREAL; Sts : ST_VisionSts; END_VAR
VAR_OUTPUT xBusy, xDone, xTimeout, xTrigger, xPass : BOOL; nCode, nRequest : DINT; END_VAR
VAR nStep : DINT; fbTimeout : FB_Delay; END_VAR
xDone := FALSE; xTimeout := FALSE;
IF xAbort THEN
    nStep := 0;
ELSIF xExecute AND nStep = 0 THEN
    nStep := 1;
END_IF
fbTimeout(xIn := nStep > 0, rTime := rTimeout);
IF fbTimeout.xQ THEN
    xTimeout := TRUE;
    nStep := 0;
END_IF
CASE nStep OF
    1: IF Sts.xReady AND NOT Sts.xBusy AND NOT Sts.xDone THEN
           nRequest := nRequest + 1;
           nStep := 2;
       END_IF
    (* A late or left-over result carries another number. It is ignored and ends in the camera timeout *)
    2: IF Sts.xDone AND Sts.nRequest = nRequest THEN
           nCode := Sts.nCode;
           (* An offset the robot cannot safely use counts as a failed part *)
           xPass := Sts.xPass AND ABS(Sts.rX) <= cVisionMaxOff AND ABS(Sts.rY) <= cVisionMaxOff
                    AND ABS(Sts.rAngle) <= cVisionMaxAng;
           nStep := 3;
       END_IF
    3: IF NOT Sts.xDone THEN xDone := TRUE; nStep := 0; END_IF
END_CASE
xTrigger := nStep = 2;
xBusy := nStep > 0;
END_FUNCTION_BLOCK

(* An external robot writes RobotSts with a counter. If the counter stops, its status is old: say faulted and
   not at home. xAway keeps its last value, so the monitor does not invent an arm in the pallet area *)
FUNCTION_BLOCK FB_RobotLink
VAR_INPUT  xExternal : BOOL; END_VAR
VAR_OUTPUT xLost : BOOL; END_VAR
VAR nBeatOld : DINT; fbSilent : FB_Delay; END_VAR
fbSilent(xIn := xExternal AND RobotSts.nBeat = nBeatOld, rTime := cRobotBeat);
nBeatOld := RobotSts.nBeat;
xLost := fbSilent.xQ;
IF xLost THEN
    RobotSts.xReady := FALSE;
    RobotSts.xFault := TRUE;
    RobotSts.xAtHome := FALSE;
    RobotSts.xMoving := FALSE;
    RobotSts.nProgramEcho := 0;
END_IF
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_Cell
VAR_INPUT
    xMovePermit  : BOOL;   (* from the ladder: drive power and robot at home *)
    xRobotPermit : BOOL;   (* from the ladder: safety healthy and pallet at the pick position *)
END_VAR
VAR
    fbLocks    : FB_Interlocks;   (* made from ladder/interlock.rungs; real ladder in TwinCAT *)
    eState     : E_State := E_State.ABORTED;
    fbFaults   : FB_FirstOut;
    fbHoming   : FB_Homing;
    fbDwell    : FB_Delay;
    fbStuckMove : FB_Delay;
    fbDriveOn, fbDriveStop, fbDriveCalm, fbHomeAway : FB_Delay;
    xDriveWanted, xDriveOld : BOOL;
    nDriveDrops : DINT;
    fbRobotAway, fbMoveTime : FB_Delay;
    xMoveHeld : BOOL;
    eSeqOld : E_Seq;
    aCond      : ARRAY[1..cFaults] OF BOOL;
    xHomed, xHomeReq, xClearReq, xStandstill, xJog, xAnyCmd : BOOL;
    xJogArmed  : BOOL;
    nBeatOld   : DINT;
    fbJogBeat, fbJogMax : FB_Delay;
    xStepDone  : BOOL;
    eSeq       : E_Seq := E_Seq.MOVE_A;
    fbRobot    : FB_RobotJob;
    fbVision   : FB_VisionJob;
    fbRobotRst : FB_Delay;
    nRobotProg : DINT;
    xRobotHomed, xRobotHomeReq, xRobotReset, xRobotFaultOld : BOOL;
    xAxisParked, xRobotClear, xAborted, xGripLost, xNoReadStop : BOOL;
    nCode, nResult, nSerial, nNoReadRow : DINT;
    rCycle     : LREAL;
END_VAR
xStandstill := ABS(AxisSts.rVel) < cStandstill;
(* Mutual interlock: the robot needs the pallet parked at A, the axis needs the robot at home *)
xAxisParked := xStandstill AND AxisSts.xInPos AND ABS(AxisSts.rPos - cPosA) < cParkWindow;
xRobotClear := RobotSts.xAtHome AND NOT RobotSts.xRunning AND NOT fbRobot.xStart;
xHomeReq := FALSE;
xClearReq := FALSE;

(* --- Fault conditions --- *)
aCond[E_Fault.ESTOP]       := NOT Di.xEStopOk;
aCond[E_Fault.GATE]        := NOT Di.xGateClosed;
aCond[E_Fault.BREAKER]     := NOT Di.xBreakerOk;
(* A jam in the last millimetres leaves a lag too small to see, so a move that stops short is a jam too *)
aCond[E_Fault.FOLLOWING]   := (AxisSts.xEnabled AND ABS(AxisSts.rFollowErr) > cFollowMax) OR fbStuckMove.xQ OR (fbMoveTime.xQ AND NOT xMoveHeld);
aCond[E_Fault.OVERTRAVEL]  := (NOT Di.xLimitPosOk OR NOT Di.xLimitNegOk) AND NOT fbHoming.xBusy
                              AND NOT fbHoming.xFailed;
aCond[E_Fault.HOME_FAILED] := fbHoming.xFailed;
(* A relay that is simply waiting for its reset button is not a new fault *)
aCond[E_Fault.SAFETY_RELAY] := NOT Di.xRelayOn AND Di.xEStopOk AND Di.xGateClosed
                              AND eState <> E_State.ABORTED AND eState <> E_State.ABORTING;
(* When the relay is off the robot always faults. That is a consequence, not a new fault; it still blocks Reset *)
aCond[E_Fault.ROBOT_FAULT]    := RobotSts.xFault AND NOT xRobotFaultOld AND Di.xRelayOn;
aCond[E_Fault.ROBOT_TIMEOUT]  := fbRobot.xTimeout OR (fbRobot.xEndedEarly AND NOT xGripLost);
aCond[E_Fault.PART_DROPPED]   := xGripLost;
aCond[E_Fault.VISION_TIMEOUT] := fbVision.xTimeout;
aCond[E_Fault.VISION_NO_READ] := xNoReadStop;
(* Homing stops at once without the at-home signal. The alarm waits, so one bad scan does not send anyone into the cell *)
fbHomeAway(xIn := fbHoming.xBusy AND NOT xRobotClear, rTime := cHomeAway);
aCond[E_Fault.ROBOT_NOT_AT_HOME] := fbRobotAway.xQ OR (fbMoveTime.xQ AND xMoveHeld) OR fbHomeAway.xQ;
aCond[E_Fault.DRIVE_FAULT] := fbDriveOn.xQ OR fbDriveStop.xQ OR nDriveDrops >= cDriveDrops;
xRobotFaultOld := RobotSts.xFault;

(* --- Operator commands: accepted, or refused with a reason --- *)
xAnyCmd := Hmi.xCmdClear OR Hmi.xCmdHome OR Hmi.xCmdReset OR Hmi.xCmdStart
           OR Hmi.xCmdRobotReset OR Hmi.xCmdRobotHome;
IF xAnyCmd THEN
    Hmi.nBlock := E_Block.OK;
    Hmi.nBlockFault := 0;
END_IF

IF Hmi.xCmdClear THEN
    IF eState <> E_State.ABORTED THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSIF NOT Di.xRelayOn THEN
        Hmi.nBlock := E_Block.SAFETY_NOT_RESET;
    ELSE
        xClearReq := TRUE;
    END_IF
END_IF

fbFaults(aCond := aCond, xClear := xClearReq);
IF xClearReq THEN
    IF fbFaults.xAny THEN
        Hmi.nBlock := E_Block.FAULT_STILL_PRESENT;
        Hmi.nBlockFault := fbFaults.nPresent;
    ELSE
        eState := E_State.CLEARING;
    END_IF
END_IF

(* After a drive fault or a lost robot signal the axis is homed again: a repaired drive may have lost its position *)
IF aCond[E_Fault.FOLLOWING] OR aCond[E_Fault.OVERTRAVEL] OR aCond[E_Fault.HOME_FAILED]
   OR aCond[E_Fault.ROBOT_NOT_AT_HOME] OR aCond[E_Fault.DRIVE_FAULT] THEN
    xHomed := FALSE;
END_IF

IF Hmi.xCmdRobotReset THEN
    IF NOT Di.xRelayOn THEN
        Hmi.nBlock := E_Block.SAFETY_NOT_RESET;
    ELSIF eState <> E_State.STOPPED OR fbRobot.xBusy THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSE
        xRobotReset := TRUE;
    END_IF
END_IF

IF Hmi.xCmdRobotHome THEN
    IF eState <> E_State.STOPPED OR fbHoming.xBusy OR fbRobot.xBusy OR xRobotReset THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSIF RobotSts.xFault THEN
        Hmi.nBlock := E_Block.ROBOT_FAULTED;
    ELSE
        xRobotHomeReq := TRUE;
        xRobotHomed := FALSE;
    END_IF
END_IF

IF Hmi.xCmdHome THEN
    IF eState <> E_State.STOPPED THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSIF NOT xRobotClear OR xRobotHomeReq THEN
        Hmi.nBlock := E_Block.ROBOT_NOT_HOME;
    ELSE
        xHomeReq := TRUE;
        xHomed := FALSE;
    END_IF
END_IF

IF Hmi.xCmdReset THEN
    IF eState <> E_State.STOPPED OR fbHoming.xBusy OR xRobotHomeReq OR xRobotReset THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSIF NOT xHomed THEN
        Hmi.nBlock := E_Block.NOT_HOMED;
    ELSIF RobotSts.xFault THEN
        Hmi.nBlock := E_Block.ROBOT_FAULTED;
    ELSIF NOT xRobotHomed OR NOT xRobotClear THEN
        Hmi.nBlock := E_Block.ROBOT_NOT_HOME;
    ELSE
        eState := E_State.RESETTING;
    END_IF
END_IF

IF Hmi.xCmdStart THEN
    IF eState <> E_State.IDLE THEN
        Hmi.nBlock := E_Block.WRONG_STATE;
    ELSE
        eState := E_State.EXECUTE;
    END_IF
END_IF

IF Hmi.xCmdStop AND (eState = E_State.EXECUTE OR eState = E_State.IDLE) THEN
    eState := E_State.STOPPING;
END_IF

Hmi.xCmdClear := FALSE; Hmi.xCmdHome := FALSE; Hmi.xCmdReset := FALSE;
Hmi.xCmdStart := FALSE; Hmi.xCmdStop := FALSE;
Hmi.xCmdRobotReset := FALSE; Hmi.xCmdRobotHome := FALSE;

(* --- Any fault aborts, whatever the state --- *)
IF fbFaults.xAny AND eState <> E_State.ABORTED AND eState <> E_State.ABORTING THEN
    eState := E_State.ABORTING;
END_IF
xAborted := eState = E_State.ABORTING OR eState = E_State.ABORTED;
IF xAborted THEN   (* the robot was stopped anywhere: it must be homed again, and the part is given up *)
    xRobotHomed := FALSE;
    xRobotHomeReq := FALSE;
    xRobotReset := FALSE;
    eSeq := E_Seq.MOVE_A;
    rCycle := 0.0;
END_IF

(* --- Homing and jog --- *)
fbHoming(xStart := xHomeReq, xAbort := eState <> E_State.STOPPED, xSwitch := Di.xHomeSwitch,
         xLimitNegOk := Di.xLimitNegOk, xStandstill := xStandstill);
IF fbHoming.xDone THEN xHomed := TRUE; END_IF

(* Hold-to-run over a network: the release can get lost. So the buttons must be seen released after every safety reset,
   the screen must keep counting while one is held, and one press never moves longer than cJogMax *)
fbJogBeat(xIn := (Hmi.xJogPos OR Hmi.xJogNeg) AND Hmi.nJogBeat = nBeatOld, rTime := cJogBeat);
nBeatOld := Hmi.nJogBeat;
fbJogMax(xIn := Hmi.xJogPos OR Hmi.xJogNeg, rTime := cJogMax);
IF NOT Di.xRelayOn OR fbJogBeat.xQ OR fbJogMax.xQ THEN
    xJogArmed := FALSE;
ELSIF NOT Hmi.xJogPos AND NOT Hmi.xJogNeg THEN
    xJogArmed := TRUE;
END_IF
IF NOT xJogArmed THEN Hmi.xJogPos := FALSE; Hmi.xJogNeg := FALSE; END_IF

fbLocks(xRelayOn := Di.xRelayOn, xHoming := fbHoming.xBusy, xAborted := eState = E_State.ABORTED,
        xStopped := eState = E_State.STOPPED, xRobotClear := xRobotClear, xRobotHoming := xRobotHomeReq,
        xJogPosBtn := Hmi.xJogPos, xJogNegBtn := Hmi.xJogNeg, xLimitPosOk := Di.xLimitPosOk,
        xLimitNegOk := Di.xLimitNegOk);
IF fbLocks.xNeedRobot THEN Hmi.nBlock := E_Block.ROBOT_NOT_HOME; END_IF
IF fbLocks.xIntoLimit THEN Hmi.nBlock := E_Block.JOG_INTO_LIMIT; END_IF
xJog := fbLocks.xJog;

(* --- Robot fault reset: a fixed pulse, then say so if the cause is still there --- *)
fbRobotRst(xIn := xRobotReset, rTime := cRobotReset);
IF fbRobotRst.xQ THEN
    xRobotReset := FALSE;
    IF RobotSts.xFault THEN Hmi.nBlock := E_Block.ROBOT_FAULTED; END_IF
END_IF

(* --- Robot and camera jobs. New jobs start only in EXECUTE; a running one may finish while STOPPING --- *)
nRobotProg := E_RobotProg.NONE;
IF xRobotHomeReq THEN
    nRobotProg := E_RobotProg.GO_HOME;
ELSIF eState = E_State.EXECUTE AND eSeq = E_Seq.PICK THEN
    nRobotProg := E_RobotProg.PICK;
ELSIF eState = E_State.EXECUTE AND eSeq = E_Seq.PLACE THEN
    nRobotProg := E_RobotProg.PLACE_REJECT;
    IF nResult = E_PartResult.GOOD THEN nRobotProg := E_RobotProg.PLACE_GOOD; END_IF
END_IF
fbRobot(xExecute := nRobotProg <> E_RobotProg.NONE, nProgram := nRobotProg,
        xPermit := xStandstill AND ((xAxisParked AND xRobotPermit) OR nRobotProg <> E_RobotProg.PICK),   (* only PICK needs the pallet *)
        xAbort := xAborted, rTimeout := cRobotTimeout, Sts := RobotSts);
fbVision(xExecute := eState = E_State.EXECUTE AND eSeq = E_Seq.INSPECT, xAbort := xAborted,
         rTimeout := cVisionTimeout, Sts := VisionSts);

IF xRobotHomeReq AND fbRobot.xDone THEN
    xRobotHomeReq := FALSE;
    xRobotHomed := TRUE;
    eSeq := E_Seq.MOVE_A;   (* the home program also empties the gripper *)
END_IF

(* --- Part sequence --- *)
xNoReadStop := FALSE;
xGripLost := NOT RobotSts.xGripOk AND NOT xRobotHomeReq AND
    ((eSeq = E_Seq.PICK AND (fbRobot.xDone OR fbRobot.xEndedEarly))
     OR (eSeq = E_Seq.PLACE AND NOT fbRobot.xDone AND (fbRobot.xEndedEarly OR NOT fbRobot.xBusy)));

CASE eSeq OF
    E_Seq.INSPECT:
        IF fbVision.xDone THEN
            nCode := fbVision.nCode;
            IF nCode = 0 THEN
                nResult := E_PartResult.NO_READ;
                (* Only a good read resets the count, so a dirty lens stops the machine again at once *)
                nNoReadRow := MIN(nNoReadRow + 1, cNoReadMax);
                xNoReadStop := nNoReadRow >= cNoReadMax;
            ELSE
                nNoReadRow := 0;
                nResult := E_PartResult.VISION_REJECT;
                IF fbVision.xPass THEN nResult := E_PartResult.GOOD; END_IF
            END_IF
            IF NOT xNoReadStop THEN eSeq := E_Seq.PICK; END_IF
        END_IF

    E_Seq.PICK:
        IF fbRobot.xDone AND NOT xGripLost THEN eSeq := E_Seq.PLACE; END_IF

    E_Seq.PLACE:
        IF fbRobot.xDone THEN
            nSerial := nSerial + 1;
            Part.nSerial := nSerial;
            Part.nCode := nCode;
            Part.nResult := nResult;
            Part.rCycle := rCycle;
            Part.xNew := NOT Part.xNew;
            CASE nResult OF
                1: Hmi.nGood := Hmi.nGood + 1;
                2: Hmi.nReject := Hmi.nReject + 1;
                3: Hmi.nNoRead := Hmi.nNoRead + 1;
            END_CASE
            rCycle := 0.0;
            eSeq := E_Seq.MOVE_B;
        END_IF
END_CASE
IF (eSeq = E_Seq.INSPECT OR eSeq = E_Seq.PICK) AND xRobotClear AND NOT fbRobot.xStarted AND NOT xAxisParked THEN
    eSeq := E_Seq.MOVE_A;   (* the pallet slipped away from A: bring it back before the robot goes in *)
END_IF
IF eState = E_State.EXECUTE THEN rCycle := rCycle + cTs; END_IF

(* --- State actions --- *)
AxisCmd.xEnable := TRUE;
AxisCmd.xSetZero := fbHoming.xSetZero;
AxisCmd.nMode := E_AxisMode.HOLD;
AxisCmd.rVel := 0.0;
xStepDone := FALSE;

CASE eState OF
    E_State.ABORTING:
        (* Controlled stop when possible; a jammed axis is switched off at once *)
        IF fbFaults.nFirst = E_Fault.FOLLOWING OR fbFaults.nFirst = E_Fault.DRIVE_FAULT OR fbDriveStop.xQ THEN AxisCmd.xEnable := FALSE; END_IF
        IF xStandstill THEN eState := E_State.ABORTED; END_IF

    E_State.ABORTED:
        AxisCmd.xEnable := xJog;

    E_State.CLEARING:
        AxisCmd.xEnable := FALSE;
        eState := E_State.STOPPED;

    E_State.STOPPED:
        AxisCmd.xEnable := xJog OR fbHoming.xBusy;
        IF fbHoming.xMove AND xRobotClear THEN
            AxisCmd.nMode := E_AxisMode.VELOCITY;
            AxisCmd.rVel := -cVelHome;
        END_IF

    E_State.RESETTING:
        IF AxisSts.xEnabled THEN eState := E_State.IDLE; END_IF

    E_State.EXECUTE:
        IF (eSeq = E_Seq.MOVE_A OR eSeq = E_Seq.MOVE_B) AND xRobotClear AND xMovePermit THEN
            AxisCmd.nMode := E_AxisMode.MOVE_ABS;
            AxisCmd.rVel := cVelAuto;
            AxisCmd.rTarget := SEL(eSeq = E_Seq.MOVE_B, cPosA, cPosB);
            xStepDone := AxisSts.xInPos AND ABS(AxisSts.rPos - AxisCmd.rTarget) < 0.1;
        END_IF

    E_State.STOPPING:
        IF xStandstill AND NOT fbRobot.xBusy AND NOT fbVision.xBusy THEN eState := E_State.STOPPED; END_IF
END_CASE

fbStuckMove(xIn := eState = E_State.EXECUTE AND AxisCmd.nMode = E_AxisMode.MOVE_ABS AND xStandstill
            AND NOT xStepDone, rTime := cStuckTime);
(* A drive that never enables, drops out or cannot stop the axis would leave the machine waiting with no alarm *)
xDriveWanted := AxisCmd.xEnable AND (eState = E_State.RESETTING OR eState = E_State.IDLE
          OR eState = E_State.EXECUTE OR eState = E_State.STOPPING
          OR (eState = E_State.STOPPED AND (fbHoming.xBusy OR xJog)));
fbDriveOn(xIn := xDriveWanted AND NOT AxisSts.xEnabled, rTime := cDriveTimeout);
(* A flickering enable restarts that timer for ever and would end as a jam or a homing fault, so drops are counted too.
   Not while jogging: there the enable goes on and off with the button *)
IF xDriveWanted AND NOT xJog AND xDriveOld AND NOT AxisSts.xEnabled THEN
    nDriveDrops := nDriveDrops + 1;
    fbDriveCalm(xIn := FALSE, rTime := cDriveCalm);
ELSE
    fbDriveCalm(xIn := nDriveDrops > 0, rTime := cDriveCalm);
END_IF
IF xAborted OR fbDriveCalm.xQ THEN nDriveDrops := 0; END_IF
xDriveOld := AxisSts.xEnabled;
fbDriveStop(xIn := (eState = E_State.STOPPING OR eState = E_State.ABORTING) AND NOT xStandstill, rTime := cStopTimeout);
(* A move is held while the robot is not home, and a robot that reports homed must read at home. Waiting either way
   would be a stop with no alarm *)
fbRobotAway(xIn := NOT xRobotClear AND ((eState = E_State.EXECUTE AND (eSeq = E_Seq.MOVE_A OR eSeq = E_Seq.MOVE_B))
    OR (xRobotHomed AND (eState = E_State.STOPPED OR eState = E_State.RESETTING OR eState = E_State.IDLE))),
    rTime := cStuckTime);
(* A flickering signal restarts the short timers for ever, so one whole move also has a time limit. With the safety
   relay off the move is meant to wait, and the alarm for that belongs to the safety circuit *)
fbMoveTime(xIn := eState = E_State.EXECUTE AND (eSeq = E_Seq.MOVE_A OR eSeq = E_Seq.MOVE_B) AND eSeq = eSeqOld AND Di.xRelayOn,
    rTime := cMoveTimeout);
eSeqOld := eSeq;
IF NOT (eState = E_State.EXECUTE AND (eSeq = E_Seq.MOVE_A OR eSeq = E_Seq.MOVE_B)) THEN
    xMoveHeld := FALSE;
ELSIF NOT xRobotClear THEN
    xMoveHeld := TRUE;
END_IF

IF xJog THEN
    AxisCmd.nMode := E_AxisMode.VELOCITY;
    AxisCmd.rVel := SEL(Hmi.xJogNeg, cVelJog, -cVelJog);
END_IF

fbDwell(xIn := xStepDone, rTime := 0.5);
IF fbDwell.xQ THEN
    Hmi.nMoves := Hmi.nMoves + 1;
    IF eSeq = E_Seq.MOVE_A THEN eSeq := E_Seq.INSPECT; ELSE eSeq := E_Seq.MOVE_A; END_IF
END_IF

(* --- Robot and camera outputs --- *)
RobotCmd.xEnable := Di.xRelayOn AND NOT xAborted AND eState <> E_State.CLEARING;
RobotCmd.xHold := NOT xStandstill AND NOT RobotSts.xAtHome;   (* the axis moves while the arm is out *)
RobotCmd.xFaultReset := xRobotReset;
RobotCmd.xStart := fbRobot.xStart;
RobotCmd.nProgram := fbRobot.nSelect;
VisionCmd.xTrigger := fbVision.xTrigger;
VisionCmd.nJob := 1;
VisionCmd.nRequest := fbVision.nRequest;

(* --- Status to HMI --- *)
Hmi.nState := eState;
Hmi.nFirstOut := fbFaults.nFirst;
Hmi.xHomed := xHomed;
Hmi.xHoming := fbHoming.xBusy;
Hmi.xLimitPos := NOT Di.xLimitPosOk;
Hmi.xLimitNeg := NOT Di.xLimitNegOk;
Hmi.xRobotHomed := xRobotHomed;
Hmi.xRobotHoming := xRobotHomeReq;
Hmi.nSeq := eSeq;
END_FUNCTION_BLOCK
