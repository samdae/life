# Registers the scheduled tasks for the current user:
#   "Life Server"   at logon: scripts\start-server.ps1 -Wait  (restarted by Task Scheduler if it stops)
#   "Life Collect"  weekdays (Mon-Fri) at 03:00: scripts\run-daily.ps1 --steps collect,parse,extract
#   "Life Judge"    weekdays (Mon-Fri) at 05:00: scripts\run-daily.ps1 --steps point,match,brief,push
#                   (-EveryDay: both every day)
# At dawn, so their model calls (one at a time, llm.lock) do not hold up the chat by day. The judging
# run waits for a collecting run that is still going (--wait). The morning push still goes at
# remind_hour (08:00): the judging run leaves it to the server. An older combined "Life Daily" task
# is removed.
# Without -Apply this script only prints what it would do. Nothing is registered.
# -ServerOnly registers "Life Server" alone (the daily runs are then started by hand).
# -DailyOnly registers the two dawn runs alone and leaves a running "Life Server" untouched.
param(
    [switch]$Apply,
    [switch]$ServerOnly,
    [switch]$DailyOnly,
    [switch]$EveryDay,
    [string]$CollectTime = '03:00',
    [string]$JudgeTime = '05:00'
)
if ($ServerOnly -and $DailyOnly) { throw '-ServerOnly and -DailyOnly cannot be used together.' }
$weekdays = 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'
$days = if ($EveryDay) { 'every day' } else { 'weekdays (Mon-Fri)' }
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$serverScript = Join-Path $PSScriptRoot 'start-server.ps1'
$dailyScript = Join-Path $PSScriptRoot 'run-daily.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"
$shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$common = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File'

$serverArgs = "$common `"$serverScript`" -Wait"
# Collecting waits at most an hour for a run still going; judging two hours for the collecting
# run (the first days, with dozens of sections to read, it takes about two hours).
$collectArgs = "$common `"$dailyScript`" --steps collect,parse,extract --wait 60"
$judgeArgs = "$common `"$dailyScript`" --steps point,match,brief,push --wait 120"

function Test-TaskExists([string]$name) {
    return [bool](Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue)
}

Write-Output "User:            $user"
Write-Output "Repository:      $repo"
Write-Output ''
$tasks = @()
if (-not $DailyOnly) {
    $tasks += @{ Name = 'Life Server'; When = 'at logon of this user'; Args = $serverArgs }
}
if (-not $ServerOnly) {
    $later = '(runs at the next start if the PC was off)'
    $tasks += @{ Name = 'Life Collect'; When = "$days at $CollectTime $later"; Args = $collectArgs; At = $CollectTime }
    $tasks += @{ Name = 'Life Judge'; When = "$days at $JudgeTime $later"; Args = $judgeArgs; At = $JudgeTime }
}
foreach ($task in $tasks) {
    $exists = Test-TaskExists $task.Name
    $verb = if ($exists) { 'replace the existing task' } else { 'create the task' }
    Write-Output "Task '$($task.Name)': $verb"
    Write-Output "  trigger : $($task.When)"
    Write-Output "  action  : $shell $($task.Args)"
}
$oldDaily = (-not $ServerOnly) -and (Test-TaskExists 'Life Daily')
if ($oldDaily) { Write-Output "Task 'Life Daily': remove (replaced by 'Life Collect' and 'Life Judge')" }

if (-not $Apply) {
    Write-Output ''
    Write-Output 'Dry run only. Nothing was registered. Run again with -Apply to register the tasks.'
    exit 0
}

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

if (-not $DailyOnly) {
    # Server: no time limit, restart up to 3 times a minute apart if it stops.
    $serverAction = New-ScheduledTaskAction -Execute $shell -Argument $serverArgs -WorkingDirectory $repo
    $serverTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $serverSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName 'Life Server' -Action $serverAction -Trigger $serverTrigger `
        -Settings $serverSettings -Principal $principal -Force | Out-Null
    Write-Output "Registered 'Life Server'."
}
if ($ServerOnly) { exit 0 }

# Dawn runs: at most four hours each (waiting included), one instance at a time. A run cut off in
# the middle would end without verdicts or a briefing.
$runSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
foreach ($task in $tasks | Where-Object { $_.At }) {
    $action = New-ScheduledTaskAction -Execute $shell -Argument $task.Args -WorkingDirectory $repo
    $trigger = if ($EveryDay) { New-ScheduledTaskTrigger -Daily -At $task.At }
               else { New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At $task.At }
    Register-ScheduledTask -TaskName $task.Name -Action $action -Trigger $trigger `
        -Settings $runSettings -Principal $principal -Force | Out-Null
    Write-Output "Registered '$($task.Name)'."
}
if ($oldDaily) {
    Unregister-ScheduledTask -TaskName 'Life Daily' -Confirm:$false
    Write-Output "Removed 'Life Daily'."
}
