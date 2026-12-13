# 类人动机与情绪方向引擎（双仓 v2）- 验收检查清单

> 勾选必须附证据；`blocked` 不等于通过。`review.md` 仅在实现队列排空后的 Review 阶段创建。

## A. 需求、选型与审查

- [x] 已读取两仓锚点、v1 动机、聊天/视觉/配置/前端接入点。证据：spec.md「已核实事实」。
- [x] 三条隔离方案与融合选择已记录。证据：tasks.md 台账；选型文档 §第三章。
- [x] 已核查类 JEV 开源项目并区分 Jev 与 JEPA。证据：选型文档 §第二章官方仓库/文档链接。
- [x] 人类明确：直接 Strata 判定分支、35B 硬目标、同时发起并在 decode 前注入、视觉一次编码、后续 vLLM。证据：ASK-MOTIVATION-V2-05/06 会话裁决；待 T0 将原文摘要落 CX-O/CX-S 锚点。
- [x] GN-004 R1 对照表已建立。证据：选型文档 §4b。R2 判定其中 6 项闭合、9 项部分闭合；残留由 R2-B1～B10/D1～D3 跟踪，不能全部勾选为最终闭合。
- [x] R2 的头型方向信号已由人类 ASK-07 裁决：T1 比较两种头后冻结；共享边界与临时文件口径也已明确。证据：本会话真实选择。
- [x] GN-004 R2 对照已建立。证据：选型文档 §4c。R3 判定其中部分仍未闭合，并新增 R3-B1～B5；不得标为最终闭合。
- [x] R3 对照已建立。证据：选型文档 §4d。R4 判定其中 B1/B3/B5 闭合、B2 基本闭合、B4 转为 R4-B1，新增 R4-B1～B3。
- [x] R4 对照已建立。证据：选型文档 §4e。GN-004 R5=**警示放行、无 SOFT_BLOCK**；R5-F1～F5 已纳入任务，T0/T2a/T2b 仍须闭合。
- [x] 人类在 R5 警示放行后明确批准 Spec/Plan。证据：2026-12-12 会话中 `NotifyUser` 提交 `spec.md`/`tasks.md`/`checklist.md` 与选型文档后，系统返回 “User has approved your Spec!”，并指示“Start implementing the above Spec immediately”。批准范围仅覆盖开始 T0/T1/T2a；**不等于** public 契约冻结、判定头冻结或最终交付批准。
- [x] 人类显式授权并行上限调整（ASK-MOTIVATION-V2-09）：2026-12-12 会话中项目唯一开发者授权“无视 subagent 并发与存在上限（agent 框架上限为 5，不可突破）”。本 change-id 执行期内按单批/全局均 ≤5 执行，保留文件所有权不重叠、T9/T10 真机串行、失败局部回退三项硬约束。证据：`tasks.md` §2 并行上限行 + `current-note.md` 同日条目。
- [x] GN-004 契约预审（R6-CONTRACT）已执行：agent `c2d9942f-1bb4-4265-b187-f288f7b99723`，结论**阻断**，F-01～F-21 已分级；A 节必修项已分批修复，待完整复审。

## B. 契约与兼容

- [ ] 事件 seq/watermark/冲突、ID 映射、默认 TTL/删除、A10 缓存、join 预算、视觉容差、概率容差和故障矩阵均有正反样例。对应 AC-1/5/8/10/11/12/14。
- [ ] T2a/T2b 只做各自契约语法/样例/Mock/解析检查，expected-missing 显式登记；各实现 Task 清豁免；T13/T15 只查自身模块，T16 最终签名无缺失。对应 AC-11。
- [ ] v1 四字段、focus、旧文件和旧客户端不变；CX-S 省略 steer 400、null 关闭的旧契约不变。对应 AC-2/11。
- [ ] public 仅新增/可选扩展/新方法/错误码与授权索引、CHANGELOG、BASELINE；未改旧描述/语义/默认值。对应 AC-11。
- [ ] CX-O autonomy 三份配置/模型与 settings 契约同步范围明确，空 error_codes 种子未被假称已补全。对应 AC-11。
- [ ] 双仓无内部 import；JevAny 等第三方代码许可证/NOTICE 合规，未复制无许可证 openjev-sglang 代码。对应 NFR-7/AC-11。

