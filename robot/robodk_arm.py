"""The arm in a running RoboDK, in the station made by robot/station.py.

NOTHING HERE HAS BEEN RUN AGAINST ROBODK. Every line marked UNVERIFIED is a call written from memory of the robodk
Python API. All moves are non-blocking, because a blocking call would stop the heartbeat.
"""

NEAR = 0.5  # deg, joints this close count as there


class RoboDkArm:
    def __init__(self, robot="", home="Home", work="Pick"):
        from robodk import robolink                                     # UNVERIFIED
        rdk = robolink.Robolink()                                       # UNVERIFIED
        self.robot = rdk.Item(robot, robolink.ITEM_TYPE_ROBOT)          # UNVERIFIED: "" = the only robot
        self.targets = {False: rdk.Item(home, robolink.ITEM_TYPE_TARGET),   # UNVERIFIED
                        True: rdk.Item(work, robolink.ITEM_TYPE_TARGET)}    # UNVERIFIED
        if not all(item.Valid() for item in (self.robot, *self.targets.values())):  # UNVERIFIED
            raise RuntimeError("station not loaded: run python -m robot.station first")
        self.goals = {key: item.Joints().list() for key, item in self.targets.items()}  # UNVERIFIED
        self.fault, self.heading, self.moving = None, None, False
        self.joints = self._read()

    def _read(self):
        return self.robot.Joints().list()                               # UNVERIFIED

    def _near(self, to_work):
        return all(abs(a - b) < NEAR for a, b in zip(self.joints, self.goals[to_work]))

    def update(self, go, to_work, dt):
        old, self.joints = self.joints, self._read()
        busy = self.robot.Busy()                                        # UNVERIFIED
        if go and self.heading != to_work:
            try:
                self.robot.MoveJ(self.targets[to_work], blocking=False)  # UNVERIFIED
                self.heading, busy = to_work, True
            except Exception as error:      # unreachable or collision: the exception type is UNVERIFIED
                self.fault = str(error)
        elif not go and self.heading is not None:
            self.robot.Stop()                                           # UNVERIFIED
            self.heading = None
        elif go and not busy and not self._near(to_work):
            self.fault = "the arm stopped short of the target"
        self.moving = bool(busy) or any(abs(a - b) > 0.01 for a, b in zip(self.joints, old))

    @property
    def away(self):
        return not self._near(False)

    def at_work(self):
        return not self.moving and self._near(True)

    def at_home(self):
        return not self.moving and self._near(False)

    def reset(self):
        self.fault, self.heading = None, None
