(* Press control. Timers count 10 ms scans. *)
FUNCTION_BLOCK FB_PressControl
VAR nState : DINT := 1; nAlarm : DINT; nTicks : DINT; xDown : BOOL := TRUE; xSafe : BOOL; END_VAR

xSafe := Di.xGuardClosed AND Di.xBlockStored AND Di.xAirOk;

IF nState = 2 OR nState = 4 THEN
    IF NOT Di.xGuardClosed THEN nAlarm := 1; nState := 3;
    ELSIF NOT Di.xAirOk THEN nAlarm := 3; nState := 3;
    END_IF
END_IF

IF Hmi.xCmdReset AND nState = 3 AND xSafe THEN nAlarm := 0; nState := 1; END_IF
IF Hmi.xCmdRetract AND nState = 1 AND xSafe THEN nState := 4; nTicks := 0; END_IF
IF Hmi.xCmdStart AND nState = 1 AND xSafe AND Di.xTop THEN nState := 2; nTicks := 0; xDown := TRUE; END_IF
Hmi.xCmdReset := FALSE; Hmi.xCmdRetract := FALSE; Hmi.xCmdStart := FALSE;

IF nState = 2 THEN
    nTicks := nTicks + 1;
    IF xDown THEN
        IF Di.xBottom THEN xDown := FALSE; nTicks := 0;
        ELSIF nTicks > 200 THEN nAlarm := 2; nState := 3;
        END_IF
    ELSIF Di.xTop THEN
        xDown := TRUE; nTicks := 0; Hmi.nParts := Hmi.nParts + 1;
    ELSIF nTicks > 200 THEN nAlarm := 4; nState := 3;
    END_IF
ELSIF nState = 4 THEN
    nTicks := nTicks + 1;
    IF Di.xTop THEN nState := 1;
    ELSIF nTicks > 200 THEN nAlarm := 4; nState := 3;
    END_IF
END_IF

Do_.xDown := nState = 2 AND xDown;
Do_.xUp := (nState = 2 AND NOT xDown) OR nState = 4;
Hmi.nState := nState;
Hmi.nAlarm := nAlarm;
END_FUNCTION_BLOCK
