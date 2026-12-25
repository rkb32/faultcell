"""The part drawing and its printed code. This is all the inspector is allowed to know about a part. Units: mm."""
from dataclasses import dataclass

import numpy as np

N = 5                       # data modules per side, inside a dark border one module wide
GRID = N + 2
_MASK = 0x0F5A33C           # stops an all-white or all-dark patch from being a valid code


@dataclass(frozen=True)
class PartSpec:
    name: str
    holes: tuple             # (x, y, diameter)
    notch: tuple = (2.0, 8.0, 5.0)   # x of its centre on the +y edge, width, depth
    length: float = 60.0
    width: float = 40.0
    corner: float = 3.0
    hole_tol: float = 0.3    # on diameter
    hole_pos_tol: float = 0.4
    scratch_min: float = 8.0  # shortest scratch that has to be rejected
    label: tuple = (14.0, 0.0)
    label_size: float = 13.0
    module: float = 1.5


JOBS = {1: PartSpec("bracket A", ((-20.0, 9.0, 8.0), (-20.0, -9.0, 6.0))),
        2: PartSpec("bracket B", ((-20.0, 9.0, 8.0), (-20.0, -9.0, 8.0)))}


def _crc15(value):
    reg = 0
    for i in range(9, -1, -1):
        bit = (value >> i & 1) ^ (reg >> 14 & 1)
        reg = reg << 1 & 0x7FFF
        if bit:
            reg ^= 0x4599
    return reg


def encode(code):
    """1..1023 to a 5x5 array, True = dark. 10 data bits and a 15-bit check, so damage is detected, not repaired."""
    if not 1 <= code <= 1023:
        raise ValueError(f"code {code} is outside 1..1023")
    word = (code << 15 | _crc15(code)) ^ _MASK
    return np.array([word >> 24 - i & 1 for i in range(N * N)], bool).reshape(N, N)


def decode(dark):
    """Returns the code, or 0 when the check does not match."""
    word = 0
    for b in np.asarray(dark, bool).ravel():
        word = word << 1 | int(b)
    word ^= _MASK
    code = word >> 15
    return code if code and _crc15(code) == word & 0x7FFF else 0
