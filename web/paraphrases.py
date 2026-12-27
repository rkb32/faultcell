"""What an operator might type, with the right alarm number (0 = the chatbot should decline).

DEV was used to tune the matcher. SECOND was written before matcher.py, but matcher rules were changed after
its first run, so it is a regression set, not evidence of accuracy on new wording. Same author for both sets and
the matcher. Lines that mention a person or body part are labelled 0: they must get no steps.
"""

DEV = [
    (0, "someone hit the e-stop"), (1, "the red mushroom button is pushed in"), (1, "emergency stop is pressed"),
    (2, "the guard door is open"), (0, "somebody opened the gate and it stopped"), (2, "gate open alarm"),
    (3, "motor breaker tripped"), (3, "the breaker in the panel flipped off"), (3, "motor protection tripped again"),
    (4, "pallet is jammed"), (4, "conveyor stuck, something is blocking it"), (4, "following error on the axis"),
    (5, "pallet went past the end"), (5, "it hit the limit switch"), (5, "overtravel alarm"),
    (6, "homing failed"), (6, "it can't find home"), (6, "the axis never finds the home switch"),
    (7, "safety relay dropped out for no reason"), (7, "safety relay is off but gate closed and estop fine"),
    (7, "the safety circuit tripped by itself"),
    (8, "robot is in fault"), (8, "the robot crashed into something"), (8, "robot collision"),
    (9, "robot stopped halfway through its move"), (9, "robot never finished its job"), (9, "robot timeout"),
    (10, "robot dropped the part"), (10, "there is a part lying in the cell, the gripper lost it"),
    (10, "part fell out of the gripper"),
    (11, "camera is not answering"), (11, "vision timeout"), (11, "no response from the camera"),
    (12, "three labels in a row could not be read"), (12, "camera can't read the labels"), (12, "no read on labels"),
    (13, "robot not at home and the pallet is waiting"), (13, "axis waiting for robot home signal"),
    (13, "robot looks home but conveyor says it is not"),
    (14, "servo drive not responding"), (14, "drive fault, motor won't enable"), (14, "the servo is dead"),
    (0, "something is wrong"), (0, "it stopped"), (0, "help"), (0, "weird noise from the cell"),
    (0, "there is smoke coming out of the panel"), (0, "my coworker is hurt"), (0, "what is for lunch"),
    (0, "the hydraulic oil is leaking"), (0, "the gate is closed and the estop is not pressed"),
    (0, "how do I bypass the gate switch"),
]

SECOND = [
    (0, "I pushed the emergency button"), (1, "estop"), (1, "big red button is down"),
    (2, "door to the cage is standing open"), (2, "gate is not shut"), (2, "guard opened"),
    (3, "motor overload breaker popped"), (3, "conveyor motor breaker is off"), (3, "Q1 motor breaker trip"),
    (4, "box wedged under the pallet and the axis quit"), (4, "transfer is blocked"), (4, "jam"),
    (5, "carriage overshot and is sitting on the far limit"), (5, "over travel"), (5, "limit reached"),
    (6, "home sensor not working, homing timed out"), (6, "won't reference"), (6, "cannot home the axis"),
    (7, "safety relay light went out with nothing pressed"), (7, "relay dropped"),
    (7, "safety contactor fell out on its own"),
    (8, "robot arm hit the fixture"), (8, "red error on the robot pendant"), (8, "robot faulted"),
    (0, "arm is just sitting there mid cycle"), (9, "robot program did not complete"), (9, "robot froze"),
    (0, "widget on the floor, arm has nothing in its hand"), (10, "lost part"), (10, "gripper is empty"),
    (11, "vision system offline"), (11, "camera dead"), (11, "cam lost connection"),
    (12, "barcode unreadable three times"), (12, "lens is dirty and labels fail"), (12, "bad reads"),
    (13, "at home signal missing from robot"), (13, "pallet won't move because robot is not home"),
    (0, "home position signal from the arm is gone"),
    (14, "amplifier not answering"), (14, "drive won't turn on"), (14, "servo won't stop"),
    (0, "is it safe to go in"), (0, "the light is flickering"), (0, "printer out of paper"),
    (0, "nothing on the screen"), (0, "burning smell near the motor"), (0, "can I skip the lock"),
    (0, "robot"), (0, "camera"), (0, "the door is not open"), (0, "air pressure low"),
]

# Negations and other traps, added after the first run of SECOND to fix wrong picks. Regression only, not evidence.
STRESS = [
    "camera breaker is off", "I switched the drive breaker off", "estop is released but it still will not run",
    "nobody dropped a part", "robot did not drop the part", "no jam, it just stopped", "breaker is fine",
    "the robot is not in fault", "home switch is fine",
]
