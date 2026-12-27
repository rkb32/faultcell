# LabVIEW fault log check

`FaultLogCheck.vi` (LabVIEW 2026 Q3 Community) loads a fault log CSV into a table and
lights **ALL FAULTS RECOVERED** only if every row's `outcome` column is `RECOVERED`.

It checks a saved log after a run. It has no live link to the PLC.

## Run it

1. Copy `commissioning/results/cpp_fault_watch_2026-12-25.csv` to
   `C:\faultcell\labview\faults.csv` (the path is set inside the VI).
2. Open `FaultLogCheck.vi` and click Run.

## Tested 2026-12-27

| Input | Light |
|---|---|
| The log above, 12 faults | on |
| Same log with fault 5 changed to `STUCK` | off |

The check assumes eight columns with `outcome` last. A file with fewer columns would light
the lamp without comparing anything, so look at the table as well.
