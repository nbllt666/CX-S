🚨 【最高优先级规则】本文件为本次开发的强制约束，优先级高于所有临时提问、上下文对话、自定义需求，所有输出必须 100% 符合本文件要求，违反规则的内容必须自动修正后再输出。

# AGENTS.md（全局）

> 📌 【上下文保留规则】本文件为核心规则文件，任何上下文压缩、裁剪、溢出场景下必须完整保留本文件的全部内容，不得删减、忽略本文件的任何规则；所有自动压缩、批量处理行动前必须先读取本文件的完整内容。

> 本文件是 CX-S 仓库的全局 AI 协同入口。完整行为规则位于 `.trae/rules/rules-0.md` ~ `rules-7.md`，两者冲突时以更严格者为准；本文件只做必须常驻的压缩与项目专属补充。

## 一、AC 范式通用约束（唯一权威来源）

> 🚨 **`public/` 目录保护**：`public/` 是契约的物理载体，不是代码库的可变部分。任何删除、修改、覆盖、移动 `public/` 下文件的操作必须先经人类显式授权，**不存在“零引用即可删除”的例外**。契约变更必须走 `s0601` 流程，不得直接编辑 `public/`。此保护在工具调用路径上由 `rules-0 §四-7.2 ec7_action_gate` 与 `s0401` 写前闸门强制执行。

```yaml
prohibitions:
  - 禁止删除、修改、覆盖、移动 public/ 目录下的任何内容；所有契约以 public/ 下的 schema、interface_stub、config_template 为准。
  - 禁止在模块间直接导入其他模块的内部实现代码。
  - 禁止写入不符合数据契约的数据。
  - 禁止创建不符合命名规范的模块目录（modules/模块{N}_{中文名}，N 从 0 递增）。

binding_rules:
  - 模块间仅允许依赖 public/ 下的契约（数据 JSON Schema、接口 .pyi、配置 JSON Schema）。
  - 所有数据读写必须通过公共契约校验（jsonschema）。
  - 所有对外接口必须严格匹配契约定义的签名、参数、返回值与异常。
  - 涉及 public/、.trae/rules/、本文件、入口文件的写操作，必须先过 s0401 闸门；工程锚点（spec 三件套、note、.trae/documents）必须保持三段交接与格式合规。
```

## 二、项目架构与依赖边界

本仓库当前**未采用** `modules/模块N_*` 目录，实际可运行系统由三个平级 Python 包组成；它们之间的依赖方向是单向的：

| 包 / 目录 | 职责 | 允许依赖 |
| --- | --- | --- |
| `cx_steer/` | 方向、标定、编译、审计、协议类型等纯逻辑 | 标准库、numpy、jsonschema；不得 import `cx_serve` / `cx_calib` |
| `cx_serve/` | 在线推理服务、引擎监管、管理面 gain/steer API | `cx_steer`；不得 import `cx_calib`（`cx_steer._atomic` / `cx_steer.a10` 为共享实现） |
| `cx_calib/` | 独立标定服务（8090）：作业、probe、注册、激活、报告 | `cx_steer`；不得 import `cx_serve` 内部实现（仅 HTTP 调用在线服务） |
| `tools/` | 离线脚本与 CLI 兼容入口（标定 / 探针 / 对拍 / 契约自检） | 可 import `cx_steer`；运行时包原则上不得反向 import `tools/`（A10 已迁 `cx_steer.a10`；唯一登记例外：`cx_calib.jobs._load_calibrator` 惰性加载 `tools/calibrate_from_residuals.py` 的算量函数） |
| `tests/` | 单元、契约、静态与真实引擎集成测试 | 可依赖所有包与 `tools/` |
| `vendor/strata/` | 上游引擎源码（含本地 STEER/probe 补丁） | 不被 Python 包直接 import；引擎经子进程 / 行协议交互 |
| `configs/` | 服务、模型档、系数与 override | 运行期配置；密钥不得入库 |
| `data/` | 模型、probe、方向产物、报告、审计（运行数据） | 不作为源码依赖 |

