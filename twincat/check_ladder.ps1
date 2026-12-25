# Compares both ladder blocks with their text versions on the PLC, then proves that a planted difference is seen. About 30 s.
$ErrorActionPreference = 'Stop'
$d = (Get-ChildItem 'C:\Program Files (x86)\Beckhoff\TwinCAT\3.1\Components\Plc\LacBinaries\GAC_MSIL\TwinCAT.Ads' -Recurse -Filter TwinCAT.Ads.dll | Select -First 1).FullName
$env:PATH += ';C:\Program Files (x86)\Beckhoff\TwinCAT\Common64'
Add-Type -Path $d
$c = New-Object TwinCAT.Ads.TcAdsClient; $c.Timeout = 3000; $c.Connect(851)
function Get-Tag($n, $t = [int]) { $k = $c.CreateVariableHandle("MAIN.$n"); try { $c.ReadAny($k, $t) } finally { $c.DeleteVariableHandle($k) } }
function Set-Tag($n, [bool]$v) { $k = $c.CreateVariableHandle("MAIN.$n"); try { $c.WriteAny($k, $v) } finally { $c.DeleteVariableHandle($k) } }
$blocks = @(
    @{ test = 'fbLadTest'; combos = 2048; outs = 'xSafetyOk','xAxisPermit','xMovePermit','xRobotPermit','xResetLamp','xBtnStuck','xHorn','xRed','xAmber','xGreen' },
    @{ test = 'fbLockTest'; combos = 1024; outs = 'xOneButton','xJogAsked','xRobotOut','xNeedRobot','xIntoLimit','xJog' })
$all = $true
foreach ($b in $blocks) {
    $t = $b.test
    Set-Tag "$t.xRun" $true; Start-Sleep 10; Set-Tag "$t.xRun" $false; Start-Sleep -m 100
    $bad = Get-Tag "$t.nBad"; $steps = Get-Tag "$t.nSteps"
    "${t}: steps compared: $steps, differences: $bad"
    $never = @()
    foreach ($o in $b.outs) { $n = Get-Tag "$t.nOn$o"; "  $o on in $n steps"; if ($n -eq 0 -or $n -eq $steps) { $never += $o } }
    Set-Tag "$t.xPlant" $true; Set-Tag "$t.xRun" $true; Start-Sleep -m 300; Set-Tag "$t.xRun" $false; Set-Tag "$t.xPlant" $false; Start-Sleep -m 100
    $seen = (Get-Tag "$t.nBad") - $bad
    "planted difference seen: $($seen -gt 0) ($seen steps)"
    if (-not ($steps -gt $b.combos -and $bad -eq 0 -and -not $never -and $seen -gt 0)) { $all = $false; "  problem (never switched: $($never -join ', '))" }
}
if ($all) { 'PASS' } else { 'FAIL' }