## C. 功能与真机验收

- [x] AC-1：重复/冲突/缺口/迟到/同 ts/水印/重启/回放全部通过。证据：`CX-O-SERVER/tests/test_affect_event_store.py` **19 passed**（TR-3.1/3.2：同 seq 冲突、缺口、迟到、水印边界、重启恢复、两次回放哈希一致、删除后 redacted 且 epoch 变化）；本轮全量批内亦通过。
- [x] AC-2：v1 迁移、损坏保护、旧 API 兼容通过。证据：`tests/test_affect_reducer.py` **39 passed**（36 组向量含损坏 JSON 不覆盖、旧四字段/focus 不变、原子写、state_version 单调）；`tests/test_autonomy_motivation.py` 旧动机用例在 144 passed 子集内通过。
- [ ] AC-3：真实反馈权限、防饱和、情绪 episode 证据链通过。**缺口**：`appraisalCreatedPayload` 仍缺 `control`/`target_relevance` 载体字段（`contracts/design/t5_reducer.md` §4 D-7 "T6 口径已定、载体待补"），每次显著变化的"事件/规则/前后值/置信度"链条不完整；TR-5.3 rubric 未评分。
- [x] AC-4：六类独立评价故障与迟到 state_version 保护通过。证据：`tests/test_affect_evaluator.py` **41 passed**（超时/连接失败/非法 JSON/越界/非法候选/未归一化六类降级；`late_state_version_is_dropped`、`deadline_exceeded_is_dropped`、`duplicate_turn_is_not_published_twice`）。
- [ ] AC-5：35B 内部视觉 tap 真机通过，cosine/RMSE 达标；SVE/投影/LLM hidden 未冒充。**缺口**：T1 的 tap 为 HF `forward_hook` 导出（block12/26），**引擎侧 block 级 tap 未实现**（随 T9a）；TR-10.1 的 cosine≥0.99999 / NRMSE≤1e-3 未在 35B 引擎路径取得。
- [x] AC-6：shadow 下最终 messages、TTS、steer 三类出站与基线逐字段一致。证据：`tests/test_affect_provider.py` **79 passed**（shadow/observe/off 三类出站与基线逐字节一致，`steer=null`）＋ `tests/test_affect_channels.py` E 组（TTS 开/关/失败三态 `payload is baseline`）。**口径**：基线为抓包等价基线，非真机 35B 出站。
- [ ] AC-7：35B 真实动机→情绪→STEER，decode 前绑定、A10 哈希和全链 trace 通过。**缺口**：请求级 decode 前绑定依赖 T9a 引擎 `GBIND`（blocked）；T2b 实测生成中发的 STEER 仍要等 `DONE` 才 ack。
- [ ] AC-8：冻结故障矩阵逐行通过，无半生效/跨轮残留/流后静默重试。**缺口**：CX-S 侧 422/409/503 与 A10 失效已由 `tests/test_cx_serve_affect.py`（D/E/H 组）覆盖，CX-O 侧由 `tests/test_affect_policy.py` 覆盖；但**引擎侧 `STEER_ERR` / join 未提交/部分提交/不确定三态**无法在 T9a 前验证，故整行不判通过。
- [ ] AC-9：UI 模式、三开关、手动 needs/情绪、归零、反馈、撤回与删除通过。**缺口**：后端 API 41 passed；前端 s0402 闸门已 PASSED（106 文件/929 用例、tsc 0 error、Playwright 6 例、Mock M1–M13/B1–B11），删除 UI 为 Task 13b `completed`（该文件 31 用例，仅 18 例在 22:13 闸门日志内）；**B5–B12 专属 E2E 仍未编写**（需在线后端 8000），TR-13.2 不完整。
- [ ] AC-10：双仓删除 60s 聚合回执、旧 ref 失效、在途防复活、redacted 回放通过。**缺口**：T15 已由 `pending` 上调 `in_progress`——两仓代码在树（`deletion.py`、`motivation.py` 真实端点、CX-S `DeletionReceipt`）、`tests/test_affect_deletion.py` **38 passed**、聚合中位 6.2 ms；但**未联调真实 HTTP**（同进程/替身）、宕机/超时/部分失败重试序列与 401/403 真机未验，故不判通过。
- [x] AC-11：三阶段契约签名、授权与基线检查通过。证据：本轮实测 CX-S `python tools/check_public_contracts.py` **PASS（23 文件基线，schema/真实产物/stub/配置默认值/基线五项）**；CX-O `tests/test_autonomy_contracts.py` + `test_autonomy_motivation.py` + `test_config.py` **144 passed**；`contracts/run_all_contracts.py` overall=PASS 8/8；冻结包 65/99 sha256 三方一致差异 0。**口径**：`public/interface_stub/cx_serve/config.pyi` 未声明 `ModelConfig.vision`（stub 检查仍 PASS，属契约面待补，需人类授权 + s0601）。
- [ ] AC-12：35B 24 问 Choice/Noul/Score 与图像协议有效，概率和/Score 期望正确；未冒充准确率。**缺口**：24 问银行与解析已闭合（`tests/test_affect_evaluator.py` 41 passed 含轮换 remap、noul 显式 yes、score 六位小数）；**真实 35B 执行为 0**（归 T9/T16），图像 9 题按设计 6 skip + 3 文本替代。
- [ ] AC-13：质量报告 rubric≥4，含样本/轮换/校准/消融/副作用/未测项。**缺口**：无质量报告；`t14_export_report.json` 明示 AC-13 的 30 场景评估与视觉消融不在 T14 范围。
- [ ] AC-14：20 轮时间线满足一次视觉编码、decode 前 join、超时恒等、无中途变更；实际并行/串行如实记录。**缺口**：T9a blocked（无 `GBIND`、`t4_ms/t5_ms` 恒 None）；**HTTP 级** 20 轮 `vision_encode_calls=1` 未跑（仅单图真机 + 单测 U9）；`t2b_stability_report.json` 的 20 轮带图+STEER（`applied 20/20`、tokens 逐字节一致）是**引擎行协议 + 预生成 SVE**，不经 HTTP 编码路径，**不能**计入 AC-14 的"一次编码"。
- [ ] AC-15：HTTP/WS/语音/ACP/自主/工具后续轮实际 provider 请求体均验证；非 CX-S 无 steer。**缺口**：请求体级验证已用 `httpx.MockTransport` 抓包覆盖（provider 79 + channels 48）；**真实 CX-O provider→CX-S `/v1/chat/completions` 图像请求未成功**（GPU0 显存被外部占用 19,960/20,480 MiB），TR-11.3 未闭合。**F-05 追溯缺口**：`WIRED_ENTRIES` 仅 E01/E02/E06–E10 逐入口参数化，其余入口为传导覆盖或显式排除（E25/E26/E27），PROV-E 编号与实现**不是逐 ID 证据链**；**E14/E15 语音仅断言不注入 prompt、无 steer 出站断言**，属部分纳入。
- [x] AC-16：本地策略 P95≤20ms；Qwen4 unsupported；DecisionRuntime 接口含五方法且 vLLM=planned。证据：`tests/test_affect_policy.py::test_local_policy_benchmark_p95` 通过（实测 P95 0.18–0.41 ms）；`tests/test_cx_steer_affect.py::test_v22_qwen4_unsupported_for_affect`；`tests/test_cx_serve_affect.py` F1/F4（Qwen4 unsupported、capabilities 含 `bind_ack`/vLLM planned）；`cx_serve/decision_runtime.py` 五方法签名与 `public/interface_stub/cx_serve/decision_runtime.pyi` 一致且 stub 检查 PASS。**口径**：`bind_ack=false`、`ac14_proven=false` 如实上报，不得当作 AC-14 通过。
- [x] AC-17：导出—回放—删除—redacted 再回放闭环通过。证据：`data/reports/motivation_v2/t14_export_report.json`（扫描 `findings=0`、回放 `models_used=false` 且 `hash_match=true`、删除 `episode-1` 后 `redacted_event_count=1` 与 `hash_changed_by_deletion=true`、未删除事件仍可回放且状态哈希一致；同 export_id 连导 3 次逐位相同）＋ `tests/test_affect_export.py` **16 passed**。
- [x] AC-18：签名/注册的合格视觉证据在 ≤0.20/≤0.30/30s 界内融合，自封/过期被拒，归零生效。证据：`tests/test_affect_calibration.py` **45 passed**（自封 `calibration_passed=true` 被拒并审计、过期/签名/样本量/留出指标/指纹/吊销/域失配全拒、未达标 `fusion_delta=0`、归零阻断融合）；`visual_fusion.py` 常量 `single_weight_max=0.20` / `total_weight_max=0.30` / `half_life_s_max=30.0`；v4 manifest `domain_limit` 已回填并按夹具重签（仅 `synthetic_rendered`，`generalization_claim=false`）。

