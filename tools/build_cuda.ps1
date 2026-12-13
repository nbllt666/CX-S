<#
.SYNOPSIS
  构建 CX-S 的 C++/CUDA 侧产物（Task 7 / SubTask 7.5）。

.DESCRIPTION
  宿主机（Windows）无 MSVC，编译在 WSL 内用 nvcc 完成：默认发行版 Ubuntu-24.04，
  nvcc = /usr/local/cuda/bin/nvcc，项目路径在 WSL 为 /mnt/c/CX-S。

  产物（均落在 build/cuda/，可重复执行、幂等覆盖）：
    - steer_scalar_cuda_test  A19 host/device 五输出逐 bit 对拍 harness（可执行）
    - steer_apply.o           Step 1–9 kernel（模板 + 显式实例化，仅编译不链接）

  编译命令写死且显式（禁止任何 fast-math）：
    /usr/local/cuda/bin/nvcc -O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo -I<repo>/include -arch=native -o <out> <src>

  禁止：不得在本脚本的任何「实际编译命令行」里加入 --use_fast_math / -ffast-math。
  理由：fast-math 假设无 INF/NaN，会把 `p_pre > +INF` / `p_pre < -INF` 与 hit_* 判定
  优化掉，直接破坏 clamp_lo/clamp_hi 单侧 ±INF 语义与 host/device 逐 bit 一致（A19 ④）。
  该禁令由 tests/test_cuda_contract.py 对「去掉注释后的脚本正文」做静态检查。

.PARAMETER Clean
  先删除 build/cuda/ 再重建。

.PARAMETER Arch
  -arch 取值，默认 native（探测本机 GPU 架构）；探测失败自动回退 sm_75。
#>
[CmdletBinding()]
param(
    [switch]$Clean,
    [string]$Arch = "native"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BuildDir = Join-Path $RepoRoot "build\cuda"
$WslDistro = "Ubuntu-24.04"
$Nvcc = "/usr/local/cuda/bin/nvcc"
# 显式写死的编译选项（见文件头；禁 --use_fast_math / -ffast-math）
$NvccFlags = "-O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo"
$FallbackArch = "sm_75"

function ConvertTo-WslPath {
    param([Parameter(Mandatory = $true)][string]$WinPath)
    $full = [System.IO.Path]::GetFullPath($WinPath)
    $drive = $full.Substring(0, 1).ToLowerInvariant()
    $rest = $full.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

function Invoke-Wsl {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [switch]$AllowFail
    )
    $lines = & wsl.exe -d $WslDistro -u root -- bash -lc $Command 2>&1
    $code = $LASTEXITCODE
    $text = (($lines | ForEach-Object { "$_" }) -join "`n").Trim()
    if ($code -ne 0 -and -not $AllowFail) {
        throw "WSL 命令失败（exit=$code）：$Command`n$text"
    }
    return [pscustomobject]@{ ExitCode = $code; Output = $text }
}

$WslRoot = ConvertTo-WslPath $RepoRoot
$WslInclude = "$WslRoot/include"

Write-Host "[1/4] 检测 WSL（$WslDistro）与 nvcc ..."
$probe = Invoke-Wsl -Command "test -x $Nvcc && $Nvcc --version | tail -n 1" -AllowFail
if ($probe.ExitCode -ne 0) {
    throw "WSL($WslDistro) 内不可用 nvcc（期望 $Nvcc）。请确认 WSL 发行版名与 CUDA toolkit 安装。`n$($probe.Output)"
}
Write-Host "      nvcc: $($probe.Output)"

$gpu = Invoke-Wsl -Command "nvidia-smi --query-gpu=name --format=csv,noheader | head -n 1" -AllowFail
if ($gpu.ExitCode -eq 0 -and $gpu.Output.Length -gt 0) {
    Write-Host "      GPU : $($gpu.Output)"
}
else {
    Write-Host "      GPU : 不可见（编译不需要 GPU；运行 harness 需要）"
}

if ($Clean -and (Test-Path $BuildDir)) {
    Remove-Item -Recurse -Force $BuildDir
    Write-Host "      已清理 $BuildDir"
}
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null

function Invoke-NvccBuild {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$OutputRel,
        [string]$ExtraArgs = ""
    )
    $arch = "-arch=$Arch"
    for ($attempt = 0; $attempt -lt 2; $attempt++) {
        $cmd = "$Nvcc $NvccFlags -I$WslInclude $arch $ExtraArgs -o $OutputRel $Source"
        Write-Host "      $cmd"
        $result = Invoke-Wsl -Command "cd $WslRoot && $cmd" -AllowFail
        if ($result.ExitCode -eq 0) {
            if ($result.Output.Length -gt 0) { Write-Host "      $($result.Output)" }
            return
        }
        if ($arch -eq "-arch=$FallbackArch") {
            throw "编译失败（$Source，$arch）：`n$($result.Output)"
        }
        Write-Warning "-arch=$Arch 失败，回退 $FallbackArch 重试（架构探测不可用时属正常路径）"
        if ($result.Output.Length -gt 0) { Write-Host "      $($result.Output)" }
        $arch = "-arch=$FallbackArch"
    }
}

Write-Host "[2/4] 编译 A19 host/device 对拍 harness ..."
Invoke-NvccBuild -Source "cuda/steer_scalar_cuda_test.cu" -OutputRel "build/cuda/steer_scalar_cuda_test"

Write-Host "[3/4] 编译 Step 1-9 kernel（-c，仅编译不链接）..."
Invoke-NvccBuild -Source "cuda/steer_apply.cu" -OutputRel "build/cuda/steer_apply.o" -ExtraArgs "-c"

Write-Host "[4/4] 构建完成"
Get-ChildItem $BuildDir -File | ForEach-Object { Write-Host "      产物: $($_.FullName)" }
Write-Host "      运行: wsl.exe -d $WslDistro -u root -- bash -lc `"cd $WslRoot && ./build/cuda/steer_scalar_cuda_test`""
