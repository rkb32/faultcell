(* Shared types and globals. Field order matters: drill/plc.py reads the STRUCTs from this file. *)
TYPE E_State : (
    CLEARING := 1, STOPPED := 2, IDLE := 4, EXECUTE := 6,
    STOPPING := 7, ABORTING := 8, ABORTED := 9, RESETTING := 15);
END_TYPE

TYPE E_Fault : (
    NONE := 0, ESTOP := 1, GATE := 2, BREAKER := 3, FOLLOWING := 4,
    OVERTRAVEL := 5, HOME_FAILED := 6, SAFETY_RELAY := 7,
    ROBOT_FAULT := 8, ROBOT_TIMEOUT := 9, PART_DROPPED := 10,
    VISION_TIMEOUT := 11, VISION_NO_READ := 12,
    ROBOT_NOT_AT_HOME := 13,
    DRIVE_FAULT := 14);
END_TYPE

(* Why the last operator command was refused *)
TYPE E_Block : (
    OK := 0, SAFETY_NOT_RESET := 1, FAULT_STILL_PRESENT := 2,
    NOT_HOMED := 3, WRONG_STATE := 4, JOG_INTO_LIMIT := 5,
    ROBOT_FAULTED := 6, ROBOT_NOT_HOME := 7);
END_TYPE

TYPE E_AxisMode : (HOLD := 0, MOVE_ABS := 1, VELOCITY := 2); END_TYPE

(* Field inputs as wired to the PLC. TRUE = healthy, so a broken wire reads as a fault. *)
TYPE ST_Inputs : STRUCT
    xEStopOk     : BOOL;
    xGateClosed  : BOOL;
    xRelayOn     : BOOL;
    xBreakerOk   : BOOL;
    xLimitPosOk  : BOOL;
    xLimitNegOk  : BOOL;
    xHomeSwitch  : BOOL;
    xResetBtn    : BOOL;   (* second contact of the safety reset button, monitoring only *)
END_STRUCT END_TYPE

(* Panel outputs, driven by the ladder block *)
TYPE ST_Light : STRUCT
    xRed       : BOOL;
    xAmber     : BOOL;
    xGreen     : BOOL;
    xHorn      : BOOL;
    xResetLamp : BOOL;
END_STRUCT END_TYPE

(* Axis interface. A TwinCAT NC wrapper has to fill the same two structures. *)
TYPE ST_AxisCmd : STRUCT
    xEnable  : BOOL;
    xSetZero : BOOL;
    nMode    : DINT;
    rTarget  : LREAL;
    rVel     : LREAL;
END_STRUCT END_TYPE

TYPE ST_AxisSts : STRUCT
    xEnabled   : BOOL;
    xInPos     : BOOL;
    rPos       : LREAL;
    rVel       : LREAL;
    rFollowErr : LREAL;
END_STRUCT END_TYPE

(* HMI tags. Command bits are set by the HMI and cleared by the PLC. Jog is hold-to-run. *)
TYPE ST_Hmi : STRUCT
    xCmdClear    : BOOL;
    xCmdHome     : BOOL;
    xCmdReset    : BOOL;
    xCmdStart    : BOOL;
    xCmdStop     : BOOL;
    xJogPos      : BOOL;
    xJogNeg      : BOOL;
    xHomed       : BOOL;
    xHoming      : BOOL;
    xLimitPos    : BOOL;
    xLimitNeg    : BOOL;
    nState       : DINT;
    nFirstOut    : DINT;
    nBlock       : DINT;
    nBlockFault  : DINT;
    nMoves       : DINT;
    xCmdRobotReset : BOOL;
    xCmdRobotHome  : BOOL;
    xRobotHomed    : BOOL;   (* home program finished since the last fault *)
    xRobotHoming   : BOOL;
    nSeq           : DINT;
    nGood          : DINT;
    nReject        : DINT;
    nNoRead        : DINT;
    nJogBeat       : DINT;   (* the screen adds 1 at least every 0.3 s while a jog button is held *)
END_STRUCT END_TYPE

