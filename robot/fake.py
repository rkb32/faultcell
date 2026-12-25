"""An arm with no hardware and no RoboDK: a point that goes from home (0) to the work position (1) and back."""

SPEED = 2.0  # of the whole path per second


class FakeArm:
    fault = None

    def __init__(self):
        self.path, self.moving = 0.0, False

    def update(self, go, to_work, dt):
        old = self.path
        if go:
            self.path = min(1.0, self.path + SPEED * dt) if to_work else max(0.0, self.path - SPEED * dt)
        self.moving = self.path != old

    @property
    def away(self):
        return self.path > 0.01

    def at_work(self):
        return self.path >= 1.0

    def at_home(self):
        return self.path <= 0.0

    def reset(self):
        pass
