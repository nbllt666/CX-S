# CX-S 快速部署包（Windows + WSL2）

本包用于快速部署 **方向标定服务（:8090）** 与 **在线推理 / 注入服务（:8088）**。
包含 Python 源码、已构建的 Linux 引擎 `strata-q36`、tokenizer、示例方向 `serene`、配置与全部部署文档；
**不包含 22.85 GB 模型权重**，首次使用需下载或从本机复制。

## 1. 环境要求

| 项 | 要求 |
| --- | --- |
| OS | Windows 10/11 + WSL2，发行版 `Ubuntu-24.04` |
| Python | 3.11+（`python --version`） |
| WSL GPU | NVIDIA 驱动 + CUDA（引擎在 WSL 内运行；`nvidia-smi` 可用） |
| 显存/内存 | 20 GB 级显存 + 足够主机内存（`--expert-vram 8` 允许专家走内存） |
| 磁盘 | 模型约 23 GB；WSL ext4 还需一份副本（约 23 GB） |

> 模型必须放在 WSL ext4（`/opt/models`），不要从 `/mnt/c` 流式读取大权重，否则可能导致 WSL 崩溃或引擎静默退出。

## 2. 三步启动

在本目录（解压后的 `CX-S`）打开 **PowerShell 7**（也可双击 `deploy.bat`，完成后按任意键关闭）：

```powershell
# 1) 安装 Python 依赖（建议虚拟环境；已安装可重复执行）
.\deploy.ps1 install

# 2) 准备模型：三选一
.\deploy.ps1 model-download                 # 从 HuggingFace 下载并校验（约 23 GB）
# .\deploy.ps1 model-copy -ModelFile D:\models\Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf
# .\deploy.ps1 model-wsl-copy                # 已下载到 data\models 时复制进 WSL /opt/models

# 3) 自检并启动两个服务（各开一个独立窗口）
.\deploy.ps1 check
.\start-all.ps1
```

`start-all.bat` / `stop-all.bat` 分别对应启动与停止。

启动后：

- 推理服务：`http://127.0.0.1:8088/healthz`（首次加载模型约 1 分钟，`engine.ok=true` 后可用）
- 标定服务：`http://127.0.0.1:8090/healthz`
- 停止：`.\stop-all.ps1`

也可以分别启动：

```powershell
.\start-serve.ps1     # 8088，管理面开启
.\start-calib.ps1     # 8090
```

## 3. 脚本说明

| 脚本 | 作用 |
| --- | --- |
| `deploy.ps1 install` | 创建 `.venv` 并 `pip install -e ".[dev]"`；若已在虚拟环境则直接安装 |
| `deploy.ps1 check` | 检查 Python、WSL、引擎、模型、tokenizer、配置路径、端口占用与 public 契约 |
| `deploy.ps1 model-download` | 调用 `scripts/fetch_models.py --only qwen36` 下载并校验模型 |
| `deploy.ps1 model-copy -ModelFile <路径>` | 把已有权重复制到 `data\models`（校验大小），再复制到 WSL `/opt/models` |
| `deploy.ps1 model-wsl-copy` | 把 `data\models` 中已有权重复制到 WSL `/opt/models` |
| `start-serve.ps1` | 启动 `cx_serve`，使用 `serene` 示例方向，端口 8088 |
| `start-calib.ps1` | 启动 `cx_calib`，端口 8090 |
| `start-all.ps1` | 两个独立 PowerShell 窗口启动；日志写入 `data\reports\` |
| `stop-all.ps1` | 停止本包启动的 8088/8090 进程，并可选择停止 WSL 引擎 |
| `package.ps1` | 从源码仓库重新制作同结构 zip（排除权重/dump/缓存） |

常用参数：

```powershell
.\start-serve.ps1 -Port 8088 -DirectionId serene_20261205193635
.\start-calib.ps1 -Port 8090
.\stop-all.ps1 -StopEngine     # 同时 pkill WSL 内 strata-q36
```

## 4. 验证注入

```powershell
# 引擎就绪后：
Invoke-RestMethod http://127.0.0.1:8088/healthz -NoProxy

# gain 门控：0.08 应 200；5.0 应 422 a10_violation（示例方向自带 .dump）
Invoke-RestMethod http://127.0.0.1:8088/v1/admin/steer/gain -Method Post `
  -ContentType 'application/json' -Body '{"alpha_norm":0.08}' -NoProxy

# 标定服务健康：
Invoke-RestMethod http://127.0.0.1:8090/healthz -NoProxy
```

OpenAI 兼容对话：

```powershell
Invoke-RestMethod http://127.0.0.1:8088/v1/chat/completions -Method Post `
  -ContentType 'application/json' -NoProxy `
  -Body '{"model":"qwen3.6:35a3b","messages":[{"role":"user","content":"用一句话说明什么是平静"}],"max_tokens":32}'
```

## 5. 目录与配置

- `configs/models/qwen36_wsl.yaml`：引擎路径与模型路径；脚本会在启动前自动把
  `/mnt/c/CX-S` 前缀改写为**本包实际目录**（仅当仍是旧默认路径时）。
- `configs/calibration_service.yaml`：标定端口、tokenizer、probe 引擎参数；同样自动改写仓库路径。
- `configs/demo_coeffs.json`：注入系数；新方向需登记后才会产生注入单元。
- `data/generated/directions/serene_20261205193635/`：可直接使用的示例方向与 `.dump`（约 221 MB）。
- `data/generated/calib_qwen36/`：124 条语料的基线标定与 A10 回落语料（约 29 MB）。
- `data/reports/`：服务日志、审计、测试报告。
- `public/`：数据/接口/配置契约与 SHA256 基线；`python tools/check_public_contracts.py` 可自检。

## 6. 常见问题

1. **`WinError 193` / 无法直接执行引擎**：必须通过 `wsl.exe` 启动，本包配置已这样设置。
2. **引擎 READY 超时或 WSL 崩溃**：确认模型在 `/opt/models`（ext4），不要用 `/mnt/c` 上的权重。
3. **8088/8090 被占用**：`Get-NetTCPConnection -LocalPort 8088,8090 -State Listen`；换端口时需同步
   `configs/calibration_service.yaml` 的 `inference_base_url`。
4. **激活返回 404/502**：推理服务必须以管理面启动（`start-serve.ps1` 已设置 `CX_SERVE_ADMIN_ENABLED=1`）。
5. **新方向没有注入效果**：检查 `configs/demo_coeffs.json` 是否登记该方向的 `alpha_norm/g_raw`，并重新激活。
6. **A10 返回 409**：`gain_require_a10=true` 时无法复算会拒绝；先确认方向目录 `.dump` 存在。
7. **probe 编码失败**：确认 `data/models/tokenizer_qwen36` 完整（约 22 MB）。
8. **重新构建引擎**：需要 WSL 内 CUDA 13.3 / cmake / ninja；执行
   `wsl.exe -d Ubuntu-24.04 -u root -- bash /mnt/c/<路径>/CX-S/scripts/wsl_build.sh qwen36`。

完整说明：[部署文档](docs/部署文档_自定义方向标定服务.md) · [技术文档](docs/技术文档_自定义方向标定服务.md) · [实验总报告](data/reports/实验总报告_方向标定与注入_20261205.md)。
