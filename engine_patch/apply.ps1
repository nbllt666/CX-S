<#
.SYNOPSIS
  应用 / 校验 `STEER` 引擎补丁（vendor/strata 下新增 engine/src/steer/ + q36 / q4lite 两个引擎的集成）并刷新清单与 vendor diff。

.DESCRIPTION
  本补丁的改动面（`engine_patch/STEER_PROTOCOL.md` §10）：
  - `engine/src/steer/` 下的新增文件（协议 / 注入核 / 方向表 / 单测）；
  - `engine/src/qwen35/q36_engine.cu`：`STEER` 分支、`steer_phase` 注入点、审计行（q36 集成，单残差流）；
  - `engine/src/q4lite/`：`q4_serve.hpp`（`STEER` 控制行 + 审计行 + decode 的 steer 相位）、`q4_engine.{hpp,cu}`
    （COLD 期方向表 / 绑定 / 四流注入）、`q4_main.cpp`（`--steer-vectors`）、`CMakeLists.txt`（三个 steer 源 + CX-S include）；
  - `engine/cmake/strata_gpu_engine.cmake`：`strata_qwen35` 加三个 steer 源 + CX-S 的 `include/`。
  脚本做四件事：

    1. 清单：校验新增文件是否齐全，把「路径 + 字节数 + SHA256 前 12 位」写进
       `engine_patch/STEER_PROTOCOL.md` 的 STEER-PATCH-MANIFEST 标记块。**幂等**：每次运行是
       “替换标记块内容”而不是追加，重复执行不会累积重复条目。
    2. 集成校验：`strata_qwen35` 与 q4lite 的两个 target 必须已含 steer 源，include 已含 CX-S 的 `include/`；
       两个引擎的 `STEER` 控制行 / 注入点 / 审计行 / `--steer-vectors` 锚点逐条在位。
    3. 改动面：`git -C vendor/strata status --porcelain` **限定在本次触碰的目录**
       （`engine/src/qwen35`、`engine/src/q4lite`、`engine/src/steer`、`engine/cmake/strata_gpu_engine.cmake`）上校验；
       整树检查不可用——vendor 在 Windows 挂载点上签出为 CRLF、仓库 blob 是 LF，整树会命中上万个
       仅换行不同的文件。限定目录内用 `git diff --ignore-cr-at-eol --numstat` 复核“真改动只有本补丁的文件”。
    4. `engine_patch/engine_vendor.diff`：用 `git -C vendor/strata diff`（`--ignore-cr-at-eol`，只含允许的文件）
       重新生成；内容不变则不写（幂等）。

  编译与运行不在本脚本内：见 STEER_PROTOCOL.md §11 / §13.6，以及仓库根 `独立推理服务_…_v4.0.md` §4.1。

.PARAMETER CheckOnly
  只检查与打印，不刷新 STEER_PROTOCOL.md 里的清单块、不重写 engine_vendor.diff（用于 CI / 只读场景）。

.PARAMETER Quiet
  只输出结论行。

.EXAMPLE
  pwsh engine_patch/apply.ps1
  pwsh engine_patch/apply.ps1 -CheckOnly
#>
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VendorRoot = Join-Path $RepoRoot "vendor\strata"
$DocPath = Join-Path $PSScriptRoot "STEER_PROTOCOL.md"
$DiffPath = Join-Path $PSScriptRoot "engine_vendor.diff"
$Q4Cmake = Join-Path $VendorRoot "engine\src\q4lite\CMakeLists.txt"
$Q4Serve = Join-Path $VendorRoot "engine\src\q4lite\q4_serve.hpp"
$Q4EngineHpp = Join-Path $VendorRoot "engine\src\q4lite\q4_engine.hpp"
$Q4EngineCu = Join-Path $VendorRoot "engine\src\q4lite\q4_engine.cu"
$Q4Main = Join-Path $VendorRoot "engine\src\q4lite\q4_main.cpp"
$GpuCmake = Join-Path $VendorRoot "engine\cmake\strata_gpu_engine.cmake"
$ManifestBegin = "<!-- STEER-PATCH-MANIFEST BEGIN -->"
$ManifestEnd = "<!-- STEER-PATCH-MANIFEST END -->"

