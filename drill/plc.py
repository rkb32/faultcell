"""Access to the PLC. LocalPlc runs the PC test build; a TwinCAT version needs the same three methods."""
import ctypes
import re
from pathlib import Path

CTYPE = {"BOOL": ctypes.c_bool, "DINT": ctypes.c_int32, "LREAL": ctypes.c_double}
CYCLE = 0.01  # s, same as cTs in types.st


def parse_types(text):
    """Return (globals -> ctypes.Structure, enum name -> {number: label}) from types.st."""
    text = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S)
    structs = {}
    for name, body in re.findall(r"TYPE\s+(\w+)\s*:\s*STRUCT(.*?)END_STRUCT", text, re.S):
        fields = [(n, CTYPE[t]) for n, t in re.findall(r"(\w+)\s*:\s*(\w+)\s*;", body)]
        structs[name] = type(name, (ctypes.Structure,), {"_fields_": fields})
    enums = {name: {int(v): k for k, v in re.findall(r"(\w+)\s*:=\s*(\d+)", body)}
             for name, body in re.findall(r"TYPE\s+(\w+)\s*:\s*\((.*?)\)\s*;", text, re.S)}
    block = re.search(r"VAR_GLOBAL\s(?!CONSTANT)(.*?)END_VAR", text, re.S).group(1)
    return {n: structs[t] for n, t in re.findall(r"(\w+)\s*:\s*(\w+)\s*;", block)}, enums


class LocalPlc:
    """One loaded library = one PLC. Use one process per instance, or state is shared."""

    def __init__(self, so, types_file):
        self.lib = ctypes.CDLL(str(so))
        layout, self.enums = parse_types(Path(types_file).read_text(encoding="utf-8"))
        self.vars = {n: s.in_dll(self.lib, n) for n, s in layout.items()}
        self.instance = ctypes.c_byte.in_dll(self.lib, "MAIN_instance")
        self.time = 0.0

    def read(self, tag):
        group, field = tag.split(".")
        return getattr(self.vars[group], field)

    def write(self, tag, value):
        group, field = tag.split(".")
        if field not in dict(self.vars[group]._fields_):  # ctypes would silently accept a typo
            raise KeyError(tag)
        setattr(self.vars[group], field, value)

    def write_struct(self, group, values):
        for field, value in values.items():
            self.write(f"{group}.{field}", value)

    def run(self, seconds):
        for _ in range(max(1, round(seconds / CYCLE))):
            self.lib.MAIN(ctypes.byref(self.instance))
        self.time += seconds
