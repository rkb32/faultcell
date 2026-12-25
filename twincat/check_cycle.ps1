$ErrorActionPreference='Stop'

$d=(Get-ChildItem 'C:\Program Files (x86)\Beckhoff\TwinCAT\3.1\Components\Plc\LacBinaries\GAC_MSIL\TwinCAT.Ads' -Recurse -Filter TwinCAT.Ads.dll | Select -First 1).FullName
$env:PATH += ';C:\Program Files (x86)\Beckhoff\TwinCAT\Common64'
Add-Type -Path $d
$c=New-Object TwinCAT.Ads.TcAdsClient; $c.Timeout=3000
$c.Connect(10000); "system: $($c.ReadState().AdsState)"
$c.Connect(851); "plc: $($c.ReadState().AdsState)"
$h=@{}; function Get-H($n){ if(-not $h[$n]){ $h[$n]=$c.CreateVariableHandle($(if($n -like 'MAIN.*'){$n}else{"GVL.$n"})) }; $h[$n] }
function Read-T($n,$t){ $c.ReadAny((Get-H $n),$t) }
function Write-T($n,[bool]$v){ $c.WriteAny((Get-H $n),$v) }
$st=@{1='CLEARING';2='STOPPED';4='IDLE';6='EXECUTE';7='STOPPING';8='ABORTING';9='ABORTED';15='RESETTING'}
function Show($m){ "{0,-22} state={1,-9} first={2} block={3} homed={4} moves={5} pos={6:n1} vel={7:n0} viol={8} ncSet={9:n1} ncErr={10}/{11}" -f $m,$st[(Read-T 'Hmi.nState' ([int]))],(Read-T 'Hmi.nFirstOut' ([int])),(Read-T 'Hmi.nBlock' ([int])),(Read-T 'Hmi.xHomed' ([bool])),(Read-T 'Hmi.nMoves' ([int])),(Read-T 'AxisSts.rPos' ([double])),(Read-T 'AxisSts.rVel' ([double])),(Read-T 'Mon.xViolation' ([bool])),(Read-T 'MAIN.fbAxis.Axis.NcToPlc.SetPos' ([double])),(Read-T 'MAIN.fbAxis.nErrorId' ([uint32])),(Read-T 'MAIN.fbAxis.nErrors' ([int])) }
function Relay { Write-T 'Sim.xRelayResetBtn' $true; Start-Sleep -m 200; Write-T 'Sim.xRelayResetBtn' $false; Start-Sleep -m 200 }
Show 'power up'
Write-T 'Hmi.xCmdClear' $true; Start-Sleep -m 200; Show 'clear before reset'
Relay; Write-T 'Hmi.xCmdClear' $true; Start-Sleep -m 300; Show 'relay reset + clear'
Write-T 'Hmi.xCmdRobotReset' $true; Start-Sleep -m 500; Show 'robot reset'
Write-T 'Hmi.xCmdRobotHome' $true; Start-Sleep 4; Show 'robot home'
Write-T 'Hmi.xCmdHome' $true; Start-Sleep 6; Show 'home'
Write-T 'Hmi.xCmdReset' $true; Start-Sleep -m 300; Show 'reset'
$sw=[Diagnostics.Stopwatch]::StartNew(); Write-T 'Hmi.xCmdStart' $true
1..10 | % { Start-Sleep 2; Show ("running {0:n1}s" -f $sw.Elapsed.TotalSeconds) }
Write-T 'Sim.xGateOpen' $true; Start-Sleep 1; Show 'gate opened'
Write-T 'Sim.xGateOpen' $false; Start-Sleep -m 200; Relay; Write-T 'Hmi.xCmdClear' $true; Start-Sleep -m 300; Show 'gate shut, reset, clear'
"parts good={0} reject={1} noread={2}" -f (Read-T 'Hmi.nGood' ([int])),(Read-T 'Hmi.nReject' ([int])),(Read-T 'Hmi.nNoRead' ([int]))
