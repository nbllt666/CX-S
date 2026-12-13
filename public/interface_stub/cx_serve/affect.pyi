"""`cx_serve.affect` 接口契约（T7 precheck / binding 服务层）。

来源：由 `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.pyi`
的 `AffectClient`（precheck / submit_binding / delete 的对外语义）与
`design/t7_precheck_service.md`（E1–E6 落点、14 条 binding 迁移、request id 分配式）拆分而来。
文件名与实现模块 `cx_serve/affect.py` 一致（此前"文件名待确认"阻断项由此闭合）。

约定：
- 全部错误以 `ServiceError`（`ContractError` 子类）抛出，`code` 取自 `core/errors.md` 38 码，
  `retry` 只取六值枚举，`details` 禁止放入原文/原图/完整张量/API key；
- `capabilities()` 的字段集尚未冻结（`design/t7_precheck_service.md` §8-2），改字段须先冻结契约；
- `decision_runtime` 的 join/bind 属 T9b，本存根只覆盖 T7 已落地的纯服务层。
"""

from __future__ import annotations

from typing import Any, Mapping

from cx_steer.errors import ContractError

#: 错误信封版本
SCHEMA_VERSION: int
#: `steer_request_id = epoch * STRIDE + counter`
REQUEST_ID_STRIDE: int
#: `intent_ttl_s` 默认值与上限（秒）
DEFAULT_INTENT_TTL_S: float
MAX_INTENT_TTL_S: float
#: A10 结论缓存 TTL（秒）
DEFAULT_A10_CACHE_TTL_S: float
#: join 预算（毫秒，T9b 消费）
DEFAULT_JOIN_BUDGET_MS: int
#: `issuedBinding.status` 六态
BINDING_STATUSES: tuple[str, ...]
TERMINAL_BINDING_STATUSES: frozenset[str]
ACTIVE_BINDING_STATUSES: frozenset[str]
#: binding 14 条迁移（合法 6 条 + 非法 8 条的逐行错误码）
BINDING_TRANSITIONS: frozenset[tuple[str, str]]
BINDING_ILLEGAL_CODES: dict[tuple[str, str], str]
#: `issuedBinding` 的 9 个裸上下文字段
BINDING_CONTEXT_FIELDS: tuple[str, ...]
#: `deletionReceipt` 14 条迁移（合法 8 条 + 非法 6 条的逐行错误码）
DELETION_TRANSITIONS: frozenset[tuple[str, str]]
DELETION_ILLEGAL_CODES: dict[tuple[str, str], str]
#: 逐码 retry（六值枚举）与仅两处允许的 parent_code
RETRY_BY_CODE: dict[str, str]
PARENT_CODE_BY_CODE: dict[str, str]
#: 内部原因白名单：只进 details / unavailable，不得作 error_code
INTERNAL_REASONS: frozenset[str]
#: 客户端不得下发的系数/标定字段
FORBIDDEN_INTENT_FIELDS: tuple[str, ...]
#: 首版可借用 q36 方向与标定的模型档
AFFECT_SUPPORTED_MODEL_TAGS: frozenset[str]
#: 预检侧旋钮策略缺省（`c = c_max × knob^γ`；可被 `config["knob"]` 整体覆盖）
DEFAULT_KNOB_POLICY: Mapping[str, Any]

class ServiceError(ContractError):
    """新端点错误载体（`errors.md` §4 版本化信封）。

    Attributes:
        code: 38 码之一。
        status: HTTP 数值（403/409/422/503）。
        retry: `no` / `same_request_limited` / `after_repair` / `rearbitrate` /
            `safe_restart_once` / `poll` 之一。
        details: 结构化补充；禁止放入原文、原图、完整张量、API key。
        parent_code: 只有 `model_mismatch` / `compat_mismatch` 两处非空。
    """

    retry: str
    details: dict[str, Any] | None
    parent_code: str | None

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
        retry: str | None = None,
        parent_code: str | None = None,
    ) -> None: ...

    def to_envelope(self, trace_id: str | None = None) -> dict[str, Any]:
        """转 `errors.md` §4 信封（409/422/503 一律同形）。"""

