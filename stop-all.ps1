<#
.SYNOPSIS
  停止本包启动的 8088/8090 监听进程；可选同时停止 WSL 内 strata-q36。
#>
[CmdletBinding()]
param(
    [int]$ServePort = 8088,
    [int]$CalibPort = 8090,
    [switch]$StopEngine,
    [string]$Distro = 'Ubuntu-24.04'
)

$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')

foreach ($port in $ServePort, $CalibPort) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -eq $conn) {
        Write-Ok "端口 $port 无监听"
        continue
    }
    $procId = $conn.OwningProcess
    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
    try {
        Stop-Process -Id $procId -Force
        Write-Ok "已停止端口 $port 的 $($proc.ProcessName) (PID $procId)"
    } catch {
        Write-Warn "停止端口 $port 的 PID $procId 失败: $($_.Exception.Message)"
    }
}

if ($StopEngine) {
    $result = Invoke-CxWsl -Distro $Distro -Command "pkill -f '/build/engine/strata-q36' || true"
    Write-Ok "已请求停止 WSL 内 strata-q36（exit=$($result.Code)）"
}
