<#
.SYNOPSIS
  在 WSL 内构建 Strata 引擎：strata-q4-lite（Qwen4）与 strata-q36（Qwen3.6）。

.DESCRIPTION
  - 源码：vendor/strata（pin 见 vendor/strata/PIN.json）
  - 构建目录：build/engine/build-q4lite、build/engine/build-q36
  - 产物：build/engine/strata-q4-lite、build/engine/strata-q36
  - CUDA 13.3 / sm_86（RTX 3080）；显式禁用 fast-math（-fmad=false, -ftz=false）

.PARAMETER Target
  all（默认）| qwen4 | qwen36

.PARAMETER Jobs
  并行度，默认 16。
#>
[CmdletBinding()]
param(
    [ValidateSet("all", "qwen4", "qwen36")]
    [string]$Target = "all",
    [int]$Jobs = 16
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$WslDistro = "Ubuntu-24.04"
$OutDir = Join-Path $RepoRoot "build\engine"
New-Item -ItemType Directory -Force $OutDir | Out-Null

function ConvertTo-WslPath {
    param([Parameter(Mandatory = $true)][string]$WinPath)
    $full = [System.IO.Path]::GetFullPath($WinPath)
    $drive = $full.Substring(0, 1).ToLowerInvariant()
    $rest = $full.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

function Invoke-Wsl {
    param([Parameter(Mandatory = $true)][string]$Command)
    $lines = & wsl.exe -d $WslDistro -u root -- bash -lc $Command 2>&1
    $code = $LASTEXITCODE
    $text = (($lines | ForEach-Object { "$_" }) -join "`n").Trim()
    if ($code -ne 0) {
        throw "WSL 构建失败（exit=$code）：`n$text"
    }
    return $text
}

$Vendor = ConvertTo-WslPath (Join-Path $RepoRoot "vendor\strata")
$BuildRoot = ConvertTo-WslPath (Join-Path $RepoRoot "build\engine")
$CommonFlags = "-DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_FLAGS=`"-fmad=false -ftz=false`""

Write-Host "[build] 检查依赖…"
$null = Invoke-Wsl "cmake --version >/dev/null && ninja --version >/dev/null && /usr/local/cuda/bin/nvcc --version >/dev/null && echo OK"

if ($Target -in @("all", "qwen4")) {
    Write-Host "[build] strata-q4-lite（sm_86）…"
    $cmd = @(
        "cd $Vendor",
        "cmake -S engine/src/q4lite -B $BuildRoot/build-q4lite -G Ninja $CommonFlags -DQ4LITE_CUDA_ARCH=86",
        "cmake --build $BuildRoot/build-q4lite --target strata-q4-lite -j $Jobs",
        "cp $BuildRoot/build-q4lite/strata-q4-lite $BuildRoot/strata-q4-lite"
    ) -join " && "
    $null = Invoke-Wsl $cmd
    Write-Host "[build] strata-q4-lite OK"
}

if ($Target -in @("all", "qwen36")) {
    Write-Host "[build] strata-q36（sm_86）…"
    $cmd = @(
        "cd $Vendor",
        "cmake -S engine -B $BuildRoot/build-q36 -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 -DCMAKE_CUDA_FLAGS='-fmad=false -ftz=false'",
        "cmake --build $BuildRoot/build-q36 --target strata-q36 -j $Jobs",
        "cp $BuildRoot/build-q36/strata-q36 $BuildRoot/strata-q36"
    ) -join " && "
    $null = Invoke-Wsl $cmd
    Write-Host "[build] strata-q36 OK"
}

Get-ChildItem $OutDir -File | ForEach-Object {
    Write-Host ("[artifact] {0}  {1:N1} MB" -f $_.Name, ($_.Length / 1MB))
}