class IssuedRecord:
    """一次预检签发的 request id 归属记录（缓存不落盘，重启即失效）。"""

    steer_request_id: int
    trace_id: str
    cxo_agent_id: str
    cx_agent_id: int
    session_id: str
    turn_id: str
    generation_round: int
    intent_id: str
    intent_version: int
    state_version: int
    engine_slot: int
    expires_at: float
    candidate_hashes: tuple[str, ...]
    binding_ids: tuple[str, ...]
    consumed: bool

class RequestIdAllocator:
    """`steer_request_id = epoch * STRIDE + counter`：启动换代次 + 进程内单调 + issued 缓存 TTL。"""

    def next_request_id(self) -> int:
        """分配下一个 id（单调 +1；单 epoch 溢出即拒，避免静默回绕）。"""

    def register(self, record: IssuedRecord) -> IssuedRecord:
        """登记签发记录进防重放缓存。

        Raises:
            ServiceError: `decision_binding_rejected`（同一 id 重复签发）。
        """

    def lookup(self, steer_request_id: int, *, now: float | None = None) -> IssuedRecord:
        """按 id 取签发记录。

        Raises:
            ServiceError: `request_id_not_issued`（未由本进程签发，含旧 direct id 与伪造 id）；
                `intent_expired`（已过 `expires_at`）。
        """

    def consume(self, steer_request_id: int, *, now: float | None = None) -> IssuedRecord:
        """消费语义：每个 id 只允许一次成功 bind。

        Raises:
            ServiceError: `request_id_not_issued` / `intent_expired` / `decision_binding_rejected`
                （已消费 = 重放）。
        """

    def sweep(self, *, now: float | None = None) -> list[int]:
        """周期性清扫过期项，返回被清理的 id 升序列表。"""

    def __len__(self) -> int: ...

class AgentMapper:
    """`cxo_agent_id → cx_agent_id` 显式映射；空表 = 禁止注入，任何路径不得回落 1。"""

    def resolve(self, cxo_agent_id: str) -> int:
        """未命中即拒绝（不猜、不兜底）。

        Raises:
            ServiceError: `agent_mapping_missing`（422，`retry=after_repair`，
                `details={cxo_agent_id, mapping_version}`）。
        """

    def replace(self, mapping: Mapping[str, Any] | None) -> str:
        """整体替换映射（禁止逐键热改），返回新 `mapping_version`。"""

    def snapshot(self) -> dict[str, Any]:
        """映射表快照（`{mapping_version, entries}`），供能力查询使用。"""