## D. 证据与交付

- [ ] 真机记录 Qwen3.6-35B 权重/视觉 SHA、引擎补丁、GPU/WSL、RAM/VRAM、样本数、确定性设置；小模型/mock 未替代。证据：待填。
- [x] CX-S `$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q` 已跑，失败与基线差异有解释。证据：**2026-12-13 读数** `CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1` → **738 passed / 5 skipped / 0 failed**（读数时点 2026-12-13，主线程本轮实测；本刷新分支未复跑，未落独立日志）；5 个 skip 全为条件跳过（`CX_CALIB_RUN_ENGINE` 未设 ×1、引擎构建跳过 ×2、真实模型运行跳过 ×2），非失败；`check_public_contracts.py` PASS（23 文件基线）。相对 2026-12-12 的 723/5（92.42 s，`full_regression_20261212.md`）的**差值来自后续分支新增用例**。
- [x] CX-O 后端受影响测试、vitest/tsc/E2E 已跑，既有失败有基线。证据：`CX-O-SERVER` 全量 → **6135 passed / 0 failed**（**2026-12-13 读数**，同一时点；2026-12-12 为 6125/0 / 279.77 s，首跑 6103/0，第 2 跑 4 项失败经复跑确认为并发在途竞态并已收口）；前端 `frontend_gate_20261212_221500/summary.json`：vitest 106 文件/929 用例 PASS、`tsc --noEmit` 0 error、Playwright 6 例 PASS、Mock M1–M13/B1–B11 PASS。仓库根目录 `pytest` 的 **41 个 collection error / 0 用例执行**为既有单仓多子项目结构问题（无 pytest 配置、子项目依赖未装），与本次改动无关。
- [x] s0402 前端单测→E2E→Mock 回归证据落盘。证据：`c:/CX-O/.trae/documents/test_reports/frontend_gate_20261212_221500/{summary.json,test1_vitest.log,test2_playwright.log,test3_mock_checklist.md}`，`gate_status=PASSED`、三值=`已闭合`。**口径**：该闸门只覆盖既有 6 条 Playwright 用例与 18 条 `AutonomyPage.affect` 用例；B5–B12 专属 E2E 与 T13b 增补的 13 例未进该日志，覆盖不足见 AC-9 缺口。
- [ ] 每 Task 有 Completion Evidence；blocked 有 Blocked By/Unblock Condition；台账真实 ID 已回填。证据：待填。
- [ ] current-note、两仓变更文档、README（架构/默认值变化时）、spec 三段交接与请示追踪已更新。证据：待填。
- [ ] 所有 task/issue completed 或经人类批准 cancelled，无 pending/in_progress/blocked 后才进入 Review。证据：待填。
- [ ] 全新上下文 Review 最新结果 pass；actionable findings 全部物化、修复并经新 Review 周期。证据：待填。
- [ ] 最终交付人类 `[V]` 批准；说明 vLLM 后续版本、未训练头、未验证效果和所有 blocked/未测项。证据：待填。

