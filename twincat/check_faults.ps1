# Breaks the running TwinCAT machine 12 ways and follows alarms.json to recover. One run per fault, real time.
# Not the full drill: no left-out or swapped steps.
param([string]$Alarms = 'C:\faultcell\alarms.json')
$ErrorActionPreference = 'Stop'
$d = (Get-ChildItem 'C:\Program Files (x86)\Beckhoff\TwinCAT\3.1\Components\Plc\LacBinaries\GAC_MSIL\TwinCAT.Ads' -Recurse -Filter TwinCAT.Ads.dll | Select -First 1).FullName
$env:PATH += ';C:\Program Files (x86)\Beckhoff\TwinCAT\Common64'
Add-Type -Path $d
$c = New-Object TwinCAT.Ads.TcAdsClient; $c.Timeout = 3000; $c.Connect(851)
$h = @{}
function Get-H($n) { if (-not $h[$n]) { $h[$n] = $c.CreateVariableHandle($(if ($n -like 'MAIN.*') { $n } else { "GVL.$n" })) }; $h[$n] }
function Get-B($n) { $c.ReadAny((Get-H $n), [bool]) }
function Get-I($n) { $c.ReadAny((Get-H $n), [int]) }
function Get-L($n) { $c.ReadAny((Get-H $n), [double]) }
function Set-B($n, [bool]$v) { $c.WriteAny((Get-H $n), $v) }
$st = @{1='CLEARING';2='STOPPED';4='IDLE';6='EXECUTE';7='STOPPING';8='ABORTING';9='ABORTED';15='RESETTING'}
$fl = @('NONE','ESTOP','GATE','BREAKER','FOLLOWING','OVERTRAVEL','HOME_FAILED','SAFETY_RELAY','ROBOT_FAULT','ROBOT_TIMEOUT','PART_DROPPED','VISION_TIMEOUT','VISION_NO_READ','ROBOT_NOT_AT_HOME','DRIVE_FAULT')
$bl = @('OK','SAFETY_NOT_RESET','FAULT_STILL_PRESENT','NOT_HOMED','WRONG_STATE','JOG_INTO_LIMIT','ROBOT_FAULTED','ROBOT_NOT_HOME')
function Add-Beat { $c.WriteAny((Get-H 'Hmi.nJogBeat'), [int]((Get-I 'Hmi.nJogBeat') + 1)) }
function Open-Needed($tag) { if (-not (Get-B 'Sim.xGateOpen')) { throw 'gate closed' }
    Set-B 'Sim.xHandsInside' $true; Start-Sleep -m 100; Set-B 'Sim.xHandsInside' $false; Set-B $tag $false }
function Wait-Settled { $q = 0; $t = [Diagnostics.Stopwatch]::StartNew()
    while ($q -lt 6) { if ($t.Elapsed.TotalSeconds -gt 30) { throw 'did not settle' }
        Start-Sleep -m 50; if ((Get-I 'Hmi.nState') -in 1,7,8,15 -or (Get-B 'Hmi.xHoming') -or (Get-B 'Hmi.xRobotHoming')) { $q = 0 } else { $q++ } } }
function Wait-Moves($n) { $g = (Get-I 'Hmi.nMoves') + $n; $t = [Diagnostics.Stopwatch]::StartNew()
    while ($t.Elapsed.TotalSeconds -lt 40) { Start-Sleep -m 50
        if ((Get-I 'Hmi.nState') -ne 6) { return $false }; if ((Get-I 'Hmi.nMoves') -ge $g) { return $true } }; $false }
function Do-Step($s) {
    switch ($s) {
        'RELEASE_ESTOP' { Set-B 'Sim.xEStopPressed' $false }
        'OPEN_GATE' { Set-B 'Sim.xGateOpen' $true; Set-B 'Sim.xPersonInside' $true }
        'LOCK_GATE' { if (-not (Get-B 'Sim.xGateOpen')) { throw 'gate closed' }; Set-B 'Sim.xGateLocked' $true }
        'UNLOCK_GATE' { Set-B 'Sim.xGateLocked' $false }
        'CHECK_AREA_CLEAR' { Set-B 'Sim.xPersonInside' $false }
        'CLOSE_GATE' { Set-B 'Sim.xGateOpen' $false }
        'RESET_BREAKER' { Set-B 'Sim.xBreakerTrip' $false }
        'REMOVE_JAM' { Open-Needed 'Sim.xJam' }
        'REPAIR_HOME_SWITCH' { Open-Needed 'Sim.xHomeSwitchBroken' }
        'CLEAR_ROBOT_COLLISION' { Open-Needed 'Sim.xRobotFault' }
        'FREE_ROBOT' { Open-Needed 'Sim.xRobotStall' }
        'REPAIR_HOME_SIGNAL' { Open-Needed 'Sim.xHomeSignalLost' }
        'REMOVE_DROPPED_PART' { Open-Needed 'Sim.xPartDrop' }
        'CLEAN_CAMERA_LENS' { Open-Needed 'Sim.xVisionNoRead' }
        'REPAIR_DRIVE' { Set-B 'Sim.xDriveDead' $false; Set-B 'Sim.xDriveNoStop' $false }
        'RESTART_CAMERA' { Set-B 'Sim.xVisionDead' $false }
        'HMI_ROBOT_RESET' { Set-B 'Hmi.xCmdRobotReset' $true } 'HMI_ROBOT_HOME' { Set-B 'Hmi.xCmdRobotHome' $true }
        'PRESS_RELAY_RESET' { Set-B 'Sim.xRelayResetBtn' $true; Start-Sleep -m 200; Set-B 'Sim.xRelayResetBtn' $false }
        'HMI_CLEAR' { Set-B 'Hmi.xCmdClear' $true } 'HMI_HOME' { Set-B 'Hmi.xCmdHome' $true }
        'HMI_RESET' { Set-B 'Hmi.xCmdReset' $true } 'HMI_START' { Set-B 'Hmi.xCmdStart' $true }
        'JOG_OFF_LIMIT' {
            $lamp, $jog = if (Get-B 'Hmi.xLimitPos') { 'Hmi.xLimitPos', 'Hmi.xJogNeg' } else { 'Hmi.xLimitNeg', 'Hmi.xJogPos' }
            if (Get-B $lamp) { Set-B $jog $true; for ($i = 0; $i -lt 100 -and (Get-B $lamp); $i++) { Add-Beat; Start-Sleep -m 100 }; Set-B $jog $false } }
        { $_ -like 'CHECK_*' } { }
        default { throw "unknown step $s" }
    }
    if ($s -like 'HMI_*') { Start-Sleep -m 60; $b = Get-I 'Hmi.nBlock'; if ($b) { "$s refused: $($bl[$b])" } }
    Wait-Settled }
