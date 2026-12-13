<#
.SYNOPSIS
  在两个独立 PowerShell 窗口启动推理服务与标定服务。
#>
[CmdletBinding()]
param(
    [int]$ServePort = 8088,
    [int]$CalibPort = 8090,
    [string]$DirectionId = 'serene_20261205193635'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')
$root = Get-CxRoot

foreach ($port in $ServePort, $CalibPort) {
    if (Test-CxPortListening $port) {
        Write-Warn "端口 $port 已在监听，跳过对应窗口（如需重启先 .\stop-all.ps1）"
    }
}

if (-not (Test-CxPortListening $ServePort)) {
    $serveScript = Join-Path $root 'start-serve.ps1'
    Start-Process -FilePath 'pwsh.exe' -ArgumentList @(
        '-NoExit', '-ExecutionPolicy', 'Bypass', '-File', "`"$serveScript`"",
        '-Port', $ServePort, '-DirectionId', $DirectionId
    ) -WorkingDirectory $root | Out-Null
    Write-Ok "推理服务窗口已启动（$ServePort）"
}

if (-not (Test-CxPortListening $CalibPort)) {
    $calibScript = Join-Path $root 'start-calib.ps1'
    Start-Process -FilePath 'pwsh.exe' -ArgumentList @(
        '-NoExit', '-ExecutionPolicy', 'Bypass', '-File', "`"$calibScript`"",
        '-Port', $CalibPort
    ) -WorkingDirectory $root | Out-Null
    Write-Ok "标定服务窗口已启动（$CalibPort）"
}

Write-Host "`n健康检查：" -ForegroundColor Cyan
Write-Host "  Invoke-RestMethod http://127.0.0.1:$ServePort/healthz -NoProxy"
Write-Host "  Invoke-RestMethod http://127.0.0.1:$CalibPort/healthz -NoProxy"
Write-Host "停止：.\stop-all.ps1"