(* What the simulated world does. Never written by the control code. *)
TYPE ST_Sim : STRUCT
    xEStopPressed    : BOOL;
    xGateOpen        : BOOL;
    xRelayResetBtn   : BOOL;
    xRelayDrop       : BOOL;
    xBreakerTrip     : BOOL;
    xJam             : BOOL;
    xSlip            : BOOL;
    xHomeSwitchBroken: BOOL;
    xRobotFault      : BOOL;
    xRobotStall      : BOOL;
    xPartDrop        : BOOL;
    xDriveDead       : BOOL;   (* the servo drive does not enable *)
    xDriveNoStop     : BOOL;   (* the axis never reads at rest while a stop is in progress *)
    xHomeSignalLost  : BOOL;   (* the robot at-home signal reads FALSE wherever the arm is *)
    xVisionDead      : BOOL;
    xVisionNoRead    : BOOL;
    xVisionReject    : BOOL;
    (* People. The PLC cannot see them: only the recovery instructions protect them *)
    xPersonInside    : BOOL;   (* someone is inside the fence *)
    xHandsInside     : BOOL;   (* someone is reaching into the machine *)
    xGateLocked      : BOOL;   (* personal lock on the open gate, it cannot be closed *)
    xVisionExternal  : BOOL;   (* a real camera program writes VisionSts, the simulated one is off *)
    xExposed         : BOOL;   (* latched: power on with a person inside, or reaching in without the lock *)
    xRobotExternal   : BOOL;   (* a robot program outside the PLC writes RobotSts, the simulated one is off *)
    (* Second causes of an alarm, for drill/causes.py. Added at the end so older tag maps keep their order *)
    xEStopWire       : BOOL;   (* the PLC's E-stop input reads open with the button out *)
    xGateSwitch      : BOOL;   (* the PLC's gate input reads open with the gate shut *)
    xLimitWire       : BOOL;   (* broken wire on the far limit switch *)
    xMotorShort      : BOOL;   (* the breaker trips again as soon as the motor gets power *)
    xBadLabels       : BOOL;   (* the labels are unreadable, the lens is fine *)
END_STRUCT END_TYPE

(* Independent motion monitor, latched in the PLC so a short movement cannot be missed *)
TYPE ST_Monitor : STRUCT
    xViolation : BOOL;
    nState     : DINT;
    rVel       : LREAL;
    nCause     : DINT;
END_STRUCT END_TYPE

TYPE E_Violation : (NONE := 0, AXIS_MOVED := 1, ROBOT_MOVED := 2, BOTH_IN_AREA := 3); END_TYPE

TYPE E_RobotProg : (NONE := 0, PICK := 1, PLACE_GOOD := 2, PLACE_REJECT := 3, GO_HOME := 4); END_TYPE

TYPE E_PartResult : (NONE := 0, GOOD := 1, VISION_REJECT := 2, NO_READ := 3); END_TYPE

(* Steps of one part. The axis only moves in the two MOVE steps, the robot only in PICK and PLACE. *)
TYPE E_Seq : (MOVE_A := 0, INSPECT := 1, PICK := 2, PLACE := 3, MOVE_B := 4); END_TYPE

(* PLC to robot. Names follow the FANUC user operator panel (UOP) signals, see robot/README.md. *)
TYPE ST_RobotCmd : STRUCT
    xEnable     : BOOL;   (* ENBL *)
    xHold       : BOOL;   (* HOLD, here TRUE = hold *)
    xFaultReset : BOOL;   (* FAULT RESET *)
    xStart      : BOOL;   (* START / PROD_START *)
    nProgram    : DINT;   (* program select, 0 = none and also acknowledges done *)
END_STRUCT END_TYPE

TYPE ST_RobotSts : STRUCT
    xReady       : BOOL;   (* CMDENBL *)
    xRunning     : BOOL;   (* PROGRUN *)
    xFault       : BOOL;   (* FAULT *)
    xAtHome      : BOOL;   (* ATPERCH *)
    xDone        : BOOL;   (* set by the robot program, not a UOP signal *)
    xGripOk      : BOOL;   (* gripper sensor: part held *)
    xMoving      : BOOL;   (* the arm is moving, read by the motion monitor *)
    xAway        : BOOL;   (* the arm is away from home, read by the motion monitor *)
    nProgramEcho : DINT;   (* selected program number sent back *)
    nBeat        : DINT;   (* an external robot adds 1 with every status it writes *)
END_STRUCT END_TYPE

TYPE ST_VisionCmd : STRUCT
    xTrigger : BOOL;
    nJob     : DINT;
    nRequest : DINT;    (* goes up by one for every picture asked for *)
END_STRUCT END_TYPE

(* Results are valid only while xDone is TRUE *)
TYPE ST_VisionSts : STRUCT
    xReady : BOOL;
    xBusy  : BOOL;
    xDone  : BOOL;
    xPass  : BOOL;
    nCode  : DINT;    (* 0 = no read *)
    rX     : LREAL;   (* mm *)
    rY     : LREAL;
    rAngle : LREAL;   (* deg *)
    nError : DINT;
    nRequest : DINT;  (* the request this result answers *)
END_STRUCT END_TYPE

(* Traceability record. xNew changes after every finished part, when the other fields are complete. *)
TYPE ST_Part : STRUCT
    nSerial : DINT;
    nCode   : DINT;
    nResult : DINT;
    rCycle  : LREAL;   (* s *)
    xNew    : BOOL;
END_STRUCT END_TYPE

VAR_GLOBAL
    Di      : ST_Inputs;
    AxisCmd : ST_AxisCmd;
    AxisSts : ST_AxisSts;
    Hmi     : ST_Hmi;
    Sim     : ST_Sim;
    Mon     : ST_Monitor;
    RobotCmd  : ST_RobotCmd;
    RobotSts  : ST_RobotSts;
    VisionCmd : ST_VisionCmd;
    VisionSts : ST_VisionSts;
    Part      : ST_Part;
    Light     : ST_Light;
END_VAR

VAR_GLOBAL CONSTANT
    cTs          : LREAL := 0.01;   (* task cycle, s *)
    cFaults      : DINT  := 14;
    cPosA        : LREAL := 100.0;  (* mm *)
    cPosB        : LREAL := 950.0;
    cVelAuto     : LREAL := 400.0;  (* mm/s *)
    cVelHome     : LREAL := 100.0;
    cVelJog      : LREAL := 50.0;
    cFollowMax   : LREAL := 10.0;   (* mm *)
    cStuckTime   : LREAL := 2.0;    (* s standing still short of the target while a move is commanded *)
    cStandstill  : LREAL := 0.5;    (* mm/s *)
    cMoveTimeout : LREAL := 10.0;   (* s for one whole move; a normal one takes under 3 s *)
    cDriveTimeout : LREAL := 1.0;   (* s for the drive to report enabled while it is told to be *)
    cDriveDrops  : DINT  := 3;      (* times the drive may lose enable while told to be on; the last one is the alarm *)
    cDriveCalm   : LREAL := 10.0;   (* s without another drop before they are forgotten *)
    cStopTimeout : LREAL := 5.0;    (* s to come to rest after Stop *)
    cHomeAway    : LREAL := 0.2;    (* s without at-home during homing before the alarm *)
    cHomeTimeout : LREAL := 20.0;   (* s *)
    cStopGrace   : LREAL := 0.3;    (* s allowed to come to rest *)
    cJogBeat     : LREAL := 0.5;    (* s without a sign of life from the screen before jog stops *)
    cJogMax      : LREAL := 5.0;    (* s, longest movement for one press of a jog button *)
    cParkWindow    : LREAL := 1.0;  (* mm, pallet counts as parked at A *)
    cRobotTimeout  : LREAL := 5.0;  (* s, whole robot job *)
    cRobotReset    : LREAL := 0.2;  (* s, length of the fault reset signal *)
    cRobotBeat     : LREAL := 0.5;  (* s without a new status from an external robot before it counts as lost *)
    cVisionTimeout : LREAL := 2.0;  (* s *)
    cVisionMaxOff  : LREAL := 5.0;  (* mm, largest pick offset the robot may use *)
    cVisionMaxAng  : LREAL := 10.0; (* deg *)
    cNoReadMax     : DINT  := 3;    (* no-reads in a row before the machine stops *)
END_VAR
