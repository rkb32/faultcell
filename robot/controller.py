"""The robot side of the handshake, for a robot outside the PLC. Same rules as FB_SimRobot in plc/sim.st.

An arm only moves. It needs:
    update(go, to_work, dt)   move towards the work position (True) or home (False) while go, else stand still
    at_work(), at_home()      arrived there and standing
    moving, away              what the motion monitor is told
    fault                     the arm's own fault, text or None
    reset()                   try to clear that fault
"""

PICK, PLACE_GOOD, PLACE_REJECT, GO_HOME = 1, 2, 3, 4    # E_RobotProg in plc/types.st
MIN_RUN = 0.1  # s, a program is reported as running at least this long


class Controller:
    def __init__(self, arm):
        self.arm = arm
        self.program, self.out, self.start_old, self.fault, self.done, self.grip = 0, False, False, False, False, False
        self.ran = 0.0

    def step(self, cmd, safety_ok, fault_cause, stall, drop_part, dt):
        """cmd holds the fields of ST_RobotCmd. Returns ST_RobotSts without nBeat."""
        arm = self.arm
        if not safety_ok or fault_cause or arm.fault:
            self.fault = True
        elif cmd["xFaultReset"]:
            self.fault = False
        if cmd["xFaultReset"] and arm.fault:
            arm.reset()
        ready = cmd["xEnable"] and not cmd["xHold"] and not self.fault
        if drop_part:
            self.grip = False

        if self.fault or not cmd["xEnable"]:
            self.program, self.done = 0, False      # aborted, the arm stays where it is
        elif cmd["nProgram"] == 0:
            self.done = False
        elif cmd["xStart"] and not self.start_old and ready and not self.program and not self.done:
            self.program = cmd["nProgram"]
            self.out = self.program != GO_HOME
        self.start_old = cmd["xStart"]

        # The part is gone while it should be carried: the program ends without done
        if not self.grip and ((self.program == PICK and not self.out)
                              or (self.program in (PLACE_GOOD, PLACE_REJECT) and self.out)):
            self.program = 0

        go = bool(self.program and ready and not stall)
        self.ran = self.ran + dt if self.program else 0.0
        arm.update(go, self.out, dt)
        if go and self.out and arm.at_work():
            self.grip = self.program == PICK and not drop_part      # grip, or release at the chute
            self.out = False
        elif go and not self.out and arm.at_home() and self.ran >= MIN_RUN:
            if self.program == GO_HOME:
                self.grip = False
            self.program, self.done = 0, True

        return {"xReady": ready, "xRunning": bool(self.program), "xFault": self.fault, "xAtHome": not arm.away,
                "xDone": self.done, "xGripOk": self.grip, "xMoving": arm.moving, "xAway": arm.away,
                "nProgramEcho": cmd["nProgram"] if ready else 0}
