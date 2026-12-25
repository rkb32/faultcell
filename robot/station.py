"""Builds the RoboDK station (Fanuc arm, targets, programs) and exports the programs for the controller.

Usage (RoboDK open): python -m robot.station --robot <file.robot> [--out robot/programs]
Get the Fanuc .robot file from the RoboDK library (File > Open online library).

NOTHING HERE HAS BEEN RUN AGAINST ROBODK. Every line marked UNVERIFIED is written from memory of the robodk API.
The joint angles are placeholders: they are not checked for reach or collision, and there is no pallet or gripper.
"""
import argparse
from pathlib import Path

# deg, axes 1 to 6
TARGETS = {"Home": [0, 0, 0, 0, -90, 0], "Pick": [45, 30, -20, 0, -70, 0],
           "PlaceGood": [-45, 30, -20, 0, -70, 0], "PlaceReject": [-90, 30, -20, 0, -70, 0]}
# name: (target, gripper output at the target). Numbers 1 to 4 of E_RobotProg
PROGRAMS = {"PICK": ("Pick", 1), "PLACE_GOOD": ("PlaceGood", 0), "PLACE_REJECT": ("PlaceReject", 0),
            "GO_HOME": (None, 0)}
SPEED = 250  # deg/s: there and back has to fit in the PLC's 5 s
POST = "Fanuc_R30i"  # C:/RoboDK/Posts/Fanuc_R30i.py


def build(rdk, robolink, robot_file, out):
    robot = rdk.AddFile(str(robot_file))                                # UNVERIFIED
    if not robot.Valid() or robot.Type() != robolink.ITEM_TYPE_ROBOT:   # UNVERIFIED
        raise SystemExit(f"{robot_file} did not load as a robot")
    robot.setParam("PostProcessor", POST)      # without it RoboDK stops on a dialog at the first export
    robot.setSpeed(-1, SPEED)                                           # UNVERIFIED: -1 = leave linear speed
    targets = {}
    for name, joints in TARGETS.items():
        target = rdk.AddTarget(name, robot.Parent(), robot)             # UNVERIFIED
        target.setAsJointTarget()                                       # UNVERIFIED
        target.setJoints(joints)                                        # UNVERIFIED
        targets[name] = target
    out.mkdir(parents=True, exist_ok=True)
    for name, (at, grip) in PROGRAMS.items():
        program = rdk.AddProgram(name, robot)                           # UNVERIFIED
        if at:
            program.MoveJ(targets[at])                                  # UNVERIFIED
        program.setDO(1, grip)                                          # UNVERIFIED: DO[1] = gripper
        program.MoveJ(targets["Home"])                                  # UNVERIFIED
        # The Fanuc post processor writes .LS files
        program.MakeProgram(str(out))                                   # UNVERIFIED
    robot.setJoints(TARGETS["Home"])                                    # UNVERIFIED


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--robot", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "programs")
    args = parser.parse_args()
    if not args.robot.is_file():
        raise SystemExit(f"no such file: {args.robot}")
    from robodk import robolink                                         # UNVERIFIED
    build(robolink.Robolink(), robolink, args.robot.resolve(), args.out.resolve())  # UNVERIFIED
    print(f"station built, programs in {args.out}")


if __name__ == "__main__":
    main()