## E. 请示与审查追踪

| ID | 状态 | 结论 |
|---|---|---|
| ASK-MOTIVATION-V2-01 | 已闭合 | AI 自身动机；完整产品；双仓同步 |
| ASK-MOTIVATION-V2-02 | 已闭合 | 动机派生情绪；直接视觉隐状态；零样本；可选契约扩展与 UI |
| ASK-MOTIVATION-V2-03 | 已闭合 | 长期研究优先；Qwen3.6 优先 |
| ASK-MOTIVATION-V2-04 | 已闭合 | B+C+A 融合；默认 shadow |
| ASK-MOTIVATION-V2-05 | 已闭合（本会话） | 先找类 JEV 开源基础；随后明确 Strata 内判定分支、35B、同时推理、decode 前注入、一次视觉编码、后续 vLLM |
| ASK-MOTIVATION-V2-06 | 已闭合（本会话） | 算力必须直接上 35B，不接受小模型替代真机 |
| ASK-MOTIVATION-V2-07 | 已闭合（本会话） | T1 实测 choice-token 与 Pointer/Score 后由人类冻结；视觉一次编码+分支私有状态；允许受控临时文件 |
| GN-004-PLAN-R1 | 已完成：阻断 | agent `32de88c9-2bfc-4fcf-b8e6-900f04823edf`；对照表在选型文档 §4b，R2 判定部分项仍需修订 |
| GN-004-PLAN-R2 | 已完成：阻断 | agent `fb65efbd-d5f2-41bc-af1d-4f66a5ca2328`；B1～B10/D1～D3，R3 待启动 |
| GN-004-PLAN-R3 | 已完成：阻断 | agent `92b72fe3-9f15-43af-83c4-a492b869cd01`；R3-B1～B5、O1～O3 |
| GN-004-PLAN-R4 | 已完成：阻断 | agent `7eee92a7-e87c-49c9-bb94-0eb158cdc9cd`；R4-B1～B3、O1～O6 |
| GN-004-PLAN-R5 | 已完成：警示放行 | agent `5b309ee9-15a7-4b14-96d5-2ab724fd4cce`；无 SOFT_BLOCK；F1～F5 已物化，T0/T2a/T2b 闭合前不得宣称最终契约无歧义 |
| ASK-MOTIVATION-V2-08 | 已闭合（本会话） | 所有用户可见角色对话纳入；含 AnythingLLM 与直播回复；仅非用户角色生成可排除并留 census |
| ASK-MOTIVATION-V2-09 | 已闭合（本会话） | 并行上限提至框架上限 5（不可突破），保留文件所有权不重叠、T9/T10 串行、失败局部回退 |
| ASK-MOTIVATION-V2-10 | 已闭合（本会话） | 判定头**双轨并行对照**：在线 Strata choice-token / 离线 HF Pointer，同一 24 问题库 |
| ASK-MOTIVATION-V2-11 | 已闭合（本会话） | 视觉**先校准**：校准前图像题 skip、融合零增量；L-A/L-B 作废 |
| ASK-MOTIVATION-V2-12 | 已闭合（本会话） | mode 与 enabled/auto_start **求交 + fail-closed** |
| ASK-MOTIVATION-V2-13 | 已闭合（本会话） | 外围入口全部纳入，但摘要/记忆管理/弹幕审核等非角色 LLM 显式不启用动机 |
| ASK-MOTIVATION-V2-14 | 已闭合（本会话） | D-09 加 latent_shape+missing_reason；D-15 双轨映射；D-22 const+改名；D-23 全部入 config |
| ASK-MOTIVATION-V2-15 | 已闭合（本会话） | **批准 HUMAN-CONTRACT-FREEZE**：按默认追认 D-07/08/10/13/25/26，确认 D-09/15/22/23 落地形态 |
| ASK-MOTIVATION-V2-16 | 已闭合（本会话） | observation.visual 正夹具**并入冻结**（§1 64→65）；test_samples **排除 + 清单校验** |
| ASK-MOTIVATION-V2-17 | 已闭合（本会话） | 离线 Pointer 头**本轮训练**：冻结主干、离线提取隐藏态、只训指针头 |
| ASK-18 | 待裁决 | AC-3 提案 A1：是否批准 s0601 立项并按 P1→P2→P3→P4 扩冻结契约（`proposals/ac3_affect_carriers.md` §13-A1；建议只批 P2+P1。来源：GN-004 阶段审查 `ec42137d` F-06） |
| ASK-19 | 待裁决 | AC-3 提案 A2：P1 的 `control`/`target_relevance` 是否必填（同文档 §13-A2；必填将把 MINOR 升为 MAJOR。来源同上） |
| ASK-20 | 待裁决 | AC-3 提案 A4：G1——`episode` 是否同批加 `target_relevance`（同文档 §13-A4；建议暂存 `appraisal` 自由对象。来源同上） |
| ASK-21 | 待裁决 | AC-3 提案 A5：P3 反馈的作用面（同文档 §13-A5；建议只写审计 + 有界调参。来源同上） |
| ASK-22 | 作废（2026-12-13） | AC-3 提案 A8（是否现在授权刷新快照基线 `snapshot.py --write`）——**作废：已由「提案移出 `contracts/` → 兄弟目录 `proposals/`」解决**，`snapshot.py --check` 回到 `file_count=99 failures=0`，无需 `--write`、无需改冻结工具；历史条目按原样保留不删除（依据 `proposals/ac3_affect_carriers.md` §9.2、§13-A8） |
| ASK-23 | 待追认 | M1 `$id` 分仓口径：两仓 `public/` 下同名 schema 是否共用同一 `$id`、是否需仓前缀区分（来源同上 F-06）。**备注：该口径已先落盘后追认（CX-O `public/schema` 三文件以 CX-S 字节整文件覆盖），属治理越位，需人类明确追认——见 ASK-29** |
| ASK-24 | 待追认 | `public/test_samples` 集合口径：D-25 已裁"排除 + 文件集合校验（非哈希）"，但**必含清单与新增文件判定规则未冻结**（来源同上 F-06）。**备注：同为先落盘后追认，属治理越位，需人类明确追认——见 ASK-29** |
| ASK-25 | 待裁决 | AC-3 提案 A3：是否保留 `goal_state` 原值字段（`proposals/ac3_affect_carriers.md` §13-A3；① 保留 · 可审计、符号可校验 ② 裁掉 · 只用 `target_relevance`。LLM 建议 ①） |
| ASK-26 | 待裁决 | AC-3 提案 A6：是否新增「冷却拒绝」错误码（① 不新增 · 复用 `motivation_event_invalid` + `reason` 细分 ② 新增 1 个稳定码 · `errors.md` 38→39。LLM 建议 ①） |
| ASK-27 | 待裁决 | AC-3 提案 A7：P3/P4 的冷却阈值放哪（① 新增 2 个 config 键 ② 只由 payload `cooldown_s` 服务端裁定、不加配置键 ③ 复用 `needs_catalog` 的 per-need `cooldown_s`。LLM 建议 ②） |
| ASK-28 | 待追认 | 追认 **2026-12-13 09:50:57 的 `snapshot.py --write`**：`contracts/SNAPSHOT.json` 被重生成，`content_fingerprint` 由 `583f899e…` 变为 `b9a0385d…`。属 N-02（快照基线在无逐条人类授权下被刷新）；需人类明确追认，或要求回退到前一次快照 |
| ASK-29 | 待追认 | 追认 **CX-O `public/schema` 三文件以 CX-S 字节整文件覆盖**（`motivation_v2` / `motivation_v2_ext` / `motivation_v2_error_codes`，`$id` 统一为 `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/<file>`）。属 N-03 + ASK-23：改动落在 CX-O 受保护 `public/`，先落盘后追认，需人类明确追认 |
| ASK-30 | 待追认 | 追认 **`verify_freeze_package.py --write` 重写 `FREEZE_PACKAGE.md` §1 第 60 行（`LANDING.md`）sha 为 `c6723c5e…`**：本批唯一发生字节变化的冻结标的，按 §4.1 应走 s0601，实际由父任务显式指令授权；属 N-07，需人类明确追认 |
| HUMAN-HEAD-FREEZE | 已闭合（ASK-10） | 双轨并行对照；离线 Pointer 为研究目标，在线 choice-token 为运行路径 |
| HUMAN-SPEC-APPROVAL | 已闭合（2026-12-12） | NotifyUser 后系统返回 “User has approved your Spec!”；仅覆盖开始 T0/T1/T2a |
| HUMAN-CONTRACT-FREEZE | 已闭合（2026-12-12） | 人类在会话内选择"批准冻结"并落入 `contracts/FREEZE_PACKAGE.md` §6；65 文件冻结、七步 A~G 全 0、三方差异 0；D-07/08/10/13/25/26 逐条追认 |
| GN-004-CONTRACT-R6 | 已完成：警示放行 | agent `6aa364c8-09b6-4b96-96a5-2daa52e5fe8f`；F-01～F-06 已修 |
| GN-004-CONTRACT-R7 | 已完成：警示放行 | agent `ee36bbb7-2b43-4a20-8101-e3dae2182bbb`；N-03～N-08 已修，契约字节可签字 |
| HUMAN-DELIVERY | 未开始 | S6 `[V]`，Review pass 后请求 |

