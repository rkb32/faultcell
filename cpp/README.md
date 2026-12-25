# fault_watch: fault times from the PLC, in C++

Subscribes to `GVL.Hmi.nState` and `GVL.Hmi.nFirstOut` on port 851 with ADS device notifications and appends one CSV
row per fault. Times are the PLC's notification timestamps (UTC), not the time the PC received them. It writes no PLC
variable.

| Column | Meaning |
|---|---|
| `fault_code`, `fault_name` | `E_Fault` from `plc/types.st` |
| `fault_utc` | `nFirstOut` became this code |
| `stopped_utc`, `stop_s` | machine state ABORTED (axis at rest), and seconds from the fault |
| `execute_utc`, `recovery_s` | `nFirstOut` is 0 and the state is EXECUTE again, and seconds from the fault |
| `outcome` | `RECOVERED`; `SUPERSEDED` (another fault before EXECUTE); `OPEN` (watching ended first); `LOST` (PLC gone) |

A fault that was already there when the program started has empty times: its start was not seen.

## Build

MinGW-w64 x64, with the headers that come with TwinCAT (not copied here). `TcAdsDll.dll` is loaded at run time, so no
`.lib` is linked.

    g++ -std=c++17 -Wall -Wextra -static -o test_fault_log.exe test_fault_log.cpp
    g++ -std=c++17 -Wall -Wextra -static -I"C:\Program Files (x86)\Beckhoff\TwinCAT\AdsApi\TcAdsDll\Include" -o fault_watch.exe fault_watch.cpp

`test_fault_log.exe` tests the event-to-row logic in `fault_log.hpp` and needs no PLC or TwinCAT.

## Run

On the TwinCAT PC:

    fault_watch.exe [--out faults.csv] [--seconds N] [--verbose]

Stop it with Ctrl+C. It exits with code 1 if the PLC stops answering or leaves RUN (checked once a second).

## Status, 2026-12-25

Both programs built without warnings; the unit test passed (14 checks). A 20 s run against the running PLC received
the first notification of both tags (STOPPED, no fault). A later run logged all 12 faults as recovered (fault 13 was added later)
(`commissioning/results/cpp_fault_watch_2026-12-25.csv`). A cold PLC reset ends the program. Not yet run: Ctrl+C. A PLC restart shorter than the one-second check could go unnoticed.
