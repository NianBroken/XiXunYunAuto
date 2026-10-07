# XiXunYun auto sign-in - remove the scheduled tasks created by setup_schedule.ps1.
# Usage:
#   powershell -ExecutionPolicy Bypass -File remove_schedule.ps1
$ErrorActionPreference = "SilentlyContinue"
Unregister-ScheduledTask -TaskName "XiXunYun-Morning-0700" -Confirm:$false
Unregister-ScheduledTask -TaskName "XiXunYun-Evening-2100" -Confirm:$false
Write-Host "Removed XiXunYun scheduled tasks (if they existed)."
Get-ScheduledTask -TaskName "XiXunYun-*" | Select-Object TaskName, State | Format-Table -AutoSize
