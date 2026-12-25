# Inspection camera (simulated)

Finds a bracket, measures it, reads its printed code and answers a PLC over TCP. All pictures are synthetic.
The text protocol is our own. It is **not** Cognex In-Sight or Keyence and will not talk to their tools.

Run from the `faultcell` folder (needs Python 3, numpy, scipy, OpenCV, pytest):

```
python -m vision.server --port 5300 --sim    # the camera; commands are listed at the top of server.py
python -m vision.acceptance final            # acceptance test, about 100 s
python -m vision.acceptance sweep            # noise and blur until it fails
python -m vision.samples                     # annotated pictures in vision/samples
python -m pytest -q vision
```

- `limits.py`: pass limits, written before the first measurement. `part.py`: part drawing and code
- `scene.py`: pictures with known truth. The inspector never imports it
- `calibrate.py`: pixel to mm from one picture of a dot plate (tilt and lens distortion). `inspector.py`: the inspection
- `server.py`: the camera. `client.py`: handshake and the PLC fields `xReady xBusy xDone xPass nCode rX rY rAngle nError`

`nError`: 0 none, 1 no connection, 2 offline, 3 timeout, 4 busy, 5 bad answer, 6 camera fault.
A rejected part is not an error: `xDone` with `xPass` FALSE. `xPass` is never TRUE together with an error.

## Measured (final seeds, used once, on a camera mounting not used while tuning)

| | Result | Limit |
|---|---|---|
| Bad parts passed | 0 of 220 (true rate could still be up to 1.4 %) | 0 |
| Good parts rejected | 0 of 150 | 2 % |
| Wrong codes | 0 | 0 |
| Rejects with the right reason | 220 of 220 | 95 % |
| Worst position / angle error | 0.011 mm / 0.024 deg | 0.25 / 0.25 |
| Worst hole diameter error | 0.035 mm | 0.10 mm |
| Same part, 30 pictures, 3 sigma | 0.004 mm / 0.008 deg | 0.05 / 0.05 |
| Worst calibration error | 0.008 mm | 0.10 mm |

The final run was repeated after adding the picture-quality check, on a third camera mounting and new parts: the same
verdicts (0 bad passed, 0 good rejected).

Normal pictures have noise of 2 to 6 grey levels and blur of 0.7 to 1.5 pixels. With 37 parts per level:
no bad part passes at any level. Pictures with noise above 12 grey levels, or blur of about 2.5 pixels or more, are
refused (`BAD_PICTURE`, counted by the PLC as not readable) instead of judged.

## Limits

- The picture-quality check is global: it does not see a problem in only one spot, such as glare on one corner.
- Synthetic pictures only: no glare, shadows, part height, dirt or real lens. Real errors will be larger.
- Hole defects tested are 0.6 mm or more off size. Sizes close to the 0.3 mm tolerance were not tested.
- `results/tune.json` is from before the corner and notch check was added. The final run is from after it.
