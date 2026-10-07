# XiXunYun auto sign-in - register two Windows scheduled tasks:
#   Morning 07:00 -> run_morning.bat  (remark=0, "up" sign-in)
#   Evening 21:00 -> run_evening.bat  (remark=8, "off work" sign-in)
#
# Usage (run once):
#   powershell -ExecutionPolicy Bypass -File setup_schedule.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Register-XxyTask {
    param(
        [string]$TaskName,
        [string]$BatName,
        [string]$At
    )
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$root\$BatName`"" -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
        -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Host "[OK] Registered: $TaskName  ->  $BatName  at $At"
}

Register-XxyTask -TaskName "XiXunYun-Morning-0700" -BatName "run_morning.bat" -At "7:00AM"
Register-XxyTask -TaskName "XiXunYun-Evening-2100" -BatName "run_evening.bat" -At "9:00PM"

Write-Host ""
Write-Host "Done. Current XiXunYun tasks:"
Get-ScheduledTask -TaskName "XiXunYun-*" | Select-Object TaskName, State | Format-Table -AutoSize
Write-Host "Remove them any time: powershell -ExecutionPolicy Bypass -File remove_schedule.ps1"
