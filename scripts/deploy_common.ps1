# CX-S 部署脚本公共函数（由 deploy.ps1 / start-*.ps1 / stop-all.ps1  dot-source）。
Set-StrictMode -Version Latest

$script:CxRoot = Split-Path -Parent $PSScriptRoot
$script:CxModelName = 'Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf'
$script:CxModelBytes = 22853663008
$script:CxDefaultDirection = 'serene_20261205193635'

function Get-CxRoot {
    if ($script:CxRoot) { return $script:CxRoot }
    return (Split-Path -Parent $PSScriptRoot)
}

function Write-Step([string]$Message) {
    Write-Host "`n[STEP] $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "[ OK ] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[WARN] $Message" -ForegroundColor Yellow
}

function Write-Fail([string]$Message) {
    Write-Host "[FAIL] $Message" -ForegroundColor Red
}

function Get-CxPython {
    param([string]$Root = (Get-CxRoot))
    $venvPython = Join-Path $Root '.venv\Scripts\python.exe'
    if (Test-Path $venvPython) { return $venvPython }
    return 'python'
}

function ConvertTo-CxWslPath {
    param([Parameter(Mandatory = $true)][string]$WindowsPath)
    $full = [System.IO.Path]::GetFullPath($WindowsPath)
    $drive = $full.Substring(0, 1).ToLowerInvariant()
    $rest = $full.Substring(2).Replace('\', '/')
    return "/mnt/$drive$rest"
}

function Invoke-CxWsl {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [string]$Distro = 'Ubuntu-24.04'
    )
    # Windows PowerShell 5.1 会把原生命令 stderr 当成错误记录；
    # 这里临时降级，统一用退出码 + 文本判断，避免 WSL 的警告直接中断部署。
    $oldPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & wsl.exe -d $Distro -u root -- bash -lc $Command 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $oldPreference
    }
    $text = (($output | ForEach-Object { "$_" }) -join "`n").Trim()
    return [pscustomobject]@{ Code = $code; Text = $text }
}

function Sync-CxRepoPaths {
    <#
      把配置里旧的 /mnt/c/CX-S 引擎路径替换为当前解压目录的 WSL 路径。
      只替换这一固定前缀，避免改动模型路径 /opt/models 或其它配置。
    #>
    param(
        [string]$Root = (Get-CxRoot),
        [string]$Distro = 'Ubuntu-24.04'
    )
    $wslRoot = ConvertTo-CxWslPath $Root
    $old = '/mnt/c/CX-S'
    $targets = @(
        (Join-Path $Root 'configs\models\qwen36_wsl.yaml'),
        (Join-Path $Root 'configs\calibration_service.yaml')
    )
    foreach ($path in $targets) {
        if (-not (Test-Path $path)) { continue }
        $text = [System.IO.File]::ReadAllText($path)
        if ($text.Contains($old)) {
            $updated = $text.Replace($old, $wslRoot)
            [System.IO.File]::WriteAllText($path, $updated, [System.Text.UTF8Encoding]::new($false))
            Write-Ok ("已同步路径: {0} -> {1}" -f (Split-Path -Leaf $path), $wslRoot)
        }
    }
}

function Test-CxPortListening {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    return $null -ne $conn
}

function Get-CxPortProcess {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -eq $conn) { return $null }
    return Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
}

function Assert-CxPortFree {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -ne $conn) {
        $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        $name = if ($proc) { $proc.ProcessName } else { 'unknown' }
        throw "端口 $Port 已被 $name (PID $($conn.OwningProcess)) 占用；请先运行 .\stop-all.ps1 或换端口。"
    }
}

function Test-CxWslModel {
    param(
        [string]$Distro = 'Ubuntu-24.04',
        [string]$WslModelDir = '/opt/models'
    )
    $result = Invoke-CxWsl -Distro $Distro -Command "test -f '$WslModelDir/$script:CxModelName' && stat -c %s '$WslModelDir/$script:CxModelName' || echo MISSING"
    if ($result.Code -ne 0) { return $false }
    $number = ($result.Text -split "`n" | Where-Object { $_.Trim() -match '^\d+$' } | Select-Object -Last 1)
    if ($null -eq $number) { return $false }
    return ([long]$number.Trim() -eq $script:CxModelBytes)
}
