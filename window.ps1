param([ValidateSet('close','minimize','maximize','restore','switch','show_desktop')][string]$Verb, [string]$Name = '')
# Window control for a named app, or the window in front when no name is given. Close is the same as clicking X, never a force-kill.
if ($Verb -eq 'show_desktop') { (New-Object -ComObject Shell.Application).MinimizeAll(); "Showing the desktop."; exit }
Add-Type -Namespace W -Name U -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
'@
$q = $Name.Trim().ToLower()
$protected = 'explorer','windowsterminal','cmd','powershell','pwsh','conhost','python','pythonw','ollama','ollama app','tailscale','tailscale-ipn'
if ($q -in '', 'current', 'this', 'window', 'this window', 'the window') {
    $h = [W.U]::GetForegroundWindow(); $procId = 0; [void][W.U]::GetWindowThreadProcessId($h, [ref]$procId)
    $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if (-not $p) { "There is no window in front."; exit }
    $targets = @([pscustomobject]@{ Name = $p.ProcessName; Handle = $h; Id = $p.Id })
} else {
    if ($q.Length -lt 3) { "Say more of the app's name."; exit }
    $open = @(Get-Process | Where-Object { $_.MainWindowHandle -ne 0 })
    $hits = @($open | Where-Object { $_.ProcessName.ToLower().Contains($q) -or ([string]$_.Description).ToLower().Contains($q) })
    if (-not $hits) { $hits = @($open | Where-Object { $_.MainWindowTitle.ToLower().EndsWith($q) }) }   # store apps, e.g. "Settings"
    if (-not $hits) { "No open app matches '$Name'. Open: " + (($open | ForEach-Object { $_.ProcessName }) -join ', '); exit }
    $targets = @($hits | ForEach-Object { [pscustomobject]@{ Name = $_.ProcessName; Handle = $_.MainWindowHandle; Id = $_.Id } })
}
if ($Verb -eq 'close') { $targets = @($targets | Where-Object { $protected -notcontains $_.Name.ToLower() }); if (-not $targets) { "I don't close that one."; exit } }
if ($Verb -eq 'switch') { $targets = @($targets[0]) }
foreach ($t in $targets) {
    switch ($Verb) {
        'close'    { [void][W.U]::PostMessage($t.Handle, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }  # WM_CLOSE
        'minimize' { [void][W.U]::ShowWindow($t.Handle, 6) }
        'maximize' { [void][W.U]::ShowWindow($t.Handle, 3) }
        'restore'  { [void][W.U]::ShowWindow($t.Handle, 9) }
        'switch'   { if ([W.U]::IsIconic($t.Handle)) { [void][W.U]::ShowWindow($t.Handle, 9) }; [void](New-Object -ComObject WScript.Shell).AppActivate($t.Id) }
    }
}
Start-Sleep -Milliseconds 500
$who = ($targets | ForEach-Object { $_.Name } | Select-Object -Unique) -join ', '
$h = $targets[0].Handle
# report what really happened, not what was asked
switch ($Verb) {
    'close'    { "Asked $who to close." }
    'minimize' { if ([W.U]::IsIconic($h)) { "Minimized $who." } else { "Could not minimize $who." } }
    'maximize' { if ([W.U]::IsZoomed($h)) { "Maximized $who." } else { "Could not maximize $who." } }
    'restore'  { if (-not [W.U]::IsIconic($h)) { "Restored $who." } else { "Could not restore $who." } }
    'switch'   { if ([W.U]::GetForegroundWindow() -eq $h) { "Switched to $who." } else { "Windows would not bring $who to the front." } }
}
