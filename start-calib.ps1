<#
.SYNOPSIS
  启动 CX-S 自定义方向标定服务（默认 8090）。
#>
[CmdletBinding()]
param(
    [int]$Port = 8090,
    [string]$HostAddress = '127.0.0.1',
    [string]$Config = 'configs/calibration_service.yaml'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')

$root = Get-CxRoot
Set-Location $root
Assert-CxPortFree -Port $Port

$python = Get-CxPython -Root $root
$configPath = Join-Path $root $Config
if (-not (Test-Path $configPath)) { throw "缺少配置: $configPath" }

$logDir = Join-Path $root 'data\reports'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("calib_{0}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))

Write-Step "启动 cx_calib http://${HostAddress}:$Port （日志 $log）"
& $python -m cx_calib --config $configPath --host $HostAddress --port $Port 2>&1 |
    Tee-Object -FilePath $log

exit $LASTEXITCODE