# 本补丁在 vendor 下新增的文件（相对 vendor/strata）
$VendorAdded = @(
    "engine/src/steer/steer_protocol.h",
    "engine/src/steer/steer_protocol.cpp",
    "engine/src/steer/steer_protocol_test.cpp",
    "engine/src/steer/steer_apply.cu",
    "engine/src/steer/steer_apply_test.cu",
    "engine/src/steer/steer_tables.h",
    "engine/src/steer/steer_tables.cpp",
    "engine/src/steer/steer_tables_test.cpp"
)
# 本补丁在 vendor 下**修改**的既有文件（相对 vendor/strata）：q36 / q4lite 两个引擎的集成与构建
$VendorChanged = @(
    "engine/src/qwen35/q36_engine.cu",
    "engine/cmake/strata_gpu_engine.cmake",
    "engine/src/q4lite/q4_serve.hpp",
    "engine/src/q4lite/q4_engine.hpp",
    "engine/src/q4lite/q4_engine.cu",
    "engine/src/q4lite/q4_main.cpp",
    "engine/src/q4lite/CMakeLists.txt"
)
# 本任务在仓库内新增/修改的文件（相对仓库根）
$RepoAdded = @(
    "engine_patch/STEER_PROTOCOL.md",
    "engine_patch/apply.ps1",
    "engine_patch/engine_vendor.diff",
    "tests/test_engine_patch.py",
    "tests/test_q36_steer_integration.py",
    "tests/test_q4lite_steer_integration.py"
)

function Write-Step {
    param([string]$Text)
    if (-not $Quiet) { Write-Host $Text }
}

function Get-LineNumbers {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Pattern)
    if (-not (Test-Path $Path)) { return @() }
    $lines = Get-Content -Path $Path
    $hits = @()
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -like "*$Pattern*") { $hits += ($i + 1) }
    }
    return $hits
}

