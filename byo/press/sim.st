(* The simulated press, then the scan: inputs, control, ram. *)
FUNCTION_BLOCK FB_PressInputs
Di.xGuardClosed := NOT Sim.xGuardOpen;
Di.xAirOk := NOT Sim.xAirLost;
Di.xTop := Sim.rPos <= 0.0 AND NOT Sim.xTopBroken;
Di.xBottom := Sim.rPos >= 100.0;
Di.xBlockStored := NOT Sim.xBlockIn;
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_PressRam
VAR rOld : LREAL; END_VAR
rOld := Sim.rPos;
IF Do_.xDown AND NOT (Sim.xJam AND Sim.rPos >= 60.0) THEN Sim.rPos := Sim.rPos + 1.0; END_IF
IF Do_.xUp THEN Sim.rPos := Sim.rPos - 1.0; END_IF
IF Sim.rPos < 0.0 THEN Sim.rPos := 0.0; END_IF
IF Sim.rPos > 100.0 THEN Sim.rPos := 100.0; END_IF
Sim.xRamMoving := Sim.rPos <> rOld;
END_FUNCTION_BLOCK

PROGRAM MAIN
VAR fbIn : FB_PressInputs; fbControl : FB_PressControl; fbRam : FB_PressRam; END_VAR
fbIn();
fbControl();
fbRam();
END_PROGRAM
