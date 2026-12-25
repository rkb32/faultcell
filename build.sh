#!/bin/bash
# Usage: build.sh [source dir] [output .so]   Compiles the PLC code with RuSTy, for PC tests only.
set -e
here=$(cd "$(dirname "$0")" && pwd)
t=${RUSTY_DIR:-$HOME/faultcell-tools/rusty}
[ -d "$t/std" ] || dpkg-deb -x "$t/stdlib.deb" "$t/std"
src=${1:-$here/plc}; out=${2:-$HOME/faultcell-tools/cell.so}
panel=$(mktemp --suffix=.st); trap 'rm -f "$panel"' EXIT
python3 "$here/ladder/ladder.py" st > "$panel"   # the ladder blocks as structured text
python3 "$here/ladder/ladder.py" st "$here/ladder/interlock.rungs" >> "$panel"
"$t/plc" --shared --linker=cc -o "$out" "$src"/*.st "$panel" -i "$t/std/usr/share/plc/include/*.st" \
  -L "$t/std/usr/lib/x86_64-linux-gnu" -l iec61131std
