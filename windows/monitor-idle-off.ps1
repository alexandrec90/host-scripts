# Turns off the DDC/CI-capable secondary monitors (the second Dell) once the user is idle, and
# back on at input. The plasma TV has no DDC/CI, so it is never touched. The primary Dell is
# skipped: Windows' own timeout already sleeps it, and a DDC "off" sent to it while its signal
# is down left it stuck cycling its colour self-test after wake (2026-12-11). "On" goes only
# to the monitors this script switched off.
# Runs from the "Monitor Idle Off" scheduled task, at logon, as the signed-in user.
# The task starts it as `conhost.exe --headless powershell.exe ...`: with Windows Terminal as
# the default terminal, `-WindowStyle Hidden` alone still opens a visible window.
#
# Why it exists beside Windows' own display timeout: the second Dell, on the motherboard's
# Intel graphics over HDMI, stayed on when Windows switched the screens off. TvShell's desk
# standby (alexandrec90/tvshell, DeskBlank) acts only while an app holds the displays on, so it
# does not cover this case.
#
# PowerShell, not Python: the monitor power switch is dxva2's DDC/CI API and the idle clock is
# user32's GetLastInputInfo, reached here through Add-Type -- neither from the standard library.
param([int]$IdleSeconds = 0, [int]$PollSeconds = 5)

$mutex = New-Object Threading.Mutex($false, 'Local\monitor-idle-watcher')
if (-not $mutex.WaitOne(0)) { exit }

$logDir = Join-Path $PSScriptRoot '..\logs'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'monitor-idle-off.log'
function Write-Log($m) {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 200KB) { Remove-Item $log -Force }
    Add-Content $log ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m)
}

Add-Type @'
using System; using System.Runtime.InteropServices; using System.Collections.Generic;
public static class MonIdle {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct PM { public IntPtr h; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string desc; }
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct MI { public int cb; public int l,t,r,b; public int wl,wt,wr,wb; public int flags; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string dev; }
  [StructLayout(LayoutKind.Sequential)] struct LII { public uint cb; public uint t; }
  delegate bool EnumProc(IntPtr hm, IntPtr hdc, IntPtr rc, IntPtr d);
  [DllImport("user32")] static extern bool EnumDisplayMonitors(IntPtr hdc, IntPtr clip, EnumProc cb, IntPtr d);
  [DllImport("user32", CharSet=CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr hm, ref MI mi);
  [DllImport("user32")] static extern bool GetLastInputInfo(ref LII l);
  [DllImport("kernel32")] static extern uint GetTickCount();
  [DllImport("dxva2")] static extern bool GetNumberOfPhysicalMonitorsFromHMONITOR(IntPtr hm, out uint n);
  [DllImport("dxva2")] static extern bool GetPhysicalMonitorsFromHMONITOR(IntPtr hm, uint n, [Out] PM[] a);
  [DllImport("dxva2")] static extern bool DestroyPhysicalMonitor(IntPtr h);
  [DllImport("dxva2")] static extern bool GetVCPFeatureAndVCPFeatureReply(IntPtr h, byte code, IntPtr t, out uint cur, out uint max);
  [DllImport("dxva2")] static extern bool SetVCPFeature(IntPtr h, byte code, uint v);

  public static uint IdleMs() { var l = new LII(); l.cb = 8; GetLastInputInfo(ref l); return GetTickCount() - l.t; }

  const int MONITORINFOF_PRIMARY = 1;

  // Sets VCP 0xD6 (power mode) on each non-primary monitor that answers DDC/CI, limited to
  // `only` when it is given. 1 = on, 4 = standby/off. Returns the devices it switched.
  public static string[] SetPower(uint mode, string[] only) {
    var done = new List<string>();
    EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, (hm,hdc,rc,d) => {
      var mi = new MI(); mi.cb = Marshal.SizeOf(mi); GetMonitorInfo(hm, ref mi);
      if ((mi.flags & MONITORINFOF_PRIMARY) != 0) return true;
      if (only != null && Array.IndexOf(only, mi.dev) < 0) return true;
      uint n;
      if (GetNumberOfPhysicalMonitorsFromHMONITOR(hm, out n) && n > 0) {
        var a = new PM[n];
        if (GetPhysicalMonitorsFromHMONITOR(hm, n, a)) foreach (var p in a) {
          uint cur, max;
          if (GetVCPFeatureAndVCPFeatureReply(p.h, 0xD6, IntPtr.Zero, out cur, out max) && SetVCPFeature(p.h, 0xD6, mode))
            done.Add(mi.dev);
          DestroyPhysicalMonitor(p.h);
        }
      }
      return true; }, IntPtr.Zero);
    return done.ToArray();
  }
}
'@

if ($IdleSeconds -le 0) {
    # Follow Windows' own "turn off display" timeout (AC), default 10 min.
    $line = powercfg /q SCHEME_CURRENT SUB_VIDEO VIDEOIDLE | Select-String 'Current AC Power Setting Index: 0x([0-9a-f]+)'
    $IdleSeconds = if ($line) { [Convert]::ToInt32($line.Matches[0].Groups[1].Value, 16) } else { 600 }
    if ($IdleSeconds -le 0) { $IdleSeconds = 600 }
}
Write-Log "start, idle threshold ${IdleSeconds}s"

$off = $false
$switched = @()
while ($true) {
    try {
        $idle = [MonIdle]::IdleMs() / 1000
        if (-not $off -and $idle -ge $IdleSeconds) {
            $switched = @([MonIdle]::SetPower(4, $null)); $off = $true
            Write-Log "idle ${idle}s -> off: $($switched -join ',')"
        } elseif ($off -and $idle -lt ($PollSeconds + 1)) {
            $r = if ($switched.Count) { [MonIdle]::SetPower(1, [string[]]$switched) } else { @() }
            $off = $false; $switched = @()
            Write-Log "input -> on: $($r -join ',')"
        }
    } catch { Write-Log "error: $_" }
    Start-Sleep -Seconds $PollSeconds
}
