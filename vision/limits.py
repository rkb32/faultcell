"""Acceptance limits for the inspection camera. Written before the first measurement; never edited to make a run pass.

Why these numbers: the gripper is assumed to absorb 0.5 mm and 0.5 deg, so the camera may use half of that.
Holes are toleranced +/-0.3 mm, so the size measurement may be wrong by at most a third of it."""

CALIBRATION_MAX_MM = 0.10     # worst pixel-to-mm error anywhere in the work area, against the true camera
POSITION_MAX_MM = 0.25        # worst single part
ANGLE_MAX_DEG = 0.25          # worst single part
HOLE_MAX_MM = 0.10            # worst hole diameter error
REPEAT_POSITION_3S_MM = 0.05  # same part, not moved, 3 sigma
REPEAT_ANGLE_3S_DEG = 0.05
FALSE_ACCEPTS_MAX = 0         # bad part passed: never allowed
WRONG_CODES_MAX = 0           # a wrong number is worse than no read
FALSE_REJECT_RATE_MAX = 0.02  # good part rejected
REASON_RATE_MIN = 0.95        # rejects that name the right cause
