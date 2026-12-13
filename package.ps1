<#
.SYNOPSIS
  制作 CX-S 快速部署 zip（源码 + 引擎 + tokenizer + 示例方向 + 脚本，不含权重/dump/缓存）。

.DESCRIPTION
  采用「复制到临时 staging 目录 → 核对关键文件 → 压缩 → 解压校验」流程，
  避免直接 Compress-Archive 通配符漏文件。可重复执行。

.EXAMPLE
  .\package.ps1
  .\package.ps1 -OutputDir D:\dist -IncludeTests
#>
[CmdletBinding()]
param(
    [string]$OutputDir = '',
    [switch]$IncludeTests,
    [string]$PackageName = ''
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')

$root = Get-CxRoot
if (-not $OutputDir) { $OutputDir = Join-Path $root 'dist' }
New-Item -ItemType Directory -Force $OutputDir | Out-Null
if (-not $PackageName) {
    $PackageName = "CX-S-quickstart-$(Get-Date -Format 'yyyyMMdd_HHmmss')"
}
if ($PackageName -notmatch '^[A-Za-z0-9_.-]+$') { throw "PackageName 只能含字母、数字、点、下划线、连字符" }
$staging = Join-Path $env:TEMP $PackageName
$zip = Join-Path $OutputDir "$PackageName.zip"

if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
New-Item -ItemType Directory -Force $staging | Out-Null

function Copy-CxTree {
    param([string]$Relative)
    $src = Join-Path $root $Relative
    $dst = Join-Path $staging $Relative
    if (-not (Test-Path $src)) { throw "打包缺少必需目录: $Relative" }
    New-Item -ItemType Directory -Force (Split-Path -Parent $dst) | Out-Null
    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
}

function Copy-CxFile {
    param([string]$Relative)
    $src = Join-Path $root $Relative
    if (-not (Test-Path $src)) { throw "打包缺少必需文件: $Relative" }
    $dst = Join-Path $staging $Relative
    New-Item -ItemType Directory -Force (Split-Path -Parent $dst) | Out-Null
    Copy-Item -LiteralPath $src -Destination $dst -Force
}

Write-Step '复制源码与脚本'
$trees = @('cx_steer', 'cx_serve', 'cx_calib', 'tools', 'scripts', 'configs', 'public',
    'include', 'engine_patch', 'cuda', 'docs', '.trae\rules', 'data\models\tokenizer_qwen36')
if ($IncludeTests) { $trees += 'tests' }
foreach ($tree in $trees) { Copy-CxTree $tree }

$files = @(
    'README.md', 'AGENTS.md', 'DEPLOY_QUICKSTART.md', 'current-note.md', 'pyproject.toml',
    'deploy.ps1', 'start-serve.ps1', 'start-calib.ps1', 'start-all.ps1', 'stop-all.ps1', 'package.ps1',
    'deploy.bat', 'start-all.bat', 'stop-all.bat',
    'build\engine\strata-q36',
    'data\models\manifest.json',
    'data\generated\calib_qwen36\calib.json',
    'data\generated\calib_qwen36\compat.json',
    'data\generated\calib_qwen36\pairs.json',
    'data\generated\calib_qwen36\presets.json',
    'data\generated\calib_qwen36\steer_vectors.json',
    'data\generated\calib_qwen36\report.json',
    'data\generated\calib_qwen36\axes.json',
    'data\generated\calib_qwen36\mapping_GA.json'
)
foreach ($file in $files) { Copy-CxFile $file }

Write-Step '复制示例方向 serene（排除 logits 大文件，保留 .dump 供 A10）'
$directionSrc = Join-Path $root 'data\generated\directions\serene_20261205193635'
$directionDst = Join-Path $staging 'data\generated\directions\serene_20261205193635'
New-Item -ItemType Directory -Force $directionDst | Out-Null
Get-ChildItem $directionSrc -File | Where-Object {
    $_.Name -notlike 'logits_*.bin'
} | ForEach-Object { Copy-Item $_.FullName -Destination $directionDst -Force }
Copy-Item (Join-Path $directionSrc '.dump') -Destination (Join-Path $directionDst '.dump') -Recurse -Force
# 注册表只保留示例方向（public/test_samples 是已脱敏的 serene-only 版本），
# 否则标定服务启动后方向列表为空，无法激活随包示例。
$registryDst = Join-Path $staging 'data\generated\directions\registry.json'
Copy-Item (Join-Path $root 'public\test_samples\direction_registry.json') -Destination $registryDst -Force

# 空目录占位，避免服务首次写报告/审计时目录不存在
New-Item -ItemType Directory -Force (Join-Path $staging 'data\reports') | Out-Null
New-Item -ItemType Directory -Force (Join-Path $staging 'data\generated\probes_qwen36') | Out-Null

# 清理 __pycache__ / pyc / 临时文件
Get-ChildItem $staging -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force
Get-ChildItem $staging -File -Recurse -Include '*.pyc', '*.tmp', '.DS_Store' -ErrorAction SilentlyContinue |
    Remove-Item -Force

Write-Step '核对关键文件清单'
$required = @(
    'deploy.ps1', 'start-all.ps1', 'start-serve.ps1', 'start-calib.ps1', 'stop-all.ps1',
    'scripts\deploy_common.ps1', 'scripts\fetch_models.py', 'scripts\wsl_build.sh',
    'build\engine\strata-q36', 'pyproject.toml', 'DEPLOY_QUICKSTART.md',
    'configs\calibration_service.yaml', 'configs\models\qwen36_wsl.yaml',
    'data\models\tokenizer_qwen36\tokenizer.json',
    'data\generated\directions\serene_20261205193635\steer_vectors.json',
    'data\generated\directions\serene_20261205193635\presets.json',
    'data\generated\directions\serene_20261205193635\calib.json',
    'data\generated\directions\registry.json',
    'public\BASELINE.json'
)
foreach ($rel in $required) {
    if (-not (Test-Path (Join-Path $staging $rel))) { throw "staging 缺少关键文件: $rel" }
}
$fileCount = (Get-ChildItem $staging -Recurse -File).Count
$sizeMb = (Get-ChildItem $staging -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Ok ("staging: {0} files, {1:N1} MB" -f $fileCount, $sizeMb)

Write-Step '压缩 zip'
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $staging '*') -DestinationPath $zip -CompressionLevel Optimal
if (-not (Test-Path $zip)) { throw 'Compress-Archive 未生成 zip' }

Write-Step '解压校验（临时目录）'
$verify = Join-Path $env:TEMP "$PackageName-verify"
if (Test-Path $verify) { Remove-Item $verify -Recurse -Force }
Expand-Archive -LiteralPath $zip -DestinationPath $verify -Force
foreach ($rel in $required) {
    if (-not (Test-Path (Join-Path $verify $rel))) { throw "zip 解压后缺少: $rel" }
}
$zipCount = (Get-ChildItem $verify -Recurse -File).Count
if ($zipCount -ne $fileCount) { throw "zip 文件数不一致: $zipCount != $fileCount" }
Remove-Item $verify -Recurse -Force
Remove-Item $staging -Recurse -Force

$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
Write-Ok ("打包完成: {0}" -f $zip)
Write-Ok ("大小: {0:N1} MB；文件数: {1}" -f ((Get-Item $zip).Length / 1MB), $zipCount)
Write-Host "SHA256: $hash"
$hashFile = "$zip.sha256.txt"
"$hash  $(Split-Path -Leaf $zip)" | Set-Content -Path $hashFile -Encoding ascii
Write-Ok "校验文件: $hashFile"
