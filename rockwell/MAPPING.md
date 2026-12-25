# TwinCAT cell on Allen-Bradley or Siemens

**Not built. Design mapping only.** [n] = checked in the source below (search summary, not the full manual).
(u) = unverified, from general knowledge. Check before use.

| Function here | Allen-Bradley (CompactLogix or ControlLogix, Kinetix) | Siemens (S7-1500, TIA) | What behaves differently |
|---|---|---|---|
| 10 ms PLC task | 10 ms periodic task (u) | Cyclic interrupt OB (u) | `FB_Delay` counts scans. TON measures time, so late scans change one and not the other |
| Drive on: `MC_Power`, held on | `MSO` on, `MSF` off. MSO fails if the axis moves [1] or the drive is locally disabled [2] | `MC_Power`, held on. StopMode decides how it stops [5] | MSO and MSF act on a rising edge (u): the axis block must turn the held command into two one-shots and check the feedback |
| Homing: `FB_Homing` moves to the switch, then sets zero | `MAH`, active or passive, sequence set in the axis configuration [3] | `MC_Home`, some modes need the axis enabled [6] | The drive runs the sequence, not our code. Another motion command can break an active MAH [3]. Keep our 20 s timeout and limit check as HOME_FAILED |
| `MC_MoveAbsolute` | `MAM`, absolute (u) | `MC_MoveAbsolute`. Error 16#8204 if not homed (S7-1200 list [7]) | Our "axis homed" condition stays in the PLC in every case |
| Jog: `MC_MoveVelocity` while held | `MAJ`, then `MAS` (u) | `MC_MoveJog` or `MC_MoveVelocity` (u) | MAJ keeps running until MAS (u): a lost HMI connection must also give MAS |
| Stop: `MC_Halt` | `MAS` (u) | `MC_Halt` (u) | Set the deceleration explicitly in each |
| Following error over 10 mm, checked in the PLC | Position error limit in the axis (u). Exception actions: ignore, alarm, fault status only, stop planner, disable, shutdown [4] | Following error exceeded = 16#800D [8] | Drive or axis object can stop first and the PLC sees it later. Read its fault code into the first-out block, or the wrong alarm shows |
| Fault reset: `MC_Reset` | `MAFR` clears motion faults but does not enable the axis, and the fault returns if the cause is still there [1]. After a shutdown: `MASR` [2] | `MC_Reset`. Some errors cannot be acknowledged [7] | Clear must reset the axis first and then check it, before the state leaves ABORTED |
| First-out: `FB_FirstOut` | Same logic as an Add-On Instruction | Same logic as an FB | Logix inputs can change during the scan (u): copy them once at the start, or first-out can name the second fault |
| Ladder `FB_PanelLogic` | `FB_PanelLogic.L5X`, simulated, not imported | LAD block, rungs entered by hand | Prescan clears OTE seal-ins [9]. A block on a false rung keeps its outputs unless EnableInFalse clears them [9] |
| Safety relay, PLC only monitors | Keep the relay, or GuardLogix safety task and safety I/O (u) | Keep the relay, or F-CPU (u) | Moving it into a safety PLC is a new safety design with its own validation |
| Ignition over OPC UA | Ignition with its Logix driver (u), or FactoryTalk View (u) | Ignition over OPC UA, or WinCC (u) | Alarm steps live in Ignition, so they move without change |
| Enums and structs | DINT constants (u), UDTs | PLC constants, PLC data types | Keep the state and fault numbers the same, or HMI and database break |

Port order: inputs and first-out, state logic, axis block with the same `ST_AxisCmd` and `ST_AxisSts`, then the recovery drill
again. The drill needs only tag access, so it is the acceptance test for the port.

Sources: [1] [MAFR](https://www.rockwellautomation.com/en-se/docs/studio-5000-logix-designer/38-00/contents-ditamap/instruction-set/motion-state-instructions/mafr.html),
[MSO](https://www.rockwellautomation.com/en-au/docs/studio-5000-logix-designer/37-00/contents-ditamap/instruction-set/motion-state-instructions/mso.html) ·
[2] [Motion error codes](https://www.rockwellautomation.com/en-ca/docs/studio-5000-logix-designer/37-00/contents-ditamap/instruction-set/motion-error-codes--err.html) ·
[3] [MAH](https://www.rockwellautomation.com/en-us/docs/studio-5000-logix-designer/37-00/contents-ditamap/instruction-set/instructions/motion-move-instructions/motion-axis-home--mah-.html) ·
[4] [Axis exceptions](https://www.rockwellautomation.com/en-us/docs/studio-5000-logix-designer/38-01/contents-ditamap/instruction-set/cip-axis-attributes/-ra--specific-axis-exceptions.html) ·
[5] [S7-1500 motion manual](https://cache.industry.siemens.com/dl/files/279/59381279/att_40790/v1/s71500_motion_control_function_manual_en-US_en-US.pdf) ·
[6] [Siemens forum](https://support.industry.siemens.com/forum/WW/en/posts/mc-home-not-working-after-using-mc-jog/257619) ·
[7] [S7-1200 error list](https://docs.tia.siemens.cloud/r/en-us/v21/using-s7-1200-motion-control-s7-1200/appendix-s7-1200/versions-v1...6-s7-1200/errorids-and-errorinfos-s7-1200/list-of-errorids-and-errorinfos-technology-objects-v4...5-s7-1200) ·
[8] [S7-1500 error IDs](https://docs.tia.siemens.cloud/r/en-us/v21/using-s7-1500-motion-control-s7-1500-s7-1500t/s7-1500/s7-1500t-motion-control-alarms-and-error-ids-s7-1500-s7-1500t/error-ids-in-motion-control-instructions-s7-1500-s7-1500t/error-ids-16-0000-16-800f-s7-1500-s7-1500t) ·
[9] [Scan modes](https://www.rockwellautomation.com/en-au/docs/studio-5000-logix-designer/37-00/contents-ditamap/studio-5000-logix-designer/add-on-instructions/add-on-instruction-scan-modes.html)