class AttestationCache:
    """A10 结论缓存：key = `candidate_execution_hash`，只存摘要（不缓存 payload / 报告全文）。"""

    def get(
        self,
        candidate_execution_hash: str,
        fingerprint: str,
        *,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """命中返回摘要副本；来源指纹变或超 TTL → 失效并返回 None。"""

    def put(
        self,
        candidate_execution_hash: str,
        fingerprint: str,
        summary: Mapping[str, Any],
        *,
        now: float | None = None,
    ) -> None:
        """写入摘要（不含 payload）。"""

    def invalidate(self, candidate_execution_hash: str) -> None:
        """显式失效单条。"""

    def __len__(self) -> int: ...

def source_fingerprint(payload: Mapping[str, Any]) -> str:
    """执行制品的来源指纹（A10 缓存失效判据：sources 任一 sha / 模型档 / 引擎变）。"""

def attestation_summary(attestation: Mapping[str, Any]) -> dict[str, Any]:
    """`a10Attestation` → 缓存摘要（只留比对所需字段）。"""

def verify_attestation(
    payload: Mapping[str, Any],
    attestation: Mapping[str, Any] | None,
    *,
    expected_compat_sha256: str | None = None,
) -> str:
    """从**实际待发 payload** 重算 hash 并与 A10 报告逐项比对，返回重算值。

    报告文件不变不构成复用理由：执行字段被改写只能由 hash 发现。

    Raises:
        ServiceError: `candidate_hash_mismatch`（409，hash 与报告不一致）；
            `a10_unavailable`（409，报告缺失 / verdict≠pass / 来源缺或不符）；
            `a10_coverage_mismatch`（409，`mode≠exact` 或 `spec_count≠1`）；
            `model_mismatch` / `compat_mismatch`（409，父码 `model_incompatible`）；
            `motivation_event_invalid`（422，payload 缺字段 / NaN / `write_weight` 长度不符）。
    """

class BindingRecord:
    """binding 记录（只有 CX-S 有；`to_public()` 落 `issuedBinding` 形状）。"""

    binding_id: str
    cxo_agent_id: str
    session_id: str
    turn_id: str
    generation_round: int
    steer_request_id: int
    state_version: int
    intent_id: str
    intent_version: int
    engine_slot: int
    candidate_execution_hash: str
    a10_attestation_id: str
    expires_at: float
    status: str
    candidate_id: str
    cx_agent_id: int
    ack: dict[str, Any] | None

    def context(self) -> dict[str, Any]:
        """9 字段绑定上下文（`bindingCore`）。"""

    def to_public(self) -> dict[str, Any]:
        """`issuedBinding` 线路形态（13 必填 + 可选 ack）。"""

class BindingStore:
    """binding 记录 + 14 条迁移的强制方（判定权在 T7，不在 T9 引擎）。"""

    def issue(self, record: BindingRecord, *, now: float | None = None) -> BindingRecord:
        """签发初始 binding（`status=prepared`）。

        Raises:
            ServiceError: `decision_binding_rejected`（非 prepared / 重复 binding_id）；
                `intent_expired`（签发即过期）；`motivation_persist_error`（503，落盘失败）。
        """

    def get(self, binding_id: str) -> BindingRecord:
        """按 id 取记录。

        Raises:
            ServiceError: `decision_binding_rejected`（不存在，不泄露"曾存在"）。
        """

    def assert_transition(self, from_status: str, to_status: str) -> None:
        """逐行强制 14 条 binding 迁移（B01–B06 合法；B07–B14 带专属错误码）。"""

    def select(
        self,
        binding_id: str,
        *,
        context: Mapping[str, Any] | None = None,
        now: float | None = None,
    ) -> BindingRecord:
        """B01 `prepared→selected`：九字段上下文一致 + 未过期 + 单活动锁。

        Raises:
            ServiceError: `decision_binding_rejected`（非法迁移 / 上下文不一致 /
                `single_active_violation`）；`intent_expired`。
        """

    def commit(
        self,
        binding_id: str,
        *,
        payload: Mapping[str, Any] | None = None,
        now: float | None = None,
    ) -> BindingRecord:
        """B04 `selected→committed`：join 前重算 hash（R2）通过才写 committed。

        `payload` 必须是**即将随 chat 请求下发的那份**（禁止复用 E1 中间对象）。

        Raises:
            ServiceError: `candidate_hash_mismatch`（409，同时记 `selected→rejected`）；
                `decision_binding_rejected`（非法迁移）；`intent_expired`。
        """

    def reject(
        self,
        binding_id: str,
        *,
        reason: str = "engine_rejected",
        now: float | None = None,
    ) -> BindingRecord:
        """B05 `selected→rejected`：接收 T9 `BIND_ERR` 或 R2 失败。"""

    def cancel(
        self,
        binding_id: str,
        *,
        reason: str = "client_cancel",
        now: float | None = None,
    ) -> BindingRecord:
        """B02 `prepared→cancelled`（E6，`compatibility_matrix.md` B02 明文要求）。"""

    def sweep(self, *, now: float | None = None) -> list[str]:
        """B03/B06 TTL 清扫：`prepared/selected` 过期 → `expired`，返回 id 升序列表。"""

    def __len__(self) -> int: ...

class TrackDecision:
    """双轨判定结果：`legacy` 时 `request_id` / `cx_agent_id` 一律 None（不介入旧轨）。"""

    track: str
    request_id: int | None
    cx_agent_id: int | None
    binding_id: str | None
    reason: str

def resolve_track(
    body: Mapping[str, Any],
    *,
    allocator: RequestIdAllocator,
    agents: AgentMapper,
    now: float | None = None,
) -> TrackDecision:
    """双轨判据只有一条：请求体是否携带顶层 `binding_id`。

    Raises:
        ServiceError: `request_id_not_issued`（新轨 id 未签发 / 不属于该 binding）；
            `intent_expired`（issued 已过期）；`agent_mapping_missing`（映射缺失）。
    """

class EvaluatedCandidate:
    """通过 A10 的可注入候选（候选 ↔ binding 一一对应的来源）。"""

    candidate: Any
    artifact: Any
    candidate_execution_hash: str
    attestation: dict[str, Any]

class PrecheckService:
    """E1 `/v1/affect/precheck` 的纯服务实现（不启动 HTTP、不驱动引擎）。"""

    def prepare(
        self,
        intent: Mapping[str, Any],
        episode: Mapping[str, Any],
        state_version: int,
        *,
        needs: Mapping[str, Any] | None = None,
        knob: float | int | Mapping[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """预检：返回 `precheckResponse`（`{precheck, bindings[]}`），二者一一对应。

        零候选返回 200 + `bindings=[]`；有候选但 A10 全过滤则抛 409（**不构造**
        `precheckResponse`，被过滤清单走 `details.filtered_candidates[]`）。

        `knob`（`c = c_max × knob^γ`）在预检**之前**确定，缩放执行制品 `alpha_abs`
        后再重算 hash 与 A10 校验。`None` = 未启用（保留既有逐字节行为）；
        `0` / `zeroed` = 不注入；`mode=shadow` = 只写影子报告、不出站。旋钮被拒
        （`knob_out_of_range` / `knob_rate_limited` / `c_max_above_max` / `gamma_invalid`）
        一律 422、原码在 `details.code`，且先落 `knob_audit`。

        Raises:
            ServiceError: `request_id_not_issued` / `agent_mapping_missing` / `intent_expired` /
                `intent_state_version_stale` / `motivation_event_invalid` / `units_exceeded` /
                `candidate_hash_mismatch` / `a10_unavailable` / `a10_coverage_mismatch` /
                `model_mismatch` / `compat_mismatch` / `unsupported_model_for_affect` /
                `motivation_persist_error`。
        """

class DeletionReceipt:
    """`deletionReceipt` 线路形态（主 schema 8 必填 + 可选计数）。"""

    deletion_id: str
    status: str
    cxo_delete_ok: bool
    cx_s_delete_ok: bool
    all_old_refs_unreadable: bool
    failures: tuple[str, ...]
    next_retry_at: str | None
    deletion_epoch: int
    cxo_deleted: int
    cx_s_deleted: int

    def to_public(self) -> dict[str, Any]:
        """`deletionReceipt` JSON 形态。"""

class DeletionStore:
    """删除回执 store（最小实现）：强制 14 条迁移 + R3/R5 两条不变式。"""

    def assert_transition(self, from_status: str, to_status: str) -> None:
        """逐行强制 deletionReceipt 14 条迁移（合法 8 / 非法 6）。"""

    def submit(
        self,
        deletion_id: str,
        *,
        authorized: bool,
        now: float | None = None,
    ) -> DeletionReceipt:
        """创建删除回执。

        Raises:
            ServiceError: `privacy_authorization_required`（403，无授权）；
                `deletion_in_progress`（409，同 deletion_id 重复提交，回执不改写）。
        """

    def get(self, deletion_id: str) -> DeletionReceipt:
        """按 id 取回执。

        Raises:
            ServiceError: `deletion_failed`（503，回执不存在）。
        """

    def start(self, deletion_id: str, *, now: float | None = None) -> DeletionReceipt:
        """D01 `accepted→propagating`（先置 propagating 再发对端）。"""

    def finish(
        self,
        deletion_id: str,
        *,
        cx_s_delete_ok: bool,
        all_old_refs_unreadable: bool,
        cx_s_deleted: int = 0,
    ) -> DeletionReceipt:
        """D03 `propagating→deleted`：唯一进入 deleted 的路径。

        Raises:
            ServiceError: `deletion_failed`（503，一侧失败或旧 ref 仍可读）。
        """

    def fail(
        self,
        deletion_id: str,
        *,
        failures: list[str],
        retry_at: str | None = None,
    ) -> DeletionReceipt:
        """D04/D05 `propagating→failed|pending_retry`，随后 503。

        Raises:
            ServiceError: `deletion_failed`（503，`details.next_retry_at` 区分是否排期）。
        """

def capabilities(
    *,
    model_tag: str = "qwen3.6-35b-a3b",
    engine: str = "strata_q36",
    n_streams: int = 1,
    weights_sha256: str | None = None,
    bind_ack: bool = False,
    agent_mapping: AgentMapper | None = None,
    a10: Mapping[str, Any] | None = None,
    join_budget_ms: int = ...,
) -> dict[str, Any]:
    """能力协商快照：q36/q4、视觉、tap、decision、vLLM=planned。

    `bind_ack=false` 时 `decision.ac14_proven` 必须为 false（不得声称 AC-14 通过）。
    字段集尚未冻结（`design/t7_precheck_service.md` §8-2），改字段须先冻结契约。
    """
