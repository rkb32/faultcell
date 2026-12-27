(* A small pneumatic press with a guard. Nothing here is shared with the faultcell cell. *)
TYPE E_PressState : (STOPPED := 1, RUNNING := 2, FAULT := 3, RETRACTING := 4); END_TYPE
TYPE E_PressAlarm : (NONE := 0, GUARD_OPEN := 1, RAM_STALL := 2, LOW_AIR := 3, TOP_SENSOR := 4); END_TYPE

TYPE ST_PressIn : STRUCT
    xGuardClosed : BOOL;
    xAirOk       : BOOL;
    xTop         : BOOL;
    xBottom      : BOOL;
    xBlockStored : BOOL;   (* the safety block sits in its holder *)
END_STRUCT END_TYPE

TYPE ST_PressOut : STRUCT
    xDown : BOOL;
    xUp   : BOOL;
END_STRUCT END_TYPE

TYPE ST_PressHmi : STRUCT
    xCmdReset   : BOOL;
    xCmdStart   : BOOL;
    xCmdRetract : BOOL;
    nState      : DINT;
    nAlarm      : DINT;
    nParts      : DINT;
END_STRUCT END_TYPE

TYPE ST_PressSim : STRUCT
    xGuardOpen    : BOOL;
    xAirLost      : BOOL;
    xJam          : BOOL;
    xTopBroken    : BOOL;
    xBlockIn      : BOOL;
    xHandsIn      : BOOL;
    xRamMoving    : BOOL;
    rPos          : LREAL;   (* 0 = top, 100 = bottom *)
END_STRUCT END_TYPE

VAR_GLOBAL
    Di  : ST_PressIn;
    Do_ : ST_PressOut;
    Hmi : ST_PressHmi;
    Sim : ST_PressSim;
END_VAR
