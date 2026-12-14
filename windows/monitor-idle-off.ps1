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
# The "off" goes 30 s before Windows' own timeout, while the signal is still up, and never once
# Windows has switched the screens off: on 2026-12-14 the script's off reached the second Dell
# 19 s after Windows had cut its signal, and the Dell woke hours later showing the left half of
# its picture stretched across the screen until it was power-cycled. A DDC standby and wake
# with the signal up was tested the same day and came back whole. Windows' display state comes
# from its GUID_CONSOLE_DISPLAY_STATE notification, so the loop pumps window messages.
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

# Windows' own display state: 0 off, 1 on, 2 dimmed (the signal still up). Windows sends it
# to this hidden window at registration and at every change; the loop pumps its messages.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -ReferencedAssemblies System.Windows.Forms @'
using System; using System.Runtime.InteropServices; using System.Windows.Forms;
public class DisplayState : NativeWindow {
  public static int State = 1;
  [DllImport("user32")] static extern IntPtr RegisterPowerSettingNotification(IntPtr h, ref Guid g, int flags);
  public DisplayState() {
    CreateHandle(new CreateParams());
    var g = new Guid("6FE69556-704A-47A0-8F24-C28D936FDA47");   // GUID_CONSOLE_DISPLAY_STATE
    RegisterPowerSettingNotification(Handle, ref g, 0);
  }
  protected override void WndProc(ref Message m) {
    // WM_POWERBROADCAST / PBT_POWERSETTINGCHANGE: POWERBROADCAST_SETTING's data at byte 20.
    if (m.Msg == 0x218 && m.WParam.ToInt64() == 0x8013) State = Marshal.ReadInt32(m.LParam, 20);
    base.WndProc(ref m);
  }
}
'@
$display = New-Object DisplayState
function Wait-Poll {
    $until = (Get-Date).AddSeconds($PollSeconds)
    while ((Get-Date) -lt $until) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 250
    }
}

if ($IdleSeconds -le 0) {
    # Follow Windows' own "turn off display" timeout (AC), default 10 min.
    $line = powercfg /q SCHEME_CURRENT SUB_VIDEO VIDEOIDLE | Select-String 'Current AC Power Setting Index: 0x([0-9a-f]+)'
    $IdleSeconds = if ($line) { [Convert]::ToInt32($line.Matches[0].Groups[1].Value, 16) } else { 600 }
    if ($IdleSeconds -le 0) { $IdleSeconds = 600 }
    # Ahead of Windows, while the signal is still up (the header says why).
    $IdleSeconds = [Math]::Max(60, $IdleSeconds - 30)
}
Write-Log "start, idle threshold ${IdleSeconds}s"

$off = $false
$late = $false
$switched = @()
while ($true) {
    try {
        $idle = [MonIdle]::IdleMs() / 1000
        if (-not $off -and $idle -ge $IdleSeconds) {
            if ([DisplayState]::State -eq 0) {
                # Windows has cut the signal already: an "off" now is what left the Dell broken.
                if (-not $late) { Write-Log "idle ${idle}s, Windows has the screens off already -> no off sent" }
                $late = $true
            } else {
                $switched = @([MonIdle]::SetPower(4, $null)); $off = $true
                Write-Log "idle ${idle}s -> off: $($switched -join ',')"
            }
        } elseif ($idle -lt ($PollSeconds + 1)) {
            $late = $false
            if ($off) {
                $r = if ($switched.Count) { [MonIdle]::SetPower(1, [string[]]$switched) } else { @() }
                $off = $false; $switched = @()
                Write-Log "input -> on: $($r -join ',')"
            }
        }
    } catch { Write-Log "error: $_" }
    Wait-Poll
}
