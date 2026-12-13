"""动机 v2 跨仓接口草案；正式落地时分别拆到 CX-O/CX-S 的 public/interface_stub。

Raises 段中的错误码全部取自 `core/errors.md` 第 1 节错误码表；`retry` 语义见该文件第 2 节六值枚举。
"""
from __future__ import annotations

from typing import Any, Mapping, Protocol, Sequence

class MotivationV2Error(Exception):
    """全部对外异常的唯一定义；调用方必须按 `error_code` 分支处理。

    `retry` 只取 `core/errors.md` 第 2 节枚举之一：
    `no` / `same_request_limited` / `after_repair` / `rearbitrate` /
    `safe_restart_once` / `poll`。

    `details` 为 `dict | None`，禁止放入内部堆栈、原图/原文或 API key。
    """

    error_code: str
    message: str
    retry: str
    details: dict[str, Any] | None

    def __init__(
        self,
        error_code: str,
        message: str,
        retry: str = "no",
        details: dict[str, Any] | None = None,
    ) -> None: ...

class EventStore(Protocol):
    def append(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """校验并追加一条事件，由 reducer 赋值 `state_version` 后落库，返回落库事件与推进后的状态版本。

        返回形状: `{"event": event, "state_version": int}`（event 内 `state_version` 为 reducer 赋值结果）。
        `event.state_version` 必填但**只能由 reducer 写**：调用方投递的 `state_version` 不被信任，
        由 reducer 按当前状态覆盖；校验路径缺该字段即 422。

        Raises:
            MotivationV2Error: `motivation_event_invalid`（422，事件载荷不符合数据契约，含缺 `state_version`）；
                `event_sequence_conflict`（409，同 seq 已存在不同事件，禁止覆盖）；
                `event_gap_closed`（409，超出水印仍缺 seq，需先补缺口）。
        """

    def replay(self, agent_id: str, session_id: str, *, up_to_seq: int | None = None) -> dict[str, Any]:
        """按 seq 回放事件重建投影状态。

        Raises:
            MotivationV2Error: `motivation_state_corrupt`（409，快照或日志不可解析，须隔离原文件）；
                `event_gap_closed`（409，回放路径存在缺失 seq，必须显式报缺口）；
                `motivation_persist_error`（503，持久层读取失败，同 request id 至多一次）。
        """

    def create_deletion(self, deletion_id: str, selector: Mapping[str, Any]) -> dict[str, Any]:
        """按选择器创建删除作业并返回 deletion 回执。

        Raises:
            MotivationV2Error: `privacy_authorization_required`（403，无删除授权，禁止以重试绕过）；
                `deletion_in_progress`（409，同 deletion_id 已在执行，只能按 `poll` 处理）。
        """

class MotivationReducer(Protocol):
    def apply(self, state: Mapping[str, Any], event: Mapping[str, Any]) -> dict[str, Any]:
        """把单条事件应用到状态，返回新状态（不修改入参）。

        Raises:
            MotivationV2Error: `motivation_event_invalid`（422，事件载荷不符合数据契约）；
                `event_sequence_conflict`（409，seq 与已应用事件冲突）；
                `event_gap_closed`（409，应用路径缺前置 seq）。
        """

    def snapshot_hash(self, state: Mapping[str, Any]) -> str:
        """计算状态快照的确定性摘要。

        Raises:
            MotivationV2Error: `motivation_state_corrupt`（409，状态缺必填字段或含非法值，禁止静默计算）。
        """

class AffectPolicy(Protocol):
    def arbitrate(
        self,
        *,
        agent_id: str,
        session_id: str,
        turn_id: str,
        generation_round: int,
        state_version: int,
        episode: Mapping[str, Any] | None,
        effective_mode: str,
        mode_cause: str,
        grants: Mapping[str, bool],
    ) -> dict[str, Any]:
        """在给定 state_version 上仲裁一轮 affect 结果与方向意图。

        `effective_mode` / `mode_cause` 必须传入 `ext#/definitions/effectiveMode` 的求交结果：
        前者取 `off` / `observe` / `shadow` / `enabled`，后者取
        `enabled_false` / `auto_start_false` / `mode_off` / `ok`。
        **不得直接传配置原文 `mode`，必须传入求交结果**——`enabled` / `auto_start` / `mode`
        的求交（fail-closed，只压不上抬）只在 CX-O 侧单点计算一次
        （见 `core/compatibility_matrix.md` §5），CX-S 侧不得用配置原文重算。
        `mode_cause != "ok"` 时 `effective_mode` 必为 `off`（gate 强制时 `forced_off=true`），
        此时 messages / TTS / steer 三条出站全关。

        Raises:
            MotivationV2Error: `agent_mapping_missing`（预检 422，缺 cxo→cx agent 映射，禁止回落 agent 1）；
                `intent_state_version_stale`（409，state_version 已落后，须 `rearbitrate`）；
                `motivation_event_invalid`（422，episode/state 载荷不符合数据契约）。
        """

class JevJudge(Protocol):
    async def decide(self, question: Mapping[str, Any], *, vision_handle: str | None = None) -> dict[str, Any]:
        """对 jevQuestion 产出三态判定（choice/score/noul）。

        Raises:
            MotivationV2Error: `jev_unavailable`（503/降级事件，评价器不可用，回退规则且本轮无判定注入）；
                `jev_invalid_output`（双轨，D-15：内部评价层 `200 + degraded=true` 并必填
                    `degraded_reason` / `probabilities_source`；对外 provider 层映射 502，
                    见 core/errors.md §1.1。禁止把自由文本当概率）；
                `visual_tap_unsupported`（409，模型不支持视觉证据）。
        """

class AffectClient(Protocol):
    async def precheck(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """向 CX-S 预检，返回 `precheckResponse` 信封（不返回平铺结果）。

        返回形状（与 core/motivation_v2.schema.json#/definitions/precheckResponse 一一对应）:
            `{"precheck": precheckResult, "bindings": issuedBinding[]}`
        - `precheck`：候选清单 + 候选执行 hash + `a10_status` + `expires_at`；
        - `bindings`：本次预检签发的初始 binding 列表，与 `precheck.candidates` 一一对应；
          零候选时为空数组。初始 binding 的 `status` 仍是初始签发态，未提交引擎前不得当作可执行态。

        状态迁移约束（见 core/compatibility_matrix.md）：只有 `committed` 的 binding 可驱动注入；
        预检签发后旧 binding 不得被唤醒、不得跳级提交，迁移非法时由 `submit_binding` 侧拒绝。

        Raises:
            MotivationV2Error: `request_id_not_issued`（409，旧 direct request_id 不能兑换新 binding）；
                `agent_mapping_missing`（422，缺少显式 agent 映射）；
                `intent_expired`（409，intent 已过期，须 `rearbitrate`）。
        """

    async def submit_binding(self, binding: Mapping[str, Any]) -> dict[str, Any]:
        """提交 binding 并等待引擎回执。

        Raises:
            MotivationV2Error: `decision_binding_rejected`（生成前/流错误，仅安全会话确认后一次 null 重启；
                非法状态迁移一律走本码：跳过 `selected` 直提 `committed`、终态 binding 被重新唤醒/重放等）；
                `candidate_hash_mismatch`（409，认证后改写 units）；
                `a10_coverage_mismatch`（409，hash 匹配但执行制品不同）。
        """

    async def delete(self, deletion: Mapping[str, Any]) -> dict[str, Any]:
        """提交两仓删除作业并返回 deletionReceipt。

        回执的 `status` 迁移见 core/compatibility_matrix.md：`accepted→propagating→deleted` /
        `failed|pending_retry→propagating`，`deleted` 为终态。非法迁移（`deleted→propagating`、
        `failed→deleted`、`pending_retry→deleted` 等）必须被业务拒绝并保留原回执，不得把回执改写成合法态。

        Raises:
            MotivationV2Error: `privacy_authorization_required`（403，无删除授权）；
                `deletion_in_progress`（409，作业仍在执行或 repeat 提交同一 deletion_id，只能 `poll`）；
                `deletion_failed`（503，作业失败或回执迁移非法，须 `poll` 且不得宣称 deleted）。
        """

class DecisionRuntime(Protocol):
    def prepare(self, candidates: Sequence[Mapping[str, Any]], context: Mapping[str, Any]) -> dict[str, Any]:
        """下发候选执行制品，产出可 join 的 request 集合。

        Raises:
            MotivationV2Error: `units_exceeded`（422，units 数超上限，须 `rearbitrate`）；
                `kappa_mismatch`（422，kappa 口径与标定不一致）；
                `model_incompatible`（409，模型不支持 affect，停用自动注入）。
        """

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """在预算内 join 引擎结果并重算执行 hash。

        Raises:
            MotivationV2Error: `decision_deadline_exceeded`（200 degraded/引擎事件，join 取消，仅可 `safe_restart_once`）；
                `candidate_hash_mismatch`（409，join 期重算 hash 与报告不一致）。
        """

    def bind(self, request_id: int, candidate_execution_hash: str, binding: Mapping[str, Any]) -> dict[str, Any]:
        """把已 join 的 request 与候选执行 hash 绑定为 committed binding。

        Raises:
            MotivationV2Error: `candidate_hash_mismatch`（409，hash 与候选不一致）；
                `a10_coverage_mismatch`（409，A10 覆盖范围不精确）；
                `decision_binding_rejected`（流错误，binding 不可提交，须安全会话确认）。
        """

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """取消一轮决策并释放引擎侧占位。

        Raises:
            MotivationV2Error: `decision_stream_started`（流错误，禁止整轮重试，按既有中断处理）；
                `motivation_persist_error`（503，取消结果未落盘）。
        """

    def capabilities(self) -> dict[str, Any]:
        """返回当前引擎/模型的能力集合（是否支持 affect、visual tap、A10）。

        Raises:
            MotivationV2Error: `unsupported_model_for_affect`（409，不加载 q36 方向）；
                `cx_s_unavailable`（内部熔断，能力查询不可得，同 request id 至多一次）。
        """

class ExecutionHasher(Protocol):
    def candidate_hash(self, execution_artifact: Mapping[str, Any]) -> str:
        """按 canonicalization 规则计算候选执行 hash。

        Raises:
            MotivationV2Error: `motivation_event_invalid`（422，执行制品缺必填字段或含 NaN/Infinity）；
                `units_exceeded`（422，units 数超上限，哈希无意义）。
        """

    def binding_hash(self, binding: Mapping[str, Any]) -> str:
        """按 canonicalization 规则计算 binding hash。

        Raises:
            MotivationV2Error: `motivation_event_invalid`（422，binding 缺必填字段或含非法值）；
                `invalid_kappa`（422，kappa 非法，哈希无意义）。
        """
