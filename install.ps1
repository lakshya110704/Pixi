# Registers three at-logon tasks that run without any console window. Run once from the project folder.
$con = "$env:WINDIR\System32\conhost.exe"
$ollama = (Get-Command ollama).Source
$tasks = @{
  PixiOllama  = "--headless `"$ollama`" serve"
  PixiServer  = "--headless cmd.exe /c `"$PSScriptRoot\run.cmd`""
  PixiGateway = "--headless cmd.exe /c `"$PSScriptRoot\gw.cmd`""   # only needed for Alexa
}
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
foreach ($name in 'PixiOllama', 'PixiServer', 'PixiGateway') {
  $action = New-ScheduledTaskAction -Execute $con -Argument $tasks[$name] -WorkingDirectory $PSScriptRoot
  Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
  Start-ScheduledTask $name
}
