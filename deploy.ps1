<#
.SYNOPSIS
  CX-S 一键部署：安装依赖 / 下载或复制模型 / 环境自检。

.EXAMPLE
  .\deploy.ps1 install
  .\deploy.ps1 model-download
  .\deploy.ps1 model-copy -ModelFile D:\models\Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf
  .\deploy.ps1 model-wsl-copy
  .\deploy.ps1 check
#>
[CmdletBinding()]
param(
    [ValidateSet('install', 'check', 'model-download', 'model-copy', 'model-wsl-copy', 'all')]
    [string]$Action = 'check',

    [string]$ModelFile = '',
    [string]$Distro = 'Ubuntu-24.04',
    [string]$WslModelDir = '/opt/models',
    [switch]$SkipWslCopy
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\deploy_common.ps1')

$root = Get-CxRoot
Set-Location $root

function Install-CxPythonDeps {
    Write-Step '检查 Python'
    $python = Get-CxPython -Root $root
    $version = & $python --version 2>&1
    if ($LASTEXITCODE -ne 0) { throw "未找到 Python 3.11+（$python）；请先安装 Python 并加入 PATH。" }
    Write-Ok $version

    $minor = & $python -c "import sys; print(sys.version_info.minor)"
    $major = & $python -c "import sys; print(sys.version_info.major)"
    if ([int]$major -lt 3 -or ([int]$major -eq 3 -and [int]$minor -lt 11)) {
        throw "需要 Python >= 3.11，当前 $version"
    }

    if ($python -eq 'python') {
        Write-Step '创建虚拟环境 .venv'
        if (-not (Test-Path (Join-Path $root '.venv'))) {
            & python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw '创建 .venv 失败' }
        }
        $python = Get-CxPython -Root $root
    }

    Write-Step '安装项目与运行依赖（pip install -e .[dev]）'
    & $python -m pip install --upgrade pip
    & $python -m pip install -e ".[dev]"
    if ($LASTEXITCODE -ne 0) { throw 'pip 安装失败，请检查网络 / 代理 / Python 版本。' }
    & $python -c "import uvicorn, transformers, fastapi, numpy, yaml, jsonschema; print('deps OK')"
    if ($LASTEXITCODE -ne 0) { throw '依赖导入自检失败' }
    Write-Ok 'Python 依赖安装完成'
}

function Copy-CxModelToData {
    param([string]$Source)
    if (-not $Source) { throw 'model-copy 需要 -ModelFile <完整路径>' }
    if (-not (Test-Path $Source -PathType Leaf)) { throw "模型文件不存在: $Source" }
    $item = Get-Item $Source
    if ($item.Length -ne $script:CxModelBytes) {
        throw "模型大小不符：$($item.Length) != $script:CxModelBytes；请确认是 UD-Q4_K_XL 完整权重。"
    }
    $destDir = Join-Path $root 'data\models'
    New-Item -ItemType Directory -Force $destDir | Out-Null
    $dest = Join-Path $destDir $script:CxModelName
    if ((Test-Path $dest) -and (Get-Item $dest).Length -eq $script:CxModelBytes) {
        Write-Ok "data\models 已有完整模型，跳过复制"
        return
    }
    Write-Step "复制模型到 data\models（约 23 GB，耗时取决于磁盘）"
    Copy-Item -LiteralPath $Source -Destination $dest -Force
    Write-Ok '模型已复制到 data\models'
}

function Copy-CxModelToWsl {
    Write-Step "复制模型到 WSL $WslModelDir（ext4；约 23 GB）"
    $winModel = Join-Path $root "data\models\$script:CxModelName"
    if (-not (Test-Path $winModel)) {
        throw "缺少 $winModel；请先 model-download 或 model-copy。"
    }
    if (Test-CxWslModel -Distro $Distro -WslModelDir $WslModelDir) {
        Write-Ok "WSL 已有完整模型：$WslModelDir/$script:CxModelName"
        return
    }
    $wslSource = ConvertTo-CxWslPath $winModel
    $result = Invoke-CxWsl -Distro $Distro -Command "mkdir -p '$WslModelDir' && cp '$wslSource' '$WslModelDir/$script:CxModelName' && stat -c %s '$WslModelDir/$script:CxModelName'"
    if ($result.Code -ne 0) { throw "复制到 WSL 失败：$($result.Text)" }
    Write-Ok "WSL 模型就绪（$($result.Text) bytes）"
}

