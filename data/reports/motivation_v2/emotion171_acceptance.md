# 171 情绪方向体系 T9 验收报告（AC-1 ~ AC-17）

- 生成时间：2026-12-13T21:40:11+08:00
- 脚本：`build/motivation_v2/emotion171/verify_emotion171.py`
- 汇总：**fail**（pass 12 / fail 2 / unknown 3）
- 聚合规则：任一 fail → fail；否则有 unknown → partial；全 pass → pass

## 总览

| AC | 状态 | 一句话 |
| --- | --- | --- |
| AC-1 | PASS | 8 项判据全部通过 |
| AC-2 | UNKNOWN | 旧产物逐字节不变：仅有行为证据（旧 16 路径加载/STEER 通过），checklist 亦标『当前不可判定』 |
| AC-3 | FAIL | 106 词覆盖且每词 ≥5 篇：实际覆盖 12/106 词 |
| AC-4 | FAIL | 106/106 方向覆盖：实际仅 12/106 词已提取 |
| AC-5 | PASS | 5 项判据全部通过 |
| AC-6 | UNKNOWN | A10 通过：A10 未执行（文档明示『未跑 A10』），AC-6 完整判据未满足 |
| AC-7 | PASS | 1 项判据全部通过 |
| AC-8 | PASS | 1 项判据全部通过 |
| AC-9 | PASS | 2 项判据全部通过 |
| AC-10 | PASS | 2 项判据全部通过 |
| AC-11 | PASS | 8 项判据全部通过 |
| AC-12 | UNKNOWN | rubric 人工评分：待评分：脚本不代替人工按 1–5 打分（阈值 ≥4） |
| AC-13 | PASS | 2 项判据全部通过 |
| AC-14 | PASS | 1 项判据全部通过 |
| AC-15 | PASS | 4 项判据全部通过 |
| AC-16 | PASS | 1 项判据全部通过 |
| AC-17 | PASS | 2 项判据全部通过 |

## 逐项判据

### AC-1 方向目录完整性（106 项 / 14 类 / slot 唯一 / valence-arousal）（pass）

- 方法：读取 catalog + JSON Schema 校验 + sha256 复算
  - [pass] 产物可读：`data/generated/emotion171/catalog.json` / `.trae/specs/expand-emotion-directions-171/drafts/emotion_direction_catalog.schema.json`
  - [pass] schema 校验：`.trae/specs/expand-emotion-directions-171/drafts/emotion_direction_catalog.schema.json`（jsonschema draft-07）
  - [pass] 106 项：`data/generated/emotion171/catalog.json`.directions；实际 106 项
  - [pass] 14 个情绪类 + special：`data/generated/emotion171/catalog.json`.directions[].category；情绪类 14 个，含 special=True
  - [pass] slot 0–105 唯一连续：`data/generated/emotion171/catalog.json`.directions[].dir_slot；slot 集合与 range(106) 一致
  - [pass] valence/arousal 齐全：`data/generated/emotion171/catalog.json`.directions[].valence/arousal；106/106 有数值坐标
  - [pass] 奶茶 category=special：`data/generated/emotion171/catalog.json` dir_id=bubble_tea；dir_slot=105
  - [pass] dir_registry_sha256 可复算：`data/generated/emotion171/pairs.json` → `data/generated/emotion171/registration.json`；复算 c8ae63381f5190f9… vs 记录 c8ae63381f5190f9…

### AC-2 槽位 256 且旧兼容（unknown）