# ------------------------------------------------------------------------------------------------ [1/4] 文件清单
Write-Step "[1/4] 校验新增文件 ..."
$missing = @()
foreach ($rel in $VendorAdded) {
    $full = Join-Path $VendorRoot ($rel -replace '/', '\')
    if (-not (Test-Path $full)) { $missing += $rel }
}
foreach ($rel in $RepoAdded) {
    $full = Join-Path $RepoRoot ($rel -replace '/', '\')
    if (-not (Test-Path $full)) { $missing += $rel }
}
if ($missing.Count -gt 0) {
    Write-Host "FLAG 缺失文件：" -ForegroundColor Red
    foreach ($m in $missing) { Write-Host "  - $m" }
    exit 1
}

$rows = New-Object System.Collections.Generic.List[string]
foreach ($rel in ($VendorAdded + $RepoAdded)) {
    if ($rel -eq "engine_patch/STEER_PROTOCOL.md") {
        # 清单写在它内部：自引用哈希会让每次运行都“变脏”，因此只在表格外说明、不列本文件。
        continue
    }
    $isVendor = $VendorAdded -contains $rel
    $full = if ($isVendor) { Join-Path $VendorRoot ($rel -replace '/', '\') } else { Join-Path $RepoRoot ($rel -replace '/', '\') }
    $item = Get-Item $full
    $hash = (Get-FileHash -Algorithm SHA256 -Path $full).Hash.Substring(0, 12).ToLowerInvariant()
    $prefix = if ($isVendor) { "vendor/strata/" } else { "" }
    $rows.Add("| ``$prefix$rel`` | $($item.Length) | ``$hash`` |")
}

$manifest = @()
$manifest += ""
$manifest += "本补丁新增 $(($VendorAdded.Count + $RepoAdded.Count - 1)) 个文件（由 ``engine_patch/apply.ps1`` 生成；重复运行只替换本块，不追加、不累积）："
$manifest += ""
$manifest += "| 文件 | 字节 | SHA256 前 12 位 |"
$manifest += "|---|---|---|"
$manifest += $rows
$manifest += ""
$manifest += "``engine_patch/STEER_PROTOCOL.md``（本文件）不列入表格：清单块写在它内部，自引用哈希会破坏幂等。"
$manifest += ""
$manifest += "修改的既有文件（不入上表，diff 见 ``engine_patch/engine_vendor.diff``）："
$manifest += ""
foreach ($rel in $VendorChanged) { $manifest += "- ``vendor/strata/$rel``" }
$manifest += ""
$manifestBody = ($manifest -join "`n")

if ($CheckOnly) {
    Write-Step "      清单（未写入文档，-CheckOnly）："
    foreach ($r in $rows) { Write-Step "      $r" }
} else {
    $doc = Get-Content -Path $DocPath -Raw -Encoding utf8
    $pattern = [regex]::Escape($ManifestBegin) + "[\s\S]*?" + [regex]::Escape($ManifestEnd)
    if ($doc -notmatch $pattern) {
        Write-Host "FLAG STEER_PROTOCOL.md 缺少清单标记块（$ManifestBegin / $ManifestEnd）" -ForegroundColor Red
        exit 1
    }
    $replacement = $ManifestBegin + "`n" + $manifestBody + "`n" + $ManifestEnd
    $updated = [regex]::Replace($doc, $pattern, { param($m) $replacement })
    if ($updated -ne $doc) {
        Set-Content -Path $DocPath -Value $updated -Encoding utf8 -NoNewline
        Write-Step "      已刷新 STEER_PROTOCOL.md 的清单块（$(($VendorAdded.Count + $RepoAdded.Count - 1)) 个文件）"
    } else {
        Write-Step "      清单块已是最新（无变化，幂等）"
    }
}

# --------------------------------------------------------------------------------------------- [2/4] 集成校验
Write-Step "[2/4] 集成校验（strata_qwen35 的源列表 / include，q36 的 STEER 接入）"

$gpuCmake = Get-Content -Path $GpuCmake -Raw
$missingSources = @()
foreach ($src in @('src/steer/steer_protocol.cpp', 'src/steer/steer_tables.cpp', 'src/steer/steer_apply.cu')) {
    if ($gpuCmake -notlike "*$src*") { $missingSources += $src }
}
if ($missingSources.Count -gt 0) {
    Write-Host "FLAG strata_gpu_engine.cmake 的 strata_qwen35 源列表缺少：" -ForegroundColor Red
    foreach ($m in $missingSources) { Write-Host "  - $m" }
    exit 1
}
if ($gpuCmake -notlike '*cx_steer/scalar_step.hpp*') {
    Write-Host "FLAG strata_gpu_engine.cmake 没有补 CX-S 的 include/（cx_steer/scalar_step.hpp）" -ForegroundColor Red
    exit 1
}
Write-Step "      strata_qwen35: 三个 steer 源 + CX-S include 已在位"

$q36 = Join-Path $VendorRoot "engine\src\qwen35\q36_engine.cu"
foreach ($anchor in @('line.rfind("STEER ", 0) == 0', 'steer_apply_layer_launch_pathb(',
                     'steer_phase', 'INFO steer_audit', '--steer-vectors')) {
    $hits = @(Get-LineNumbers -Path $q36 -Pattern $anchor)
    if ($hits.Count -eq 0) {
        Write-Host "FLAG q36_engine.cu 缺少集成锚点：$anchor" -ForegroundColor Red
        exit 1
    }
    Write-Step "      q36_engine.cu:$($hits[0])  $anchor"
}
Write-Step ""

# q4lite（Qwen4）：协议 / 方向表 / 注入核的源列表 + CX-S include
$q4CmakeText = Get-Content -Path $Q4Cmake -Raw
$missingQ4Sources = @()
foreach ($src in @('src/steer/steer_protocol.cpp', 'src/steer/steer_tables.cpp', 'src/steer/steer_apply.cu')) {
    if ($q4CmakeText -notlike "*$src*") { $missingQ4Sources += $src }
}
if ($missingQ4Sources.Count -gt 0) {
    Write-Host "FLAG q4lite/CMakeLists.txt 的源列表缺少：" -ForegroundColor Red
    foreach ($m in $missingQ4Sources) { Write-Host "  - $m" }
    exit 1
}
if ($q4CmakeText -notlike '*cx_steer/scalar_step.hpp*') {
    Write-Host "FLAG q4lite/CMakeLists.txt 没有补 CX-S 的 include/（cx_steer/scalar_step.hpp）" -ForegroundColor Red
    exit 1
}
Write-Step "      q4lite: 三个 steer 源 + CX-S include 已在位"

# q4lite 的集成锚点：`STEER` 控制行 / 注入点 / steer 相位 / 审计行 / 启动参数
$q4Anchors = @(
    @{ File = $Q4Serve;     Pattern = 'line.rfind("STEER ", 0) == 0' },
    @{ File = $Q4Serve;     Pattern = 'steer_audit(E);' },
    @{ File = $Q4Serve;     Pattern = 'E.forward(&next, 1, 1, &lg, err, nullptr, true)' },
    @{ File = $Q4EngineHpp; Pattern = 'bool steer_phase = false' },
    @{ File = $Q4EngineCu;  Pattern = 'steer_apply_layer_launch_pathb(' },
    @{ File = $Q4EngineCu;  Pattern = 'const bool steer_now = steer_phase && steer_active();' },
    @{ File = $Q4EngineCu;  Pattern = 'ERR steer_tables:' },
    @{ File = $Q4EngineCu;  Pattern = 'INFO steer_audit' },
    @{ File = $Q4Main;      Pattern = '--steer-vectors' }
)
foreach ($a in $q4Anchors) {
    $hits = @(Get-LineNumbers -Path $a.File -Pattern $a.Pattern)
    if ($hits.Count -eq 0) {
        Write-Host "FLAG $($a.File) 缺少集成锚点：$($a.Pattern)" -ForegroundColor Red
        exit 1
    }
    $relQ4 = $a.File.Substring($VendorRoot.Length + 1)
    Write-Step "      $relQ4`:$($hits[0])  $($a.Pattern)"
}

# --------------------------------------------------------------------------------------------- [3/4] 改动面
Write-Step ""
Write-Step "[3/4] git -C vendor/strata 改动面（限定本次触碰的目录）..."
$git = Get-Command git -ErrorAction SilentlyContinue
if ($null -eq $git) {
    Write-Host "FLAG 未找到 git，无法校验 vendor/strata 的工作区" -ForegroundColor Red
    exit 1
}

$allowedPrefix = "engine/src/steer/"
$allowedExact = @("PIN.json") + $VendorChanged   # PIN.json 由 vendor 打包产生、本就未跟踪，不属于本补丁
$scope = @("engine/src/qwen35", "engine/src/q4lite", "engine/src/steer", "engine/cmake/strata_gpu_engine.cmake")
$statusLines = @(& git -C $VendorRoot status --porcelain -- $scope)
$statusLines = @($statusLines | Where-Object { $_ -and $_.Trim().Length -gt 0 })

$violations = @()
$touched = @()
foreach ($line in $statusLines) {
    $path = $line.Substring(3).Trim()
    if ($path -match '->') { $path = ($path -split '->')[-1].Trim() }
    $path = $path.Trim('"')
    $touched += $path
    if ($path.StartsWith($allowedPrefix)) { continue }
    if ($allowedExact -contains $path) { continue }
    $violations += "$($line.Trim())"
}

if ($violations.Count -gt 0) {
    Write-Host "FLAG vendor/strata 出现允许范围外的改动：" -ForegroundColor Red
    foreach ($v in $violations) { Write-Host "  $v" }
    Write-Host "  允许：engine/src/steer/ 下的新增文件、q36_engine.cu、q4lite 的五个文件、strata_gpu_engine.cmake、PIN.json"
    exit 1
}

Write-Step "      允许范围内的改动 $($touched.Count) 项："
foreach ($t in $touched) { Write-Step "        $t" }

# 真改动复核：--ignore-cr-at-eol 下限定目录里只应出现本补丁的文件（CRLF 噪音不计）
$numstat = @(& git -C $VendorRoot diff --ignore-cr-at-eol --numstat -- $scope)
$realChanged = @()
foreach ($line in $numstat) {
    if ($line -match '^\S+\s+\S+\s+(.+)$') { $realChanged += $Matches[1].Trim() }
}
$unexpected = @()
foreach ($p in $realChanged) {
    if ($allowedExact -contains $p) { continue }
    if ($p.StartsWith($allowedPrefix)) { continue }
    $unexpected += $p
}
if ($unexpected.Count -gt 0) {
    Write-Host "FLAG 限定目录内出现允许范围外的真改动：" -ForegroundColor Red
    foreach ($u in $unexpected) { Write-Host "  - $u" }
    exit 1
}
Write-Step "      真改动（忽略换行差异）$($realChanged.Count) 个文件，全部在允许范围内"

# --------------------------------------------------------------------------------------------- [4/4] vendor diff
Write-Step ""
Write-Step "[4/4] 生成 engine_patch/engine_vendor.diff（只含允许的文件）..."
$header = @(
    "# engine_patch/engine_vendor.diff — vendor/strata 上的集成改动（只含本任务允许的文件）",
    "#",
    "# 生成：git -C vendor/strata diff --ignore-cr-at-eol -- engine/src/qwen35/q36_engine.cu engine/cmake/strata_gpu_engine.cmake `",
    "#         engine/src/q4lite/q4_serve.hpp engine/src/q4lite/q4_engine.hpp engine/src/q4lite/q4_engine.cu `",
    "#         engine/src/q4lite/q4_main.cpp engine/src/q4lite/CMakeLists.txt",
    "#       git -C vendor/strata diff --no-index --ignore-cr-at-eol /dev/null engine/src/steer/steer_protocol.h",
    "# --ignore-cr-at-eol：vendor 在 Windows 挂载点上签出为 CRLF，而仓库 blob 是 LF，普通 diff 会把整文件都算成改动。",
    "#",
    "# 未跟踪的新文件（engine/src/steer/ 其余 7 个）不在此 diff 内：它们由 engine_patch/apply.ps1 的清单校验。",
    ""
)
$body = @(& git -C $VendorRoot diff --ignore-cr-at-eol -- $VendorChanged)
foreach ($f in @("engine/src/steer/steer_protocol.h")) {
    $body += @(& git -C $VendorRoot diff --no-index --ignore-cr-at-eol -- /dev/null $f 2>$null)
}
$diffText = (($header + $body) -join "`n") + "`n"
if ($body.Count -eq 0) {
    Write-Host "FLAG 未能生成 vendor diff（git diff 输出为空）" -ForegroundColor Red
    exit 1
}
if ($CheckOnly) {
    Write-Step "      （-CheckOnly：不写入 engine_vendor.diff，行数 $(($diffText -split "`n").Count)）"
} else {
    $old = if (Test-Path $DiffPath) { Get-Content -Path $DiffPath -Raw -Encoding utf8 } else { "" }
    if ($old -ne $diffText) {
        Set-Content -Path $DiffPath -Value $diffText -Encoding utf8 -NoNewline
        Write-Step "      已重写 engine_vendor.diff（$(($diffText -split "`n").Count) 行）"
    } else {
        Write-Step "      engine_vendor.diff 已是最新（无变化，幂等）"
    }
}

Write-Host "STEER_PATCH_OK files=$($VendorAdded.Count + $RepoAdded.Count - 1) changed=$($VendorChanged.Count) steer_changes=$($touched.Count)"
exit 0
