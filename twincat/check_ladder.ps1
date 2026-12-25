# Compares the ladder block with its text version on the PLC, then proves that a planted difference is seen. About 15 s.
$ErrorActionPreference = 'Stop'
$d = (Get-ChildItem 'C:\Program Files (x86)\Beckhoff\TwinCAT\3.1\Components\Plc\LacBinaries\GAC_MSIL\TwinCAT.Ads' -Recurse -Filter TwinCAT.Ads.dll | Select -First 1).FullName
$env:PATH += ';C:\Program Files (x86)\Beckhoff\TwinCAT\Common64'
Add-Type -Path $d
$c = New-Object TwinCAT.Ads.TcAdsClient; $c.Timeout = 3000; $c.Connect(851)
function Get-Tag($n, $t = [int]) { $k = $c.CreateVariableHandle("MAIN.fbLadTest.$n"); try { $c.ReadAny($k, $t) } finally { $c.DeleteVariableHandle($k) } }
function Set-Tag($n, [bool]$v) { $k = $c.CreateVariableHandle("MAIN.fbLadTest.$n"); try { $c.WriteAny($k, $v) } finally { $c.DeleteVariableHandle($k) } }
Set-Tag xRun $true; Start-Sleep 10; Set-Tag xRun $false; Start-Sleep -m 100
$bad = Get-Tag nBad; $steps = Get-Tag nSteps
"steps compared: $steps, differences: $bad"
$never = @()
foreach ($o in 'xSafetyOk','xAxisPermit','xMovePermit','xRobotPermit','xResetLamp','xBtnStuck','xHorn','xRed','xAmber','xGreen') {
    $n = Get-Tag "nOn$o"; "  $o on in $n steps"; if ($n -eq 0 -or $n -eq $steps) { $never += $o } }
Set-Tag xPlant $true; Set-Tag xRun $true; Start-Sleep -m 300; Set-Tag xRun $false; Set-Tag xPlant $false; Start-Sleep -m 100
$seen = (Get-Tag nBad) - $bad
"planted difference seen: $($seen -gt 0) ($seen steps)"
if ($steps -gt 2048 -and $bad -eq 0 -and -not $never -and $seen -gt 0) { 'PASS' } else { "FAIL (never switched: $($never -join ', '))" }
