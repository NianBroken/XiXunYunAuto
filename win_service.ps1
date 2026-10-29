# XiXunYun - helper for the Windows one-click scripts.
#   -Action status              list running webui/scheduler processes
#   -Action isrunning -Kind X   exit 0 when running, 1 when not (X = webui | scheduler)
#   -Action stop                stop them (and close their console windows)
param(
    [ValidateSet('status', 'isrunning', 'stop')]
    [string]$Action = 'status',
    [ValidateSet('', 'webui', 'scheduler')]
    [string]$Kind = ''
)

$ErrorActionPreference = 'SilentlyContinue'

function Get-XxyProcesses {
    param([string]$FilterKind = '')
    $pattern = switch ($FilterKind) {
        'webui' { 'webui\.py' }
        'scheduler' { 'scheduler\.py' }
        default { '(webui|scheduler)\.py' }
    }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -match $pattern }
}

switch ($Action) {
    'isrunning' {
        $found = @(Get-XxyProcesses -FilterKind $Kind)
        if ($found.Count -gt 0) { exit 0 } else { exit 1 }
    }
    'status' {
        $found = @(Get-XxyProcesses)
        if ($found.Count -eq 0) {
            Write-Host '  (no XiXunYun process running)'
            exit 0
        }
        $found | ForEach-Object {
            $kind = if ($_.CommandLine -match 'webui\.py') { 'webui    ' } else { 'scheduler' }
            Write-Host ("  {0}  PID {1,-6}  {2}" -f $kind, $_.ProcessId, $_.CommandLine)
        }
        exit 0
    }
    'stop' {
        $found = @(Get-XxyProcesses)
        if ($found.Count -eq 0) {
            Write-Host '  (no XiXunYun process running)'
            exit 0
        }
        foreach ($proc in $found) {
            $kind = if ($proc.CommandLine -match 'webui\.py') { 'webui' } else { 'scheduler' }
            $parentId = $proc.ParentProcessId
            Stop-Process -Id $proc.ProcessId -Force
            Write-Host ("  stopped {0} (PID {1})" -f $kind, $proc.ProcessId)
            # 关闭由 start_all.bat 打开的 cmd 窗口（cmd /k 会留在提示符）。
            $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$parentId"
            if ($parent -and $parent.Name -eq 'cmd.exe' -and $parent.CommandLine -match '(webui|scheduler)\.py') {
                Stop-Process -Id $parentId -Force
            }
        }
        exit 0
    }
}
