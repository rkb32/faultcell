# Creates the TwinCAT project from objects.json, builds it, links the NC axis and (with -Activate) loads it
# into the local runtime. Run on the machine with TwinCAT. Use a new -Out folder each time.
param([string]$Objects = 'C:\faultcell\objects.json', [string]$Out = 'C:\faultcell\tc_nc', [string[]]$Ladder = @(), [switch]$Activate)
$ErrorActionPreference = 'Stop'
Add-Type @'
using System; using System.Runtime.InteropServices;
[ComImport, Guid("00000016-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IOleMessageFilter {
  [PreserveSig] int HandleInComingCall(int t, IntPtr c, int k, IntPtr i);
  [PreserveSig] int RetryRejectedCall(IntPtr c, int k, int r);
  [PreserveSig] int MessagePending(IntPtr c, int k, int p); }
public class BusyFilter : IOleMessageFilter {   // the editor rejects calls while busy: retry them
  public static void Register() { IOleMessageFilter o; CoRegisterMessageFilter(new BusyFilter(), out o); }
  public int HandleInComingCall(int t, IntPtr c, int k, IntPtr i) { return 0; }
  public int RetryRejectedCall(IntPtr c, int k, int r) { return r == 2 ? 200 : -1; }
  public int MessagePending(IntPtr c, int k, int p) { return 2; }
  [DllImport("ole32.dll")] static extern int CoRegisterMessageFilter(IOleMessageFilter n, out IOleMessageFilter o); }
'@
[BusyFilter]::Register()
$vs = 'C:\Program Files\Beckhoff\TcXaeShell\Common7\IDE\PublicAssemblies'
$refs = "$vs\envdte.dll", "$vs\envdte80.dll", "$vs\Microsoft.VisualStudio.Interop.dll"
$refs | % { Add-Type -Path $_ }
Add-Type -ReferencedAssemblies $refs -TypeDefinition @'
public static class BuildText {   // PowerShell alone cannot reach the output window
  public static string Get(object o) {
    var all = new System.Text.StringBuilder();
    foreach (EnvDTE.OutputWindowPane p in ((EnvDTE80.DTE2)o).ToolWindows.OutputWindow.OutputWindowPanes) {
      try { var d = p.TextDocument; all.AppendLine(d.StartPoint.CreateEditPoint().GetText(d.EndPoint)); }
      catch (System.Exception) { } }   // some panes have no text
    return all.ToString(); } }
'@
function Log($m) { "{0:HH:mm:ss} {1}" -f (Get-Date), $m }

if (Test-Path $Out) { throw "$Out already exists" }
New-Item -ItemType Directory $Out | Out-Null
$dte = New-Object -ComObject TcXaeShell.DTE.17.0
try {
    $dte.SuppressUI = $true; $dte.MainWindow.Visible = $false
    Log "editor $($dte.Version)"
    $sln = $dte.Solution
    $sln.Create($Out, 'FaultCell')
    $tpl = 'C:\Program Files (x86)\Beckhoff\TwinCAT\3.1\Components\Base\PrjTemplate\TwinCAT Project.tsproj'
    $prj = $sln.AddFromTemplate($tpl, "$Out\FaultCell", 'FaultCell')
    $sys = $prj.Object
    $sys.LookupTreeItem('TIPC').CreateChild('Cell', 0, '', 'Standard PLC Template') | Out-Null
    Log 'project created'
    # The OPC UA server reads the symbol list from the runtime's boot folder
    $sys.LookupTreeItem('TIPC^Cell').ConsumeXml('<TreeItem><PlcProjectDef><TmcFileCopy>true</TmcFileCopy></PlcProjectDef></TreeItem>')
    $root = 'TIPC^Cell^Cell Project'
    $sys.LookupTreeItem("$root^References").AddLibrary('Tc2_MC2', '*', 'Beckhoff Automation GmbH')
    $nc = $sys.LookupTreeItem('TINC').CreateChild('NC-Task 1', 1, '', $null)
    $axis = "$($nc.PathName)^Axes^Axis 1"
    $sys.LookupTreeItem("$($nc.PathName)^Axes").CreateChild('Axis 1', 1, '', $null) | Out-Null
    $folder = @{ 605 = 'DUTs'; 606 = 'DUTs'; 615 = 'GVLs'; 604 = 'POUs'; 602 = 'POUs' }
    foreach ($o in (Get-Content $Objects -Raw | ConvertFrom-Json)) {
        $f = "$root^$($folder[[int]$o.kind])"
        if ($o.name -eq 'MAIN') { $item = $sys.LookupTreeItem("$f^MAIN") }
        elseif ($o.kind -eq 604) { $item = $sys.LookupTreeItem($f).CreateChild($o.name, 604, '', 1) }
        else { $item = $sys.LookupTreeItem($f).CreateChild($o.name, [int]$o.kind, '', $null) }
        $item.DeclarationText = $o.decl
        if ($o.impl) { $item.ImplementationText = $o.impl }
    }
    if ($Ladder) {   # ladder blocks come in as PLCopen XML (ladder/ladder.py xml)
        foreach ($xml in $Ladder) { $sys.LookupTreeItem($root).PlcOpenImport($xml, 0, '', $true) }
    }
    Log 'code added'
    $sln.SaveAs("$Out\FaultCell.sln"); $prj.Save()
    "check all objects: " + $sys.LookupTreeItem($root).CheckAllObjects()
    $sln.SolutionBuild.Build($true)
    Log "projects that failed to build: $($sln.SolutionBuild.LastBuildInfo)"
    [BuildText]::Get($dte) -split "`n" | Select-String 'error|warning' | Select-Object -First 40 | % { $_.Line.Trim() }
    if ($sln.SolutionBuild.LastBuildInfo -ne 0) { throw 'build failed' }
    # The axis variables exist in the process image only after a build
    $plc = 'TIPC^Cell^Cell Instance'
    $sys.LinkVariables("$plc^PlcTask Inputs^MAIN.fbAxis.Axis.NcToPlc", "$axis^Outputs^ToPlc")
    $sys.LinkVariables("$plc^PlcTask Outputs^MAIN.fbAxis.Axis.PlcToNc", "$axis^Inputs^FromPlc")
    Log 'axis linked'
    $prj.Save(); $sln.SaveAs("$Out\FaultCell.sln")
    if ($Activate) {
        $p = $sys.LookupTreeItem('TIPC^Cell'); $p.BootProjectAutostart = $true; $p.GenerateBootProject($true)
        $sys.ActivateConfiguration(); $sys.StartRestartTwinCAT(); 
        for ($i = 0; $i -lt 20 -and -not $sys.IsTwinCATStarted(); $i++) { Start-Sleep 1 }
        Log "loaded, running: $($sys.IsTwinCATStarted())"
    }
} catch { "FAILED line $($_.InvocationInfo.ScriptLineNumber): $($_.Exception.Message)" }
finally { try { $dte.Quit() } catch {} }
