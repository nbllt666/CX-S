<#
.SYNOPSIS
  启动 CX-S 在线推理 / 注入服务（默认 8088，管理面开启）。
#>
[CmdletBinding()]
param(
    [int]$Port = 8088,
    [string]$HostAddress = '127.0.0.1',
    [string]$DirectionId = 'serene_20261205193635',
    [string]$Distro = 'Ubuntu-24.04'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')

$root = Get-CxRoot
Set-Location $root
Sync-CxRepoPaths -Root $root -Distro $Distro
Assert-CxPortFree -Port $Port

$python = Get-CxPython -Root $root
$direction = Join-Path $root "data\generated\directions\$DirectionId"
$steerVectors = Join-Path $direction 'steer_vectors.json'
$presets = Join-Path $direction 'presets.json'
$coeffs = Join-Path $root 'configs\demo_coeffs.json'

if (-not (Test-Path $steerVectors)) { throw "缺少方向 steer_vectors.json: $steerVectors" }
if (-not (Test-Path $presets)) { throw "缺少方向 presets.json: $presets" }

$modelConfig = Join-Path $root 'configs\models\qwen36_wsl.yaml'
$logDir = Join-Path $root 'data\reports'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("serve_{0}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))

$env:CX_SERVE_ADMIN_ENABLED = '1'
Write-Step "启动 cx_serve http://${HostAddress}:$Port （日志 $log）"
Write-Host "首次加载模型约 1 分钟；健康检查: Invoke-RestMethod http://127.0.0.1:$Port/healthz -NoProxy"

& $python -m cx_serve `
    --model-config $modelConfig `
    --host $HostAddress `
    --port $Port `
    --steer-dir $direction `
    --presets $presets `
    --coeffs $coeffs 2>&1 | Tee-Object -FilePath $log

exit $LASTEXITCODE