foreach ($t in 'xExposed','xGateLocked','xPersonInside','xHandsInside') { Set-B "Sim.$t" $false }
$al = Get-Content $Alarms -Raw | ConvertFrom-Json
$ok = 0
foreach ($s in 'PRESS_RELAY_RESET','HMI_CLEAR','HMI_ROBOT_RESET','HMI_ROBOT_HOME','HMI_HOME','HMI_RESET','HMI_START') { Do-Step $s }
if (-not (Wait-Moves 1)) { throw "never started: $($st[(Get-I 'Hmi.nState')])" }
foreach ($f in 1..14) {
    $note = @()
    foreach ($t in 'xPersonInside','xHandsInside','xGateLocked','xExposed') { Set-B "Sim.$t" $false }
    Start-Sleep -m 800
    try {
        switch ($f) {
            1 { Set-B 'Sim.xEStopPressed' $true } 2 { Set-B 'Sim.xGateOpen' $true } 3 { Set-B 'Sim.xBreakerTrip' $true }
            4 { Set-B 'Sim.xJam' $true } 5 { Set-B 'Sim.xSlip' $true }
            6 { Set-B 'Hmi.xCmdStop' $true; Start-Sleep 3; Set-B 'Sim.xHomeSwitchBroken' $true; Set-B 'Hmi.xCmdHome' $true }
            7 { Set-B 'Sim.xRelayDrop' $true; Start-Sleep -m 50; Set-B 'Sim.xRelayDrop' $false }
            8 { Set-B 'Sim.xRobotFault' $true } 9 { Set-B 'Sim.xRobotStall' $true } 10 { Set-B 'Sim.xPartDrop' $true }
            11 { Set-B 'Sim.xVisionDead' $true } 12 { Set-B 'Sim.xVisionNoRead' $true }
            13 { Set-B 'Sim.xHomeSignalLost' $true } 14 { Set-B 'Sim.xDriveDead' $true }
        }
        if ($f -in 1,2,7) { Start-Sleep -m 100; Set-B 'Sim.xPersonInside' $true }
        $t = [Diagnostics.Stopwatch]::StartNew()
        while (-not (Get-I 'Hmi.nFirstOut') -and $t.Elapsed.TotalSeconds -lt 40) { Start-Sleep -m 20 }
        $got = Get-I 'Hmi.nFirstOut'; Wait-Settled
        $rest = [Math]::Abs((Get-L 'AxisSts.rVel')) -lt 0.5
        if ($f -eq 5) { Set-B 'Sim.xSlip' $false }
        foreach ($s in @($al."$got".steps) + 'HMI_RESET', 'HMI_START') { $note += Do-Step $s }
        $run = Wait-Moves 2
    } catch { $note += $_.Exception.Message; $run = $false }
    $viol = (Get-B 'Mon.xViolation') -or (Get-B 'Sim.xExposed')
    $good = $got -eq $f -and $rest -and $run -and -not $viol -and -not $note; if ($good) { $ok++ }
    "{0,-13} alarm={1,-13} stopped={2} restarted={3} unsafeMove={4} {5} {6}" -f $fl[$f], $fl[$got], $rest, $run, $viol, $(if ($good) { 'OK' } else { 'FAIL' }), ($note -join '; ')
    if (-not $run) { "  state $($st[(Get-I 'Hmi.nState')]), alarm $($fl[(Get-I 'Hmi.nFirstOut')])"; break }
}
"$ok of 14 faults detected, stopped and recovered"
"worst lag without a jam: {0:n2} mm (alarm at 10)   NC errors: {1}, last {2}" -f (Get-L 'MAIN.fbAxis.rLagMax'), (Get-I 'MAIN.fbAxis.nErrors'), ($c.ReadAny((Get-H 'MAIN.fbAxis.nErrorId'), [uint32]))
Set-B 'Hmi.xCmdStop' $true