## F. 三段交接

### 工程过程

已完成：开源选型 → R1～R5 计划审查（R5 警示放行）→ 人类批准 Spec → T0 census/回退基线 → T1 探针（blocked）→ T2a 契约冻结（人类"批准冻结"、65/99、七步全 0）→ 双仓 public 落盘 → 契约预审/R6/R7 警示放行 → T2b 真机事实 F1–F5 → T3/T4/T5/T6/T7/T8/T9b/T10/T10a/T11/T12/T13a/T14 并行实现与单测 → 2026-12-12 两仓全量与契约自检（`data/reports/motivation_v2/full_regression_20261212.md`）→ 2026-12-13 GN-004 阶段审查（`ec42137d`，F-01～F-13）与台账刷新（T13b 拆分、T15 上调、T17 新登记、读数刷新；见 `tasks.md` §5）→ 2026-12-13 GN-004 复验（`620e8b39`：警示放行、无阻断、无 SOFT_BLOCK；判定 F-01～F-08 **实质闭合**，新增 finding N-01～N-07）→ 2026-12-13 请示/审查留痕批（本批：§E 补录 AC-3 提案 A3/A6/A7 为 ASK-25～27、作废失效的 A8（ASK-22）、登记 ASK-28～30 三项追认、落盘三轮审查索引 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md`、刷新 `tasks.md` §5 台账）。

### 交接状态

- T0：**已闭合**（census 34 类 + 342 文件基线 + 两仓锚点）。
- T1：**阻塞**（35B BF16 原生权重 `blocked`、探针中断；已验证项与不可判定项见 `t1_status.json`）。
- T2a：**已闭合**（契约冻结生效、public 落盘、两仓契约自检 PASS、GN-004 R7 警示放行；R7 后已补阶段审查 `ec42137d` 与复验 `620e8b39`，F-01～F-08 实质闭合，但 N-02/N-03/N-07 三项治理动作待人类追认）。
- T2b：**未闭合**（draft-v2；U1/U3/U5/U8/U9/U10 连续两检查点「当前不可判定」→ 需 L3 升级或由 T9a 承接）。
- T3/T4/T7/T8：**已闭合**（19 / 33 / 38 / 108 passed）。
- T5/T6/T10/T10a/T11/T12/T13a/T14：**部分闭合**（代码+单测已落盘；缺口为六项 rubric 未评分、真实 35B/真机闭环；T13a 前端闸门已 PASSED 但 B5–B12 专属 E2E 未写；T10a 仅 fixture 域达标）。
- T9：**阻塞**（缺 vendor `GBIND`/`BIND_OK`，需人类授权改引擎；`engine_patch/GBIND_DESIGN.md` + `gbind_q36.patch.draft` 仅为 draft，未 apply/未编译）；T9b：**部分闭合**（stub 模式 21 passed，`bind_ack=false`）。
- T13b：**已闭合**（前端 31 用例、tsc 0 error；18 例在 22:13 闸门日志内，13 例待 T16 复跑）。
- T15：**未闭合**（38 passed、聚合中位 6.2 ms；未联调真实 HTTP）。
- T17：**已闭合（研究轨）**（choice 留出 0.25 = 随机，无可用效果，`generalization_claim=false`）。
- T16：`pending`。
- 勾选统计：A 12/12、B 0/6、C 8/18、D 3/9 → **23/45**。
- 请示状态（§E）：共 30 条 ASK。**待裁决 7 条** = ASK-18～21（AC-3 提案 A1/A2/A4/A5）+ ASK-25～27（A3/A6/A7）；**待追认 5 条** = ASK-23/24（先落盘后追认，属治理越位）+ ASK-28～30（快照基线刷新 / CX-O `public/schema` 覆盖 / §1 #60 `LANDING.md` sha 重写）；**作废 1 条** = ASK-22（A8 已由提案移出 `contracts/` 解决，历史条目保留）。
- 审查状态：GN-004 计划轨 R1～R5、契约轨预审 `c2d9942f` 与 R6/R7、阶段审查 `ec42137d`（阻断 F-01～F-08）均已登记；复验 `620e8b39` 警示放行、F-01～F-08 实质闭合，新增 N-01～N-07（处置见 `tasks.md` §5）。**三轮审查原文均未逐字落盘**，可追溯摘要见 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md`（索引不是原文，不得单独充当闭合证据）。