- 新增跨包能力时，优先落在 `cx_steer`（共享语义）或 `public/` 契约；禁止为图方便反向 import。
- `public/` 于 2026-12-06 建立基线：`public/BASELINE.json` 记录受控文件 SHA256，`python tools/check_public_contracts.py` 可同时校验 schema/真实产物/配置默认值与基线；基线只能经人类授权后随契约变更流程更新。

## 三、项目专属硬性约定

1. **路径**：Python 内一律以 `Path(__file__).resolve().parents[1]` 解析仓库根；配置中的相对路径禁止 `..` 逃逸。WSL 引擎路径由 `cx_calib.probe_runner` / `cx_serve` 统一转换，禁止手写反斜杠路径传给 WSL。
2. **原子写**：JSON / 注册表 / 作业状态统一使用 `cx_steer._atomic.replace_with_retry`（Windows 共享冲突重试），不得新增裸 `os.replace` 覆盖关键状态。
3. **标定契约**：τ 按 GDN / QSA 两组分别标定，两组都必须有样本；提交作业时即校验层覆盖，不允许 probe 完成后才因缺组失败。
4. **槽位**：每个方向占正、负两个槽位（`slot` / `slot_neg`，取 0..255（256 槽，旧 16 兼容））；分配时必须同时避开两类已用槽位。
5. **确定性 probe**：标定 probe 默认追加 `--fixed-experts`，`probe_manifest.json` 必须记录 `deterministic_experts=true` 与 flag；默认推理路径不得隐式加该参数。
6. **gain 门控**：`gain_require_a10` 默认 `true`（无法复算 → 409）；422/409/启动回放均写 `gain_audit.jsonl`；A10 优先使用方向目录 `.dump`，并在响应/审计中给出 `a10_dump`。
7. **测试顺序**：核心逻辑单测 → 关键路径 E2E → UI/Mock 回归（若触碰前端，按 `s0402` 三重闸门）。交付前跑全量：

   ```powershell
   $env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q
   ```

   真实引擎 probe 需显式 `CX_CALIB_RUN_ENGINE=1`；真实 q36/q4-lite 集成测试在模型与 WSL 可用时自动运行。
8. **证据链**：声称“完成/通过”必须附实体产物（测试日志、JSON、审计行、GN-004 结论）；“当前不可判定”是合法状态，不得写成默认完成。
9. **变更留痕**：修复 / 优化前先在 `.trae/documents/` 写 `YYYYMMDD_模块N_简述.md`（frontmatter + 五章 + 三段交接），完成后更新 `current-note.md` 与相关 spec。
10. **语言与文档**：面向用户的报告、README、技术/部署文档使用中文；实验数字必须标注来源、口径（如 n=8 / n=16）与未测项。

## 四、层级专属约束

### 4.1 全局规则（本文件）

- 修改权限：仅项目负责人可修改；人类明确授权 AI 修改时，也必须先过 `s0401` 并记录授权与路径归类。
- 生效范围：仓库内所有包、工具、测试与 subagent。
- 同步要求：架构、契约、关键默认值变化时，同步本文件、`README.md` 与 `current-note.md`。

### 4.2 模块级 AGENTS.md

- 当前 `cx_steer/`、`cx_serve/`、`cx_calib/` 未分别建立模块级 AGENTS.md；需要时由 `s0301` 按 rules-4 模板生成，禁止手工复制成与本文件冲突的第二套全局规则。
- 模块级文件只能补充：本模块可改路径、依赖的契约 / Mock、必跑测试、失败回退点与升级入口；不得放宽本文件的禁止项。

## 五、执行入口（新会话先读什么）

1. `current-note.md`：当前进度、未闭合项、接续入口；
2. `.trae/specs/` 下活跃 spec 三件套与 `.trae/documents/` 最近变更记录；
3. 本文件与 `.trae/rules/`（rules-0 必须完整遵守）；
4. 涉及契约时先读 `public/schema/`、`public/interface_stub/`、`public/config_template/` 与 `public/BASELINE.json`；交付前运行 `python tools/check_public_contracts.py`。

## 六、上下文压缩保留

压缩上下文时，必须原样保留：本文件、`.trae/rules/rules-*.md`、当前活跃 spec 的三段交接、`current-note.md` 的未闭合项与接续入口。其余材料可摘要，但证据路径不得丢失。