function Invoke-CxCheck {
    Write-Step '仓库路径与配置'
    Sync-CxRepoPaths -Root $root -Distro $Distro
    Write-Ok "ROOT=$root"

    $python = Get-CxPython -Root $root
    $null = & $python --version 2>&1
    if ($LASTEXITCODE -eq 0) { Write-Ok "Python: $(& $python --version 2>&1)" }
    else { Write-Warn 'Python 依赖未安装：先执行 .\deploy.ps1 install' }

    Write-Step 'WSL 与 GPU'
    $wsl = Invoke-CxWsl -Distro $Distro -Command "nvidia-smi --query-gpu=index,memory.total --format=csv,noheader"
    if ($wsl.Code -ne 0) {
        Write-Warn "WSL/$Distro 不可用: $($wsl.Text)"
    } else {
        Write-Ok "WSL 可用`n$($wsl.Text)"
    }

    $wslEngine = Invoke-CxWsl -Distro $Distro -Command "test -x '$(ConvertTo-CxWslPath (Join-Path $root 'build\engine\strata-q36'))' && echo ENGINE_OK || echo ENGINE_MISSING"
    if ($wslEngine.Text -match 'ENGINE_OK') { Write-Ok 'WSL 内引擎可执行' }
    else { Write-Warn 'WSL 内引擎不存在或不可执行' }

    $engine = Join-Path $root 'build\engine\strata-q36'
    if (Test-Path $engine) { Write-Ok "引擎存在: $engine ($((Get-Item $engine).Length) B)" }
    else { Write-Warn "缺少引擎 $engine；需运行 scripts/wsl_build.sh qwen36 重新构建" }

    $tokenizer = Join-Path $root 'data\models\tokenizer_qwen36'
    if ((Test-Path (Join-Path $tokenizer 'tokenizer.json')) -or (Get-ChildItem $tokenizer -File -ErrorAction SilentlyContinue)) {
        Write-Ok "tokenizer 存在: $tokenizer"
    } else { Write-Warn "tokenizer 缺失/为空: $tokenizer" }

    Write-Step '模型'
    $winModel = Join-Path $root "data\models\$script:CxModelName"
    if ((Test-Path $winModel) -and (Get-Item $winModel).Length -eq $script:CxModelBytes) {
        Write-Ok 'data\models 模型完整'
    } else { Write-Warn 'data\models 缺少完整模型（不影响使用已位于 WSL 的模型）' }

    if (Test-CxWslModel -Distro $Distro -WslModelDir $WslModelDir) {
        Write-Ok "WSL ext4 模型完整: $WslModelDir/$script:CxModelName"
    } else {
        Write-Warn "WSL 模型未就绪：执行 .\deploy.ps1 model-wsl-copy 或 model-download 后按文档复制"
    }

    Write-Step '端口'
    foreach ($port in 8088, 8090) {
        if (Test-CxPortListening $port) { Write-Warn "端口 $port 已被占用（若为本包服务可忽略）" }
        else { Write-Ok "端口 $port 空闲" }
    }

    Write-Step 'public 契约自检'
    if (Test-Path (Join-Path $root 'tools\check_public_contracts.py')) {
        & $python tools/check_public_contracts.py
        if ($LASTEXITCODE -ne 0) { Write-Warn '契约自检未通过；请查看上方输出' }
    }
}

try {
    switch ($Action) {
        'install' { Install-CxPythonDeps }
        'model-download' {
            Install-CxPythonDeps
            & $python scripts/fetch_models.py --only qwen36
            if ($LASTEXITCODE -ne 0) { throw '模型下载/校验失败' }
            if (-not $SkipWslCopy) { Copy-CxModelToWsl }
        }
        'model-copy' {
            Copy-CxModelToData -Source $ModelFile
            if (-not $SkipWslCopy) { Copy-CxModelToWsl }
        }
        'model-wsl-copy' { Copy-CxModelToWsl }
        'check' { Invoke-CxCheck }
        'all' {
            Install-CxPythonDeps
            if (-not (Test-CxWslModel -Distro $Distro -WslModelDir $WslModelDir)) {
                $winModel = Join-Path $root "data\models\$script:CxModelName"
                if (Test-Path $winModel) { Copy-CxModelToWsl }
                else { Write-Warn '跳过模型准备：data\models 无权重；请稍后执行 model-download / model-copy' }
            }
            Invoke-CxCheck
        }
    }
} catch {
    Write-Fail $_.Exception.Message
    exit 1
}