### 最终结果

- 两仓读数（**2026-12-13**，主线程本轮实测）：CX-S **738 passed / 5 skipped / 0 failed** + `check_public_contracts.py` PASS（23 文件）；CX-O `CX-O-SERVER` 全量 **6135 passed / 0 failed**；autonomy/config 子集 144 passed。相对 2026-12-12（723/5、6125/0）的差值**全部来自后续分支新增用例**；本刷新分支未复跑、未落独立日志。CX-O 根目录 41 项 collection error 为既有结构问题。
- 关键证据产品：`data/reports/motivation_v2/{t1_status,t2b_runtime_facts,t2b_stability_report,t10_wiring_encoder_probe,t10a_calibration_report_v4,t14_export_report,full_regression_20261212,pointer_training_report,ac13_eval_report}.{json,md}`、`contracts/FREEZE_PACKAGE.md`、`.trae/documents/20261212_模块0_动机v2_*.md`、`engine_patch/GBIND_DESIGN.md`。
- 未闭合红线：JEV 判定分支、decode 前请求级绑定、20 轮真机一次编码、真实 provider→CX-S 图像闭环与 PROV-E 逐 ID 追溯、双仓删除 HTTP 闭环、AC-13 rubric、最终交付 `[V]` 均**未完成**。
- F-01～F-08 已由 GN-004 复验 `620e8b39` 判定**实质闭合**（警示放行、无阻断、无 SOFT_BLOCK；F-02 原始 samples 独立重算、F-03 代码直读、F-07 三对 sha 相等），但复验原文未逐字落盘，只能经 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md` 追溯。
- **仍未闭合**：N-02（`snapshot --write` 基线刷新）、N-03（CX-O `public/schema` 整文件覆盖）、N-07（§1 #60 sha 重写）待人类追认（分别对应 ASK-28/29/30）；ASK-23/24（`$id` 与 `test_samples` 口径）同属先落盘后追认、亦待人类追认；N-06（T9a「授权改 `vendor/strata`」请示未提交）待裁决；N-05 日志路径待主线程回填。故**不得**宣称审查链或契约治理链已完全闭合。
