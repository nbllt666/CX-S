<#
.SYNOPSIS
  CX-S 独立推理服务验收矩阵（build / models / tests / 双模型 smoke）。

.DESCRIPTION
  逐项 PASS/FAIL，最后打印矩阵并非零退出（任一 FAIL）。
  重模型冒烟耗时长，默认执行；`-SkipSmoke` / `-SkipTests` 可裁剪。

.PARAMETER SkipSmoke
  跳过 qwen4/qwen36 真机冒烟（它们需要数分钟加载 20GB+ 权重）。

.PARAMETER SkipTests
  跳过 pytest。
#>
[CmdletBinding()]
param(
    [switch]$SkipSmoke,
    [switch]$SkipTests
)

$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$results = [ordered]@{}

function Step([string]$Name, [scriptblock]$Body) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    try {
        & $Body
        if ($LASTEXITCODE -ne 0 -and $null -ne $LASTEXITCODE) { throw "exit=$LASTEXITCODE" }
        $results[$Name] = "PASS"
    } catch {
        Write-Host "FAIL: $_" -ForegroundColor Red
        $results[$Name] = "FAIL"
    }
}

Step "build/engine 产物" {
    foreach ($name in @("strata-q4-lite", "strata-q36")) {
        $p = Join-Path $RepoRoot "build\engine\$name"
        if (-not (Test-Path $p)) { throw "缺少 $p" }
        Write-Host ("  {0}  {1:N1} MB" -f $name, ((Get-Item $p).Length / 1MB))
    }
}

Step "模型完整性" {
    python scripts/fetch_models.py --check
}

Step "编译期契约测试" {
    python -m pytest tests/test_engine_patch.py tests/test_q36_steer_integration.py tests/test_q4lite_steer_integration.py -q
}

if (-not $SkipTests) {
    Step "全量 pytest" {
        python -m pytest -q
    }
}

if (-not $SkipSmoke) {
    Step "Qwen4 真机 smoke（chat）" {
        python scripts/smoke_engine.py --model-config configs/models/qwen4_wsl.yaml --max-new 8
    }
    Step "Qwen3.6 真机 smoke（chat）" {
        python scripts/smoke_engine.py --model-config configs/models/qwen36_wsl.yaml --max-new 8
    }
}

Write-Host "`n================ 验收矩阵 ================" -ForegroundColor Cyan
$failed = $false
foreach ($k in $results.Keys) {
    $v = $results[$k]
    $color = if ($v -eq "PASS") { "Green" } else { "Red"; $script:failed = $true }
    Write-Host ("{0,-28} {1}" -f $k, $v) -ForegroundColor $color
}
if ($failed) { exit 1 }
exit 0