- 方法：读 ids.py / steer_protocol.h 常量 + 槽位测试 + 旧 16 / slot105 真机日志
  - [pass] cx_steer MAX_DIRS=256 / LEGACY=16：`cx_steer/ids.py`；常量符合
  - [pass] 引擎 kMaxDirs=256 / kSteerErrDirSlot：`vendor/strata/engine/src/steer/steer_protocol.h`；头文件常量符合
  - [pass] 槽位静态/编译期测试：`C:\Python314\python.exe -m pytest tests/test_steer_slots_256.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-S，24.39s）；12 passed / 3 skipped（24.39s）（引擎构建/真机用例按环境变量跳过）
  - [pass] 旧 16 兼容回归：`data/reports/motivation_v2/t1_slot256_e2e_legacy16.log`；4 passed
  - [pass] dir_slot=105 真机日志：`data/reports/motivation_v2/t1_slot256_e2e_105.log`；2 passed
  - [unknown] 旧产物逐字节不变：无旧产物 sha256 基线对拍产物；仅有行为证据（旧 16 路径加载/STEER 通过），checklist 亦标『当前不可判定』

### AC-3 故事生成与泄漏检查（fail）

- 方法：统计 stories/*.jsonl + 元数据抽查 + 泄漏报告
  - [unknown] 故事总数 ≥530（快照）：`build/motivation_v2/emotion171/stories/*.jsonl`；快照 552 篇（12 词）；生成任务进行中（t2b daemon 日志 10 分钟内更新），计数为动态快照
  - [fail] 106 词覆盖且每词 ≥5 篇：`build/motivation_v2/emotion171/stories/*.jsonl`；实际覆盖 12/106 词
  - [pass] 元数据字段齐全：`build/motivation_v2/emotion171/stories/*.jsonl` 首条；12 词抽查，字段 word,story_id,topic,model_revision,prompt_version,length,seed
  - [pass] 泄漏报告完整：`data/reports/motivation_v2/leak_check_480.json`；stories=480 leaks=2 rate=0.0042，逐篇 leak 标记=有
  - [unknown] 泄漏报告覆盖当前故事集：`data/reports/motivation_v2/leak_check_480.json` vs `build/motivation_v2/emotion171/stories`；报告 480 篇 / 快照 552 篇（存在未扫描的新增篇目）
  - [unknown] 同 seed 重跑可复现：无故事级重跑对比产物（t3_verify_repeat.log 只覆盖方向复算）；未做同 seed 故事集合对拍

### AC-4 残差提取正确（形状/单位化/复算）（fail）

- 方法：npz 形状范数 NaN + 复算 cosine 报告 + 覆盖度
  - [pass] npz 可读：`data/generated/emotion171/directions_12.npz`
  - [pass] [2048] float32：`data/generated/emotion171/directions_12.npz`:directions；shape=(12, 2048) dtype=float32
  - [pass] ‖v‖₂=1 且无 NaN/Inf：`data/generated/emotion171/directions_12.npz`:directions；norm∈[1.000000,1.000000]，finite=True
  - [pass] layer=20 / token_start=50：`data/generated/emotion171/directions_12.npz`:layer/token_start；layer=20 token_start=50
  - [fail] 106/106 方向覆盖：`data/generated/emotion171/directions_12.npz`；实际仅 12/106 词已提取
  - [pass] 重复提取 cosine ≥0.999：`data/generated/emotion171/directions_12_verify.json`；min_cosine=0.99946302 mean=0.99965601 n_words=12

### AC-5 12 选 1 与几何（t4 故事级 + t3b token 级 + PCA）（pass）

- 方法：读验证/PCA 报告并标注是否 ≥0.60
  - [pass] t4 报告完整（逐类/混淆/样本/基线）：`data/reports/motivation_v2/emotion171_validation_12.json`.rounds.centered_cos；accuracy=0.4583 n_test=120 baseline=0.0833
  - [pass] <0.60 如实报告：`data/reports/motivation_v2/emotion171_validation_12.json`.rounds；最佳 0.4583 < 0.60，各轮均带 meets_0_60 标记（未调参冒充）
  - [pass] t3b 嵌套留出报告：`data/reports/motivation_v2/t3b_token_level.json`.nested_selection；nested_accuracy=0.4313（≥0.60：否）
  - [pass] PCA 前两主成分 vs valence/arousal：`data/reports/motivation_v2/emotion171_pca_geometry.json`.pca.correlations；PC2×valence=-0.719 PC2×arousal=0.7301
  - [pass] 准确率是否 ≥0.60（信息项）：`data/reports/motivation_v2/emotion171_validation_12.json` / `data/reports/motivation_v2/t3b_token_level.json`；t4 最佳准确率 0.4583（<0.60）；t3b token 级嵌套 0.4313（<0.60）；AC-5 只要求如实报告，不以 0.60 作为本项通过门槛

### AC-6 106 方向注入可用（真机链路）（unknown）

- 方法：读 t7_injection_12.json 的 ack / units / 归零 + A10 证据
  - [pass] t7 报告可读：`data/reports/motivation_v2/t7_injection_12.json`
  - [pass] 至少 3 方向 units>0 且 STEER_OK：`data/reports/motivation_v2/t7_injection_12.json`.rounds；ack 数=10，注入方向=['calm', 'happy', 'sad']，units={'happy': 1, 'sad': 1, 'calm': 1}
  - [pass] 归零后不注入：`data/reports/motivation_v2/t7_injection_12.json`.rounds[zero_steer/after_zero_*]；zero units=0，随后 2 轮无 steer_ack/audit=True
  - [unknown] A10 通过：`data/reports/motivation_v2/t7_injection_12.md`；A10 未执行（文档明示『未跑 A10』），AC-6 完整判据未满足

### AC-7 动力学模型确定性（pass）

- 方法：subprocess 运行 CX-O tests/test_affect_dynamics.py
  - [pass] 动力学测试：`C:\Python314\python.exe -m pytest tests/test_affect_dynamics.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-O\CX-O-SERVER，1.81s）；63 passed / 0 skipped（1.81s）

### AC-8 动力学可自定义（热加载/版本/非法配置）（pass）

- 方法：subprocess 运行 CX-O tests/test_affect_config_loader.py
  - [pass] 配置加载测试：`C:\Python314\python.exe -m pytest tests/test_affect_config_loader.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-O\CX-O-SERVER，3.33s）；68 passed / 0 skipped（3.33s）

### AC-9 动机派生情绪（三组对照 + 说话者区分）（pass）

- 方法：subprocess 运行 CX-S tests/test_affect_decision.py
  - [pass] 情绪判定测试：`C:\Python314\python.exe -m pytest tests/test_affect_decision.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-S，1.44s）；18 passed / 0 skipped（1.44s）
  - [pass] 说话者区分用例存在：`tests/test_affect_decision.py`；存在 speaker/copied_user_emotion 断言

### AC-10 未标定方向不得注入（pass）

- 方法：subprocess 运行 CX-S tests/test_emotion171_registry.py
  - [pass] 注册/预检反向测试：`C:\Python314\python.exe -m pytest tests/test_emotion171_registry.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-S，1.96s）；12 passed / 0 skipped（1.96s）
  - [pass] 未标定拒绝用例存在：`tests/test_emotion171_registry.py`；test_uncalibrated_candidates_are_rejected 存在

### AC-11 Qwen4 协议文档完整（6 要点 + 标明不实现）（pass）

- 方法：文本检索协议文档
  - [pass] 文档存在：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`
  - [pass] 要点：挂点：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 要点：会话级向量：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 要点：cache_salt：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 要点：gate=0：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 要点：slot reset：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 要点：共用/不共用清单：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；已覆盖
  - [pass] 标明本轮不实现：`.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`；存在硬声明『本轮不实现』

### AC-12 证据真实性 rubric（人工 1–5 评分）（unknown）

- 方法：人工评分占位
  - [unknown] rubric 人工评分：`data/reports/motivation_v2/emotion171_validation_12.json` / `data/reports/motivation_v2/emotion171_pca_geometry.json` / `data/reports/motivation_v2/t3b_token_level.json`；待评分：脚本不代替人工按 1–5 打分（阈值 ≥4）

### AC-13 注入强度旋钮（五档/归零/shadow/限额）（pass）

- 方法：subprocess 运行 CX-S tests/test_affect_knob.py
  - [pass] 旋钮测试：`C:\Python314\python.exe -m pytest tests/test_affect_knob.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-S，2.19s）；23 passed / 0 skipped（2.19s）
  - [pass] 关键场景用例齐备：`tests/test_affect_knob.py`；命中 4/4：test_five_levels_follow_power_law, test_zeroed_forces_zero_immediately, test_shadow_keeps_c_but_never_injects, test_rate_limit_rejects_fast_rise

### AC-14 非线性与回退（pass）

- 方法：subprocess 运行 CX-O dynamics 非线性/预设用例
  - [pass] 非线性/回退用例：`C:\Python314\python.exe -m pytest tests/test_affect_dynamics.py -q --no-header -p no:cacheprovider -k preset or logistic or tanh or nonlinear or linear`（cwd=C:\CX-O\CX-O-SERVER，1.56s）；11 passed / 0 skipped（1.56s）

### AC-15 判定与推理归 CX-S（静态归属检查）（pass）

- 方法：CX-O 无判定模型 import + CX-S 路由存在 + 客户端指向
  - [pass] CX-O 不加载判定模型：`C:\CX-O\CX-O-SERVER\server\autonomy\core\affect`；未发现 torch/transformers/本地判定模块 import
  - [pass] CX-S 判定路由存在：`cx_serve/app.py`；POST /v1/affect/decision
  - [pass] CX-O 经端点调用判定：`C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\knob.py`；DECISION_ENDPOINT 指向 CX-S
  - [pass] trace_id/config_version 承载：`cx_serve/decision_runtime.py`；存在 trace_id/config_version 字段

### AC-16 Dream 章节拐点注入（pass）

- 方法：subprocess 运行 CX-O tests/test_affect_dream_chapters.py
  - [pass] Dream 章节测试：`C:\Python314\python.exe -m pytest tests/test_affect_dream_chapters.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-O\CX-O-SERVER，2.0s）；20 passed / 0 skipped（2.0s）

### AC-17 禁止注入清单（pass）

- 方法：subprocess 运行 CX-O tests/test_affect_exclusions.py + 静态清单核对
  - [pass] 零注入测试：`C:\Python314\python.exe -m pytest tests/test_affect_exclusions.py -q --no-header -p no:cacheprovider`（cwd=C:\CX-O\CX-O-SERVER，4.23s）；34 passed / 0 skipped（4.23s）
  - [pass] 清单覆盖 + injection_excluded 审计：`C:\CX-O\CX-O-SERVER\tests\test_affect_exclusions.py` / `C:\CX-O\CX-O-SERVER\server\core\llm\client.py`；清单 7 项，injection_excluded=有

## 未通过 / 当前不可判定清单

- **AC-2 unknown**：旧产物逐字节不变：仅有行为证据（旧 16 路径加载/STEER 通过），checklist 亦标『当前不可判定』
- **AC-3 fail**：106 词覆盖且每词 ≥5 篇：实际覆盖 12/106 词
- **AC-4 fail**：106/106 方向覆盖：实际仅 12/106 词已提取
- **AC-6 unknown**：A10 通过：A10 未执行（文档明示『未跑 A10』），AC-6 完整判据未满足
- **AC-12 unknown**：rubric 人工评分：待评分：脚本不代替人工按 1–5 打分（阈值 ≥4）

## 三段交接

### 工程过程

按 AC-1→AC-17 顺序逐条执行：目录/schema/sha（AC-1）→ 槽位常量与日志（AC-2）→ 故事与泄漏（AC-3）→ npz 形状/范数/复算（AC-4）→ t4/t3b/PCA（AC-5）→ t7 注入回执（AC-6）→ CX-O 动力学/配置（AC-7/AC-8）→ CX-S 判定（AC-9）→ 注册反向测试（AC-10）→ Qwen4 文档（AC-11）→ rubric 占位（AC-12）→ 旋钮（AC-13）→ 非线性（AC-14）→ CX-O/CX-S 归属静态检查（AC-15）→ Dream 章节（AC-16）→ 禁止注入（AC-17）。

### 交接状态

- 状态：已闭合 12 项 / 未闭合（fail）2 项 / 当前不可判定 3 项。
- 汇总结论：`fail`。

### 最终结果

- 产出物：本报告 `data/reports/motivation_v2/emotion171_acceptance.md` 与同名 `.json`；脚本 `build/motivation_v2/emotion171/verify_emotion171.py`。
- 未改动源码 / `public/` / contracts；全部测试为 subprocess 调用既有套件。
- 本脚本由 subagent（T9 验收分支）产出，GN-004 独立审查需由主线程拉起。
