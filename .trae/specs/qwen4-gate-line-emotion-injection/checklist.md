# Checklist：qwen4-gate-line-emotion-injection

> 状态：全部 **未勾选**（S0–S2 三件套已过 GN-004 `b4bf2495-f755-40bd-a200-d4ae5b9d7dff` 警示放行；T0 未启动）。

## A. 边界与不可变项

- [ ] 未 promote、未扩 106（`registration.json` 仍 `draft` / `injectable_directions=0`）
- [ ] 未改 `public/`、`.trae/rules/`、`AGENTS.md`、旧预注册 v1–v4、旧 106 表/calib/`behavior_prompts_v3*.json`
- [ ] 未改 Q2-A 阈值 / rubric `ba-3axis-v1` / `behavior_prompts_v3.json`
- [ ] vendor 改动均有备份 + patch 文件 + 重建日志（先过 spec/GN-004）；`include/cx_steer/steer_types.hpp` 与 `cx_steer/` 协议侧同样；触及 `public/` 契约走 s0601 + 人类授权
- [ ] 旧 106 阴性结论未翻案；门控线结论单列

## B. 引擎与协议（T1–T2）

- [ ] T0 架构核对报告落盘（q4lite 落点、Qwen3.5/Qwen3.6 门控点证据或「当前不可判定」、D1）
- [ ] 协议扩展（`GATE` 或 STEER 可选字段）草案冻结；旧 STEER v1/GBIND 回归全过
- [ ] 新协议单测（解析/回执/错误码/非法输入拒绝）PASS；q36/非 q4lite 收到 `GATE` 回 `GATE_ERR` 或明确拒绝单测 PASS
- [ ] q4lite 门控 δ 注入补丁落地（`f_hc_read`→`f_inject` 之间加 δ，decode-only，gate=0 不发 kernel）
- [ ] 备份 + patch + 重建日志齐
- [ ] `gate=0` bit-exact 回归 PASS（同 prompt 逐 token 相等）
- [ ] decode-only 验证（prefill 不注入；仅 generation 相位生效）；CUDA graph 快路径处理（gate 激活强制 eager 或入图）并与 eager 对照一致
- [ ] 确认 Qwen4 目标 HC 模块 `hw.inject.p` 非空 / `I.raw` 校验后再加 δ
- [ ] MTP 关闭 / 单卡 prefix reuse 等效处理（禁用/重置 resident prefix reuse 或注入指纹隔离）
- [ ] 审计：逐 token δ_s、`w_s` pre/post、越界计数、`identity_ok` 落盘

## C. 标定与方向资产（T3–T4）

- [ ] `c→δ` 响应曲线与饱和段实测
- [ ] `w_s∈[0.2,1.8]` 边界与越界停损实测
- [ ] 层/模块范围冻结（D4）
- [ ] 映射口径（候选 A/B）实测后冻结并写入预注册（D3）
- [ ] Qwen4 同精度方向提取/校准（不复用 q36 106 表）
- [ ] `leak_scan` 0 hit；随机 ≥3 种子 + 反向条件已预先写定；calib/table sha 落盘

## D. 预注册纪律（T5）

- [ ] 预注册先于正式采集（mtime/ctime 可证）
- [ ] 判据/阈值/停损/规模/随机/反向/前后处理全部写入预注册
- [ ] 预注册过 GN-004（阻断→修→复审闭环）

## E. 硬约束与停损（T6–T7）

- [ ] smoke 不入结论、参数附记写入预注册（早于正式启动）
- [ ] 正式批：baseline（gate=0）+ 候选 δ + 反向 −δ + 随机 ≥3 同批
- [ ] `w_s` 越界（<0.2 或 >1.8）>0 → 停批不判分（或 0 越界并记录）
- [ ] 审计缺失 >0 / 解析失败率 ≥5% / gate=0 非恒等 → 停批；崩坏率按预注册数值（沿用旧 v4：baseline >5% 即停、累计注入 >5% 且 ≥120 行才停、单条件停损关闭）启用且未触发/已按规则停批
- [ ] 硬约束逐项 raw 落盘

## F. 分析与交付（T8–T9）

- [ ] 分析（`analyze_measure_v2.py` 或等价）产出 pass/accepted、逐候选表、随机/反向对照
- [ ] 分级按预注册冻结口径；不 promote；结论如实（阴性也如实）
- [ ] 报告落盘（含限制披露：Qwen4 口径、δ 映射、停止条件）
- [ ] 锚点同步（spec/tasks/checklist/变更文档/current-note/acceptance/manifest）
- [ ] `tools/check_public_contracts.py` PASS
- [ ] GN-004 交付前终审（警示放行且 W 已处置，或通过）；台账回填真实 agent id

## K. GN-004 审查记录

- [x] **S0–S2 三件套审查（2026-12-27 22:07；agent `b4bf2495-f755-40bd-a200-d4ae5b9d7dff`）：警示放行（CAUTION-PASS）**，无阻断（B 项 0）、无 SOFT_BLOCK；W-1..W-13 已处置：W-1 旧 106 方向扩展体精度口径改写（Qwen3.6 提取依赖 BF16；行为批 W4A16 vLLM）/W-2 `InjectUnitPOD` 改为「dir_slot 索引 + α/g + write_weight + clamp/role，64B，无 δ」/W-3 机理推断标注未实测/W-4 台账补全 T0–T9 行 + T4 `[P]` 组 `parallel-sub-agent`/W-5 边界补 `include/cx_steer/steer_types.hpp` 与 `cx_steer/` + public s0601/W-6 AC2 与 T2 增 CUDA graph 快路径对照/W-7 `cache_salt` 改为设计稿服务器线术语、单卡 prefix reuse 等效处理/W-8 停损数值化写入 D5 与 checklist E/W-9 准备稿补 frontmatter/W-10 三值口径与时间戳 22:00–22:10/W-11 本机无 Qwen3.5 档案口径写明/W-12 q36 对 GATE 拒绝单测/W-13 `hw.inject.p` 非空与 `I.raw` 校验。
- [ ] 预注册审查：待启动
- [ ] 交付前终审：待启动
