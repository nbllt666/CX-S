"""T7：CX-S 侧 precheck / binding 纯服务层（不启动 HTTP，便于单测）。

口径来源（只读）：
- `contracts/design/t7_precheck_service.md`：E1–E6 端点职责、request id 分配式、agent 显式映射、
  A10 三处重算、binding 14 条迁移落点、382 项测试计划；
- `.trae/specs/expand-emotion-directions-171/spec.md`「注入强度旋钮」：`c = c_max × knob^γ`、
  0 档不注入、归零、变化率限制、shadow 只影响影子报告、旋钮进审计；
- `contracts/design/t9_bind_ack.md`：`bind_ack` 缺失时不得声称 AC-14；
- `public/schema/motivation_v2.schema.json`：`precheckResponse` / `issuedBinding` / `bindingCore` /
  `deletionReceipt` 的字段与取值域；
- `core/motivation_v2_ext.schema.json`：`intent` / `a10Attestation` / `a10Coverage` / `steerAck`。

约束（写死）：
- 本模块**不启动 HTTP、不读全局状态、不落盘业务数据**（审计与 TTL 缓存均为内存态）
  → 端点装配（FastAPI）留给调用方，本模块只提供可单测的纯服务层；
- `candidate_execution_hash` **只**复用 `cx_steer.affect.execution_hash`
  （`canonicalization.md` §4 的 binary32 口径），**不得**改用 `cx_steer.canonical.hash_canonical`；
- agent 映射**空表 = 禁止注入**，任何路径不得回落 `agent_id=1`；
- request id 归属判定**只看 issued 缓存**，不看数值区间；
- 错误码全部取自 `core/errors.md` 38 码，不新增；内部原因（`low_confidence` /
  `direction_uncalibrated` 等）只进 `details` / `unavailable`，**不得**作 `error_code` 输出。
- 旋钮被拒（`knob_out_of_range` / `knob_rate_limited` / `c_max_above_max` / `gamma_invalid`）
  在 `affect_decision` 侧是内部词，本层映射为 422 `motivation_event_invalid` 并保留原码于
  `details.code`；旋钮审计只进内存 `knob_audit`（不落盘、不含原文/张量）。

T9 接入点（本批不实现）：`decision_runtime.py` 的 `join` / `bind` 与引擎 `GBIND` ack 映射。
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from cx_serve import affect_config, affect_decision, jev
from cx_steer._atomic import replace_with_retry
from cx_steer.affect import (
    Candidate,
    ExecutionArtifact,
    SelectionResult,
    execution_hash,
    select_directions,
)
from cx_steer.errors import ContractError

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
#: 错误信封版本（`errors.md` §4 版本化信封）
SCHEMA_VERSION = 1

#: `steer_request_id = epoch * STRIDE + counter`；与旧 `request_seq` 小整数空间不相交
REQUEST_ID_STRIDE = 1_000_000_000

#: `intent_ttl_s` 默认与上限（`motivation_v2_config.schema.json` / ext `intent.ttl_s`）
DEFAULT_INTENT_TTL_S = 30.0
MAX_INTENT_TTL_S = 30.0

#: A10 结论缓存 TTL（复用配置键 `a10_cache_ttl_s` 语义）
DEFAULT_A10_CACHE_TTL_S = 300.0

#: join 预算（`decision_join_budget_ms`，T9b 消费）
DEFAULT_JOIN_BUDGET_MS = 100

#: 未配置 `precheck_epoch_path` / `precheck_epoch` 时的进程内代次
#: （进程内防重放仍生效；跨重启防重放须显式配置 epoch 文件）
DEFAULT_PRECHECK_EPOCH = 1

#: `issuedBinding.status` 六态（主 schema）
BINDING_STATUSES: tuple[str, ...] = (
    "prepared",
    "selected",
    "committed",
    "rejected",
    "cancelled",
    "expired",
)

#: 终态集合：不得被唤醒、不得重放（B09–B13）
TERMINAL_BINDING_STATUSES: frozenset[str] = frozenset(
    {"committed", "rejected", "cancelled", "expired"}
)

#: 占用单活动锁的状态（B04 完成后仍占锁，T9 轮末释放）
ACTIVE_BINDING_STATUSES: frozenset[str] = frozenset({"selected", "committed"})

#: 28 条迁移中 **binding 的 14 条**：合法 6 条（B01–B06）
BINDING_TRANSITIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("prepared", "selected"),
        ("prepared", "cancelled"),
        ("prepared", "expired"),
        ("selected", "committed"),
        ("selected", "rejected"),
        ("selected", "expired"),
    }
)

#: 非法 8 条（B07–B14）的逐行错误码（唯一两处特例：B13 过期、B14 版本回退）
BINDING_ILLEGAL_CODES: dict[tuple[str, str], str] = {
    ("prepared", "committed"): "decision_binding_rejected",  # B07 跳级
    ("prepared", "rejected"): "decision_binding_rejected",  # B08 跳级
    ("committed", "selected"): "decision_binding_rejected",  # B09 终态
    ("committed", "prepared"): "decision_binding_rejected",  # B10 终态
    ("rejected", "committed"): "decision_binding_rejected",  # B11 终态
    ("cancelled", "selected"): "decision_binding_rejected",  # B12 终态
    ("expired", "committed"): "intent_expired",  # B13 过期不得注入
    ("selected", "prepared"): "intent_state_version_stale",  # B14 只增不减
}

#: `deletionTombstonePayload.scope` 四值（主 schema / ext schema 同词表）
DELETION_SCOPES: tuple[str, ...] = ("agent", "session", "episode", "export")

#: `deletionReceipt` 14 条迁移：合法 8 条（D01–D08），其余 6 条一律拒（D09–D14）
DELETION_TRANSITIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("accepted", "propagating"),
        ("accepted", "failed"),
        ("propagating", "deleted"),
        ("propagating", "failed"),
        ("propagating", "pending_retry"),
        ("failed", "pending_retry"),
        ("pending_retry", "propagating"),
        ("pending_retry", "failed"),
    }
)

#: 非法 deletion 迁移的逐行错误码（D14 为"不可回退初始态"）
DELETION_ILLEGAL_CODES: dict[tuple[str, str], str] = {
    ("accepted", "deleted"): "deletion_failed",  # D09
    ("failed", "deleted"): "deletion_failed",  # D10
    ("pending_retry", "deleted"): "deletion_failed",  # D11
    ("deleted", "propagating"): "deletion_failed",  # D12
    ("deleted", "pending_retry"): "deletion_failed",  # D13
    ("propagating", "accepted"): "deletion_in_progress",  # D14
}

#: `errors.md` §2 六值 retry 枚举（逐码取值）
RETRY_BY_CODE: dict[str, str] = {
    "cx_s_unavailable": "same_request_limited",
    "agent_mapping_missing": "after_repair",
    "request_id_not_issued": "after_repair",
    "intent_expired": "rearbitrate",
    "intent_state_version_stale": "rearbitrate",
    "candidate_hash_mismatch": "after_repair",
    "a10_unavailable": "after_repair",
    "a10_coverage_mismatch": "after_repair",
    "model_mismatch": "after_repair",
    "compat_mismatch": "after_repair",
    "model_incompatible": "no",
    "unsupported_model_for_affect": "no",
    "units_exceeded": "rearbitrate",
    "motivation_event_invalid": "no",
    "decision_binding_rejected": "safe_restart_once",
    "decision_deadline_exceeded": "safe_restart_once",
    "motivation_persist_error": "same_request_limited",
    "privacy_authorization_required": "no",
    "deletion_in_progress": "poll",
    "deletion_failed": "poll",
    "jev_unavailable": "same_request_limited",
    "jev_invalid_output": "no",
    "visual_tap_unsupported": "no",
}

#: 只有这两处允许出现 `parent_code`（`errors.md` §3）
PARENT_CODE_BY_CODE: dict[str, str] = {
    "model_mismatch": "model_incompatible",
    "compat_mismatch": "model_incompatible",
}

#: 内部原因白名单：只进 `details` / `unavailable`，**不得**作 `error_code`（`t7` §6.2）
INTERNAL_REASONS: frozenset[str] = frozenset(
    {
        "low_confidence",
        "no_rule_matched",
        "need_not_steer_mappable",
        "need_absent",
        "direction_unregistered",
        "direction_uncalibrated",
        "polarity_conflict",
        "direction_not_in_affect_allowlist",
        "trimmed_by_dirs_cap",
        "direction_degenerate",
    }
)

#: 客户端**不得**下发的系数/标定字段（`adapter.FORBIDDEN_STEER_FIELDS` 同口径）
FORBIDDEN_INTENT_FIELDS: tuple[str, ...] = (
    "alpha_abs",
    "alpha_norm",
    "g",
    "g_raw",
    "p_bar",
    "inv_sigma",
    "kappa",
    "write_weight",
)

#: 首版层集之外的模型档一律不得借用 q36 方向与标定
AFFECT_SUPPORTED_MODEL_TAGS: frozenset[str] = frozenset(
    {"qwen3.6:35a3b", "qwen3.6-35b-a3b"}
)

#: 预检侧旋钮策略缺省（spec「注入强度旋钮」：`c = c_max × knob^γ`）。
#: 与 `affect_decision.DEFAULT_CONFIG` 的差别只在**服务策略**：全局上限 0.5、每分钟最多 0.2 档，
#: 均比模块常量（草案 schema 同界：1.0 / 0.5）更保守，且可被 `config["knob"]` 整体覆盖。
DEFAULT_KNOB_POLICY: Mapping[str, Any] = {
    "gamma": affect_decision.DEFAULT_GAMMA,
    "c_max": affect_decision.DEFAULT_C_MAX,
    "global_c_max": 0.5,
    "max_delta_per_min": 0.2,
    "layer_c_max": {},
}


# --------------------------------------------------------------------------
# 错误信封
# --------------------------------------------------------------------------
class ServiceError(ContractError):
    """新端点错误载体：保留 `ContractError.status/code`，补齐 `retry` / `details`。

    `status` 供既有 `app.py` 异常处理器复用；`retry` 只取 `errors.md` §2 六值枚举之一；
    `details` 禁止放入原文/原图/完整张量/API key。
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
    ) -> None:
        super().__init__(message, status=status, code=code)
        self.retry = retry or RETRY_BY_CODE.get(code, "no")
        self.details = dict(details) if details else None
        self.parent_code = parent_code or PARENT_CODE_BY_CODE.get(code)

    def to_envelope(self, trace_id: str | None = None) -> dict[str, Any]:
        """`errors.md` §4 版本化信封（409/422/503 一律同形）。"""
        body: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "error_code": self.code,
            "message": self.message,
            "retry": self.retry,
            "trace_id": trace_id or "",
        }
        if self.parent_code:
            body["parent_code"] = self.parent_code
        if self.details:
            body["details"] = self.details
        return body


# --------------------------------------------------------------------------
# 时间与指纹工具
# --------------------------------------------------------------------------
def _timestamp(ts: float) -> str:
    """epoch 秒 → RFC3339 UTC（秒精度，与 `timestamp` 定义一致）。"""
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp(text: str) -> float:
    """RFC3339 → epoch 秒；不可解析即 `motivation_event_invalid`（不静默取默认值）。"""
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError as exc:
        raise ServiceError(
            "motivation_event_invalid",
            f"时间戳不可解析: {text!r}",
            status=422,
            details={"field": "expires_at"},
        ) from exc


def source_fingerprint(payload: Mapping[str, Any]) -> str:
    """执行制品的来源指纹（A10 缓存失效判据 §4.3 ③④）。"""
    sources = dict(payload.get("sources") or {})
    model = dict(payload.get("model") or {})
    material = {
        "sources": {key: str(sources.get(key) or "") for key in sorted(sources)},
        "model_tag": str(model.get("tag") or ""),
        "engine": str(model.get("engine") or ""),
        "compat_sha256": str(model.get("compat_sha256") or ""),
    }
    return hashlib.sha256(
        json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# --------------------------------------------------------------------------
# request id 分配 + 防重放缓存
# --------------------------------------------------------------------------
@dataclass(frozen=True)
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
    candidate_hashes: tuple[str, ...] = ()
    binding_ids: tuple[str, ...] = ()
    consumed: bool = False


class RequestIdAllocator:
    """`steer_request_id = epoch * STRIDE + counter`：启动换代 + 进程内单调 + issued 缓存 TTL。

    - `epoch` 来自 `epoch_path`（JSON `{"epoch": n}`）：进程启动时读并 `+1` 后原子写回；
      文件缺失/不可解析 → **fail-closed** 拒绝启动（静默从 1 重来会让上一进程已签发的 id 重新可签）；
    - `counter` 进程内从 1 递增，不跨进程持久化（重启不续号由 epoch 保证）；
    - 归属判定**只看 `_issued` 缓存**：伪造一个落在合法数值区间的 id 仍是 `request_id_not_issued`。
    """

    def __init__(
        self,
        epoch_path: str | Path | None = None,
        *,
        epoch: int | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._clock = clock or time.time
        self._issued: dict[int, IssuedRecord] = {}
        self.epoch = self._resolve_epoch(epoch_path, epoch)
        self._counter = 0

    # ------------------------------------------------------------ 代次
    @staticmethod
    def _resolve_epoch(epoch_path: str | Path | None, epoch: int | None) -> int:
        if epoch is not None:
            if not _is_int(epoch) or epoch < 1:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"epoch 必须是 ≥1 的整数，实际 {epoch!r}",
                    status=422,
                )
            return int(epoch)
        if epoch_path is None:
            raise ServiceError(
                "motivation_event_invalid",
                "必须提供 epoch 或 epoch_path（禁止静默从 1 重来）",
                status=422,
            )
        path = Path(epoch_path)
        if not path.is_file():
            raise ServiceError(
                "motivation_event_invalid",
                f"epoch 文件缺失，拒绝启动: {path}",
                status=503,
                details={"epoch_path": str(path)},
            )
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            previous = int(document["epoch"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ServiceError(
                "motivation_event_invalid",
                f"epoch 文件不可解析，拒绝启动: {path}",
                status=503,
                details={"epoch_path": str(path)},
            ) from exc
        if previous < 1:
            raise ServiceError(
                "motivation_event_invalid",
                f"epoch 文件内容非法（epoch={previous}），拒绝启动",
                status=503,
                details={"epoch_path": str(path)},
            )
        current = previous + 1
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"epoch": current}, ensure_ascii=False), encoding="utf-8")
        replace_with_retry(tmp, path)
        return current

    # ------------------------------------------------------------ 分配
    def next_request_id(self) -> int:
        """分配下一个 id（单调 +1；溢出即拒，避免静默回绕）。"""
        if self._counter >= REQUEST_ID_STRIDE - 1:
            raise ServiceError(
                "motivation_event_invalid",
                "单个 epoch 的 request id 空间耗尽，必须更换 epoch 后重启",
                status=503,
            )
        self._counter += 1
        return self.epoch * REQUEST_ID_STRIDE + self._counter

    def register(self, record: IssuedRecord) -> IssuedRecord:
        """登记签发记录（进入防重放缓存）。"""
        if record.steer_request_id in self._issued:
            raise ServiceError(
                "decision_binding_rejected",
                f"request id 已签发过: {record.steer_request_id}",
                details={"steer_request_id": record.steer_request_id, "reason": "duplicate_issue"},
            )
        self._issued[record.steer_request_id] = record
        return record

    # ------------------------------------------------------------ 查询
    def lookup(self, steer_request_id: int, *, now: float | None = None) -> IssuedRecord:
        """按 id 取签发记录：未命中 → `request_id_not_issued`；过期 → `intent_expired`。"""
        ts = self._clock() if now is None else float(now)
        record = self._issued.get(int(steer_request_id))
        if record is None:
            raise ServiceError(
                "request_id_not_issued",
                f"steer_request_id={steer_request_id} 未由本进程预检签发（旧 id 不能兑换新 binding）",
                details={"steer_request_id": int(steer_request_id)},
            )
        if ts > record.expires_at:
            self._issued.pop(record.steer_request_id, None)
            raise ServiceError(
                "intent_expired",
                f"steer_request_id={steer_request_id} 已过期（expires_at={_timestamp(record.expires_at)}）",
                details={"steer_request_id": record.steer_request_id},
            )
        return record

    def consume(self, steer_request_id: int, *, now: float | None = None) -> IssuedRecord:
        """消费语义：每个 id 只允许一次成功 bind，重放即 `decision_binding_rejected`。"""
        record = self.lookup(steer_request_id, now=now)
        if record.consumed:
            raise ServiceError(
                "decision_binding_rejected",
                f"steer_request_id={steer_request_id} 已被消费，上一轮 binding 不得重放",
                details={
                    "steer_request_id": record.steer_request_id,
                    "reason": "steer_request_replayed",
                },
            )
        updated = replace(record, consumed=True)
        self._issued[record.steer_request_id] = updated
        return updated

    def sweep(self, *, now: float | None = None) -> list[int]:
        """周期清扫（只扫过期项）：返回被清理的 id 升序列表。"""
        ts = self._clock() if now is None else float(now)
        expired = sorted(key for key, value in self._issued.items() if ts > value.expires_at)
        for key in expired:
            self._issued.pop(key, None)
        return expired

    def __len__(self) -> int:
        return len(self._issued)


# --------------------------------------------------------------------------
# agent 显式映射
# --------------------------------------------------------------------------
class AgentMapper:
    """`cxo_agent_id → cx_agent_id` 显式映射（`motivation_v2_config.schema.json#cx_agent_mapping`）。

    `{}`（默认）= **禁止注入**，不是"允许全部"；空表与缺键同义，均**不得**回落 1。
    """

    def __init__(
        self,
        mapping: Mapping[str, Any] | None = None,
        *,
        audit_path: str | Path | None = None,
    ) -> None:
        self._audit_path = Path(audit_path) if audit_path else None
        self._audit: list[dict[str, Any]] = []
        self._mapping: dict[str, int] = {}
        self._version = ""
        self._load(mapping or {}, event="loaded")

    # ------------------------------------------------------------ 内部
    @staticmethod
    def _normalize(mapping: Mapping[str, Any]) -> dict[str, int]:
        normalized: dict[str, int] = {}
        for key, value in dict(mapping).items():
            if not _is_int(value) or int(value) < 1:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"cx_agent_mapping[{key!r}]={value!r} 必须是 ≥1 的整数",
                    status=422,
                    details={"field": "cx_agent_mapping", "cxo_agent_id": str(key)},
                )
            normalized[str(key)] = int(value)
        return normalized

    @staticmethod
    def _fingerprint(mapping: Mapping[str, int]) -> str:
        material = json.dumps(
            {key: mapping[key] for key in sorted(mapping)},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]

    def _record(self, event: str, cxo_agent_id: str, before: int | None, after: int | None) -> None:
        row = {
            "ts": round(self._clock(), 3),
            "event": event,
            "cxo_agent_id": cxo_agent_id,
            "from_cx_agent_id": before,
            "to_cx_agent_id": after,
            "mapping_version": self._version,
            "operator": "local_admin",
            "trace_id": "",
        }
        self._audit.append(row)
        if self._audit_path is not None:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _load(self, mapping: Mapping[str, Any], *, event: str) -> None:
        normalized = self._normalize(mapping)
        before_map = dict(self._mapping)
        self._mapping = normalized
        self._version = self._fingerprint(normalized)
        if event != "changed":
            self._record(event, "*", None, None)
            return
        for key in sorted(set(before_map) | set(normalized)):
            previous = before_map.get(key)
            current = normalized.get(key)
            if previous == current:
                continue
            if previous is None:
                self._record("added", key, None, current)
            elif current is None:
                self._record("removed", key, previous, None)
            else:
                self._record("changed", key, previous, current)

    @property
    def mapping_version(self) -> str:
        return self._version

    @property
    def audit(self) -> list[dict[str, Any]]:
        return list(self._audit)

    # ------------------------------------------------------------ 对外
    def resolve(self, cxo_agent_id: str) -> int:
        """未命中即 422 `agent_mapping_missing`（**不**回落 1、不按名称猜）。"""
        key = str(cxo_agent_id)
        cx_agent_id = self._mapping.get(key)
        if cx_agent_id is None:
            raise ServiceError(
                "agent_mapping_missing",
                f"cxo_agent_id={key!r} 未配置显式 cx agent 映射（空表等于禁止注入）",
                status=422,
                details={"cxo_agent_id": key, "mapping_version": self._version},
            )
        return cx_agent_id

    def replace(self, mapping: Mapping[str, Any] | None) -> str:
        """整体替换映射（禁止逐键热改）；返回新 `mapping_version`。"""
        self._load(mapping or {}, event="changed")
        return self._version

    def snapshot(self) -> dict[str, Any]:
        """映射表快照（能力查询用；不外泄以外的调用方信息）。"""
        return {"mapping_version": self._version, "entries": dict(self._mapping)}

    def _clock(self) -> float:
        return time.time()


# --------------------------------------------------------------------------
# A10 结论缓存
# --------------------------------------------------------------------------
class AttestationCache:
    """A10 结论缓存：key = `candidate_execution_hash`，value 只存摘要（不缓存 payload/全文）。

    命中仍走完整 hash/来源比对（缓存只省"读报告 + 解析"，不省校验）。
    """

    def __init__(self, *, ttl_s: float = DEFAULT_A10_CACHE_TTL_S,
                 clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.time
        self.ttl_s = float(ttl_s)
        self._entries: dict[str, tuple[str, float, dict[str, Any]]] = {}
        self.hits = 0
        self.misses = 0

    def get(self, candidate_execution_hash: str, fingerprint: str, *,
            now: float | None = None) -> dict[str, Any] | None:
        ts = self._clock() if now is None else float(now)
        entry = self._entries.get(candidate_execution_hash)
        if entry is None:
            self.misses += 1
            return None
        stored_fingerprint, checked_at, summary = entry
        if stored_fingerprint != fingerprint or ts > checked_at + self.ttl_s:
            # 来源任一 sha / 模型档 / 引擎变，或超 TTL → 失效（自然 miss）
            self._entries.pop(candidate_execution_hash, None)
            self.misses += 1
            return None
        self.hits += 1
        return dict(summary)

    def put(self, candidate_execution_hash: str, fingerprint: str,
            summary: Mapping[str, Any], *, now: float | None = None) -> None:
        ts = self._clock() if now is None else float(now)
        self._entries[candidate_execution_hash] = (fingerprint, ts, dict(summary))

    def invalidate(self, candidate_execution_hash: str) -> None:
        self._entries.pop(candidate_execution_hash, None)

    def __len__(self) -> int:
        return len(self._entries)


# --------------------------------------------------------------------------
# A10 校验
# --------------------------------------------------------------------------
def attestation_summary(attestation: Mapping[str, Any]) -> dict[str, Any]:
    """`a10Attestation` → 缓存摘要（只留比对需要的字段，§4.3 value 口径）。"""
    coverage = attestation.get("coverage") or {}
    summary = {
        "a10_attestation_id": str(attestation.get("a10_attestation_id") or ""),
        "candidate_execution_hash": str(attestation.get("candidate_execution_hash") or ""),
        "report_sha256": str(attestation.get("report_sha256") or ""),
        "verdict": str(attestation.get("verdict") or ""),
        "a10_status": str(attestation.get("a10_status") or ""),
        "coverage": {
            "mode": coverage.get("mode"),
            "spec_count": coverage.get("spec_count"),
            "probe_count": coverage.get("probe_count"),
            "candidate_ids": list(coverage.get("candidate_ids") or ()),
        },
    }
    for key in ("model_tag", "engine", "dir_registry_sha256", "calib_sha256", "a10_probe_set_sha256"):
        if attestation.get(key) is not None:
            summary[key] = str(attestation[key])
    if not summary["a10_attestation_id"]:
        summary["a10_attestation_id"] = f"a10-{summary['candidate_execution_hash'][:16]}"
    return summary


def verify_attestation(
    payload: Mapping[str, Any],
    attestation: Mapping[str, Any] | None,
    *,
    expected_compat_sha256: str | None = None,
) -> str:
    """从**实际待发 payload** 重算 hash 并与 A10 attestation 逐项比对，返回重算值。

    篡改只可能被 hash 发现（报告文件不变不构成复用理由）。

    Raises:
        ServiceError: `a10_unavailable`（attestation 缺失 / verdict≠pass / 来源缺或不符）；
            `candidate_hash_mismatch`（hash 与报告不一致 = 执行字段被改写）；
            `a10_coverage_mismatch`（`coverage.mode≠exact` 或 `spec_count≠1`）；
            `model_mismatch` / `compat_mismatch`（父码 `model_incompatible`）；
            `motivation_event_invalid`（payload 缺必填字段 / NaN / `write_weight` 长度不符）。
    """
    try:
        recomputed = execution_hash(payload)
    except ContractError as exc:
        raise _contract_to_service_error(exc) from exc

    if attestation is None:
        raise ServiceError(
            "a10_unavailable",
            "缺少 A10 attestation（报告不可读即不得注入）",
            details={"candidate_execution_hash": recomputed},
        )
    reported = str(attestation.get("candidate_execution_hash") or "")
    if reported != recomputed:
        raise ServiceError(
            "candidate_hash_mismatch",
            "重算 candidate_execution_hash 与 A10 报告不一致（执行字段被改写）",
            details={
                "recomputed": recomputed,
                "reported": reported,
                "report_sha256": str(attestation.get("report_sha256") or ""),
            },
        )

    model = dict(payload.get("model") or {})
    if expected_compat_sha256 and str(model.get("compat_sha256") or "") != str(expected_compat_sha256):
        raise ServiceError(
            "compat_mismatch",
            "执行制品 compat_sha256 与服务端合规基准不一致",
            details={"expected": str(expected_compat_sha256), "actual": str(model.get("compat_sha256") or "")},
        )
    if attestation.get("model_tag") is not None and str(attestation["model_tag"]) != str(model.get("tag") or ""):
        raise ServiceError(
            "model_mismatch",
            "A10 报告的 model_tag 与执行制品模型档不一致",
            details={"expected": str(model.get("tag") or ""), "reported": str(attestation["model_tag"])},
        )
    if attestation.get("engine") is not None and str(attestation["engine"]) != str(model.get("engine") or ""):
        raise ServiceError(
            "model_mismatch",
            "A10 报告的 engine 与执行制品引擎不一致",
            details={"expected": str(model.get("engine") or ""), "reported": str(attestation["engine"])},
        )

    verdict = str(attestation.get("verdict") or "")
    a10_status = str(attestation.get("a10_status") or "")
    if verdict != "pass" or a10_status != "passed":
        raise ServiceError(
            "a10_unavailable",
            f"A10 报告结论不可注入（verdict={verdict or '缺失'}, a10_status={a10_status or '缺失'}）",
            details={"candidate_execution_hash": recomputed, "verdict": verdict, "a10_status": a10_status},
        )

    coverage = attestation.get("coverage")
    if not isinstance(coverage, Mapping):
        raise ServiceError(
            "a10_coverage_mismatch",
            "A10 报告缺 coverage，无法证明覆盖范围",
            details={"candidate_execution_hash": recomputed},
        )
    spec_count = coverage.get("spec_count")
    candidate_ids = list(coverage.get("candidate_ids") or ())
    if coverage.get("mode") != "exact" or not _is_int(spec_count) or int(spec_count) != 1:
        raise ServiceError(
            "a10_coverage_mismatch",
            "A10 覆盖范围不精确（首版只允许 mode=exact 且 spec_count=1）",
            details={
                "candidate_execution_hash": recomputed,
                "coverage": {"mode": coverage.get("mode"), "spec_count": spec_count,
                             "probe_count": coverage.get("probe_count")},
            },
        )
    if len(candidate_ids) > 1:
        raise ServiceError(
            "a10_coverage_mismatch",
            "A10 报告的 candidate_ids 多于 1，属包络覆盖不同执行制品",
            details={"candidate_execution_hash": recomputed, "candidate_ids": candidate_ids},
        )

    sources = dict(payload.get("sources") or {})
    source_pairs = (
        ("dir_registry_sha256", "dir_registry_sha256"),
        ("calib_sha256", "calib_sha256"),
        ("a10_probe_set_sha256", "a10_probe_set_sha256"),
    )
    for attestation_key, source_key in source_pairs:
        reported_source = attestation.get(attestation_key)
        if reported_source is None:
            continue
        actual = str(sources.get(source_key) or "")
        if str(reported_source) != actual:
            raise ServiceError(
                "a10_unavailable",
                f"A10 报告来源 {attestation_key} 与执行制品不一致（报告不可复用）",
                details={
                    "field": attestation_key,
                    "expected": str(reported_source),
                    "actual": actual,
                },
            )
    return recomputed


def _contract_to_service_error(exc: ContractError) -> ServiceError:
    """`ContractError` → 服务层错误（保留原码到 `details.code`，不新增错误码）。"""
    if exc.code == "units_exceeded":
        return ServiceError("units_exceeded", exc.message, status=422)
    return ServiceError(
        "motivation_event_invalid",
        exc.message,
        status=422,
        details={"code": exc.code},
    )


# --------------------------------------------------------------------------
# binding 状态机
# --------------------------------------------------------------------------
#: `issuedBinding` 的 9 个裸上下文字段（`bindingCore`）
BINDING_CONTEXT_FIELDS: tuple[str, ...] = (
    "cxo_agent_id",
    "session_id",
    "turn_id",
    "generation_round",
    "steer_request_id",
    "state_version",
    "intent_id",
    "intent_version",
    "engine_slot",
)


@dataclass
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
    status: str = "prepared"
    candidate_id: str = ""
    cx_agent_id: int = 0
    ack: dict[str, Any] | None = None

    def context(self) -> dict[str, Any]:
        """9 字段绑定上下文（`bindingCore`）。"""
        return {name: getattr(self, name) for name in BINDING_CONTEXT_FIELDS}

    def to_public(self) -> dict[str, Any]:
        """`issuedBinding` 线路形态（13 必填 + 可选 ack）。"""
        body: dict[str, Any] = self.context()
        body.update(
            {
                "binding_id": self.binding_id,
                "candidate_execution_hash": self.candidate_execution_hash,
                "a10_attestation_id": self.a10_attestation_id,
                "expires_at": _timestamp(self.expires_at),
                "status": self.status,
            }
        )
        if self.ack is not None:
            body["ack"] = dict(self.ack)
        return body


class BindingStore:
    """binding 记录 + 14 条迁移的**强制方**（判定权在 T7，不在 T9 引擎）。

    五个迁移动词 `select / commit / reject / cancel / sweep` 开头统一调用
    `assert_transition(from, to)`；T9 只承担 `bind_busy / bind_duplicate / late`
    这类引擎侧拒绝，T7 把它转写为 `selected→rejected`（B05）。
    """

    def __init__(self, *, persist: Callable[[str, Mapping[str, Any]], None] | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self._records: dict[str, BindingRecord] = {}
        self._persist = persist
        self._clock = clock or time.time
        self._audit: list[dict[str, Any]] = []

    # ------------------------------------------------------------ 内部
    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else float(now)

    def _write(self, record: BindingRecord, event: str, before: str) -> None:
        """状态落盘钩子；落盘失败一律 `motivation_persist_error`（不得假装已提交）。"""
        row = {
            "ts": round(self._now(None), 3),
            "event": event,
            "binding_id": record.binding_id,
            "steer_request_id": record.steer_request_id,
            "from_status": before,
            "to_status": record.status,
            "engine_slot": record.engine_slot,
            "single_active": record.status in ACTIVE_BINDING_STATUSES,
        }
        self._audit.append(row)
        if self._persist is None:
            return
        try:
            self._persist(event, row)
        except OSError as exc:
            raise ServiceError(
                "motivation_persist_error",
                f"binding 落盘失败: {exc}",
                status=503,
                details={"binding_id": record.binding_id},
            ) from exc

    def _get(self, binding_id: str) -> BindingRecord:
        record = self._records.get(str(binding_id))
        if record is None:
            raise ServiceError(
                "decision_binding_rejected",
                f"binding 不存在: {binding_id}",
                details={"binding_id": str(binding_id), "reason": "binding_not_found"},
            )
        return record

    def assert_transition(self, from_status: str, to_status: str) -> None:
        """逐行强制 14 条 binding 迁移（合法 6 条 / 非法 8 条带专属错误码）。"""
        if (from_status, to_status) in BINDING_TRANSITIONS:
            return
        code = BINDING_ILLEGAL_CODES.get((from_status, to_status), "decision_binding_rejected")
        raise ServiceError(
            code,
            f"非法 binding 迁移 {from_status}→{to_status}",
            status=409,
            details={"from_status": from_status, "to_status": to_status, "reason": "illegal_transition"},
        )

    def _assert_single_active(self, record: BindingRecord) -> None:
        key = (record.cx_agent_id, record.engine_slot)
        for other in self._records.values():
            if other.binding_id == record.binding_id:
                continue
            if (other.cx_agent_id, other.engine_slot) != key:
                continue
            if other.status in ACTIVE_BINDING_STATUSES:
                raise ServiceError(
                    "decision_binding_rejected",
                    f"(cx_agent_id, engine_slot)={key} 已有活动 binding，不排队、不覆盖",
                    status=409,
                    details={
                        "reason": "single_active_violation",
                        "active_binding_id": other.binding_id,
                        "engine_slot": record.engine_slot,
                    },
                )

    def _expire(self, record: BindingRecord, now: float) -> None:
        before = record.status
        record.status = "expired"
        self._write(record, "expire", before)

    # ------------------------------------------------------------ 签发（非迁移动词）
    def issue(self, record: BindingRecord, *, now: float | None = None) -> BindingRecord:
        """签发初始 binding（`status=prepared`），并走一次落盘钩子。"""
        ts = self._now(now)
        if record.status != "prepared":
            raise ServiceError(
                "decision_binding_rejected",
                f"签发态只允许 prepared，实际 {record.status}",
                details={"reason": "issue_status_not_prepared"},
            )
        if record.expires_at <= ts:
            raise ServiceError(
                "intent_expired",
                "binding 签发即过期（expires_at 早于当前时间）",
                details={"binding_id": record.binding_id},
            )
        if record.binding_id in self._records:
            raise ServiceError(
                "decision_binding_rejected",
                f"binding_id 重复签发: {record.binding_id}",
                details={"binding_id": record.binding_id, "reason": "duplicate_binding_id"},
            )
        self._records[record.binding_id] = record
        self._write(record, "issue", "none")
        return record

    def get(self, binding_id: str) -> BindingRecord:
        """按 id 取记录（不存在即 409，不泄露"曾存在"）。"""
        return self._get(binding_id)

    # ------------------------------------------------------------ 五个迁移动词
    def select(self, binding_id: str, *, context: Mapping[str, Any] | None = None,
               now: float | None = None) -> BindingRecord:
        """B01 `prepared→selected`：校验九字段上下文一致 + 未过期 + 单活动锁。"""
        ts = self._now(now)
        record = self._get(binding_id)
        if record.status in ("prepared", "selected") and ts > record.expires_at:
            self._expire(record, ts)
            raise ServiceError(
                "intent_expired",
                f"binding 已过期: {binding_id}",
                details={"binding_id": record.binding_id},
            )
        self.assert_transition(record.status, "selected")
        if context:
            mismatch = sorted(
                name
                for name in BINDING_CONTEXT_FIELDS
                if name in context and context[name] != getattr(record, name)
            )
            if mismatch:
                raise ServiceError(
                    "decision_binding_rejected",
                    f"binding 上下文与预检签发不一致: {mismatch}",
                    details={"binding_id": record.binding_id, "reason": "context_mismatch",
                             "fields": mismatch},
                )
        self._assert_single_active(record)
        before = record.status
        record.status = "selected"
        self._write(record, "select", before)
        return record

    def commit(self, binding_id: str, *, payload: Mapping[str, Any] | None = None,
               now: float | None = None) -> BindingRecord:
        """B04 `selected→committed`：join 前重算 hash（R2）通过才写 committed。

        `payload` 为**即将随 chat 请求下发的那份 payload**（禁止复用 E1 的中间对象）；
        hash 不等 → 记 `selected→rejected`（B05）并抛 `candidate_hash_mismatch`。
        """
        ts = self._now(now)
        record = self._get(binding_id)
        self.assert_transition(record.status, "committed")
        if record.status in ("prepared", "selected") and ts > record.expires_at:
            self._expire(record, ts)
            raise ServiceError(
                "intent_expired",
                f"binding 已过期: {binding_id}",
                details={"binding_id": record.binding_id},
            )
        if payload is not None:
            try:
                recomputed = execution_hash(payload)
            except ContractError as exc:
                self.reject(binding_id, reason=f"r2_{exc.code}", now=ts)
                raise _contract_to_service_error(exc) from exc
            if recomputed != record.candidate_execution_hash:
                self.reject(binding_id, reason="r2_candidate_hash_mismatch", now=ts)
                raise ServiceError(
                    "candidate_hash_mismatch",
                    "join 前重算 hash 与 binding 记录不一致（禁止复用 E1 中间对象）",
                    details={"binding_id": record.binding_id,
                             "recomputed": recomputed,
                             "expected": record.candidate_execution_hash},
                )
        before = record.status
        record.status = "committed"
        self._write(record, "commit", before)
        return record

    def reject(self, binding_id: str, *, reason: str = "engine_rejected",
               now: float | None = None) -> BindingRecord:
        """B05 `selected→rejected`：接收 T9 `BIND_ERR` 或 R2 失败。"""
        record = self._get(binding_id)
        self.assert_transition(record.status, "rejected")
        before = record.status
        record.status = "rejected"
        self._audit_reason(record.binding_id, reason)
        self._write(record, "reject", before)
        return record

    def cancel(self, binding_id: str, *, reason: str = "client_cancel",
               now: float | None = None) -> BindingRecord:
        """B02 `prepared→cancelled`（E6；`compatibility_matrix.md` B02 明文要求）。"""
        record = self._get(binding_id)
        self.assert_transition(record.status, "cancelled")
        before = record.status
        record.status = "cancelled"
        self._audit_reason(record.binding_id, reason)
        self._write(record, "cancel", before)
        return record

    def sweep(self, *, now: float | None = None) -> list[str]:
        """B03/B06 TTL 清扫：`prepared/selected` 过期 → `expired`，返回 id 升序列表。"""
        ts = self._now(now)
        expired: list[str] = []
        for binding_id in sorted(self._records):
            record = self._records[binding_id]
            if record.status in ("prepared", "selected") and ts > record.expires_at:
                self._expire(record, ts)
                expired.append(binding_id)
        return expired

    # ------------------------------------------------------------ 只读
    @property
    def audit(self) -> list[dict[str, Any]]:
        return list(self._audit)

    def __len__(self) -> int:
        return len(self._records)

    def _audit_reason(self, binding_id: str, reason: str) -> None:
        self._audit.append({"ts": round(self._now(None), 3), "event": "reason",
                            "binding_id": binding_id, "reason": reason})


# --------------------------------------------------------------------------
# 双轨判定（旧轨逐字段不变；新轨不读取任何客户端 request_id）
# --------------------------------------------------------------------------
@dataclass(frozen=True)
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
    """判据只有一条：请求体是否携带顶层 `binding_id`。

    - 无 `binding_id` → 旧轨：不读取 `steer.request_id`、不解析 agent（保持 `agent_id=1` 分支在旧代码里）；
    - 有 `binding_id` → 新轨：`steer_request_id` 只作查表键，未命中即 409 `request_id_not_issued`。
    """
    binding_id = body.get("binding_id")
    if binding_id in (None, ""):
        return TrackDecision(
            track="legacy",
            request_id=None,
            cx_agent_id=None,
            binding_id=None,
            reason="legacy_request_id_from_runtime",
        )
    steer_request_id = body.get("steer_request_id")
    if steer_request_id is None:
        raise ServiceError(
            "request_id_not_issued",
            "新轨请求缺 steer_request_id，无法兑换 binding",
            details={"binding_id": str(binding_id)},
        )
    record = allocator.lookup(int(steer_request_id), now=now)
    if str(binding_id) not in record.binding_ids:
        raise ServiceError(
            "request_id_not_issued",
            f"binding_id={binding_id} 不属于 steer_request_id={steer_request_id}",
            details={"binding_id": str(binding_id), "steer_request_id": record.steer_request_id},
        )
    return TrackDecision(
        track="bound",
        request_id=record.steer_request_id,
        cx_agent_id=agents.resolve(record.cxo_agent_id),
        binding_id=str(binding_id),
        reason="issued_binding",
    )


# --------------------------------------------------------------------------
# 预检服务（E1）
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class EvaluatedCandidate:
    """通过 A10 的可注入候选（候选 ↔ binding 一一对应的来源）。"""

    candidate: Candidate
    artifact: ExecutionArtifact
    candidate_execution_hash: str
    attestation: dict[str, Any]


class PrecheckService:
    """E1 `/v1/affect/precheck` 的纯服务实现（不启动 HTTP、不驱动引擎）。

    `prepare` 全程在 t0 之前：编译候选 → 算 execution hash → 逐候选 A10 校验 →
    签发 `status=prepared` 的 issuedBinding（`bindings` 与 `candidates` 一一对应）。
    """

    def __init__(
        self,
        *,
        allocator: RequestIdAllocator,
        agents: AgentMapper,
        compiler: Callable[[Candidate], ExecutionArtifact],
        attestations: Mapping[str, Mapping[str, Any]]
        | Callable[[Mapping[str, Any]], Mapping[str, Any] | None],
        store: BindingStore | None = None,
        a10_cache: AttestationCache | None = None,
        mapping_config: Mapping[str, Any] | None = None,
        config: Mapping[str, Any] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.allocator = allocator
        self.agents = agents
        self.compiler = compiler
        self.attestations = attestations
        #: 注意：`BindingStore` / `AttestationCache` 实现了 `__len__`，空实例为 falsy，
        #: 因此只能用 `is None` 判定，不能用 `or` 兜底（否则注入的空 store 会被替换掉）。
        self.store = store if store is not None else BindingStore(clock=clock)
        self.a10_cache = (
            a10_cache if a10_cache is not None else AttestationCache(clock=clock)
        )
        self.mapping_config = dict(mapping_config or {})
        self.config = dict(config or {})
        self._clock = clock or time.time
        #: 最近一次映射结果（审计用：H1/H2 的 gain_scaled / unavailable 只在此可见）
        self.last_selection: SelectionResult | None = None
        #: 旋钮变化率账本：`(cxo_agent_id, engine_slot) → (上次接受的 intensity, 时间戳)`
        self._knob_ledger: dict[tuple[str, int], tuple[float, float]] = {}
        #: 旋钮审计行（内存态，不落盘；字段见 :meth:`PrecheckService._audit_knob`）
        self._knob_audit: list[dict[str, Any]] = []

    # ------------------------------------------------------------ 参数
    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else float(now)

    @property
    def intent_ttl_s(self) -> float:
        return float(self.config.get("intent_ttl_s", DEFAULT_INTENT_TTL_S))

    @property
    def compat_sha256(self) -> str | None:
        value = self.config.get("compat_sha256")
        return str(value) if value else None

    @property
    def knob_audit(self) -> list[dict[str, Any]]:
        """旋钮审计行副本（`knob / c / c_max / gamma / config_version / trace_id` + 结果）。"""
        return [dict(row) for row in self._knob_audit]

    # ------------------------------------------------------------ E1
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
        """预检：返回 `precheckResponse`（`{precheck, bindings[]}`）。

        全过滤（有候选但 `a10_status` 全非 `passed`）时抛 409 服务错误，
        **不构造** `precheckResponse`（被过滤清单走 `details.filtered_candidates[]`）。

        `knob`（spec「注入强度旋钮」）：在预检**之前**确定，缩放执行制品的 `alpha_abs`
        （`× knob^γ`）后再重算 hash 与 A10 校验（A10 按实际值绑定）。
        `knob=None` = 未启用旋钮（保留既有逐字节行为）；`0` / `zeroed` = 不注入；
        `mode=shadow` = 只写影子报告、不出站（零候选 + 零 binding）。旋钮被拒
        （越界 / 超上限 / 变化过快）一律 422 并先落审计行。

        Raises:
            ServiceError: `request_id_not_issued`（请求体自带 `steer_request_id`）、
                `agent_mapping_missing`、`intent_expired`、`intent_state_version_stale`、
                `motivation_event_invalid`（含旋钮被拒，原码在 `details.code`）、
                `units_exceeded`、`candidate_hash_mismatch`、`a10_unavailable`、
                `a10_coverage_mismatch`、`model_mismatch`、`compat_mismatch`、
                `unsupported_model_for_affect`、`motivation_persist_error`。
        """
        ts = self._now(now)
        meta = self._validate_intent(intent, state_version, ts)
        #: 旋钮必须在 precheck 前确定：被拒即 422（不签发 request id、不编译候选）
        knob_info = self._resolve_knob(knob, meta, ts)
        cx_agent_id = self.agents.resolve(meta["cxo_agent_id"])
        selection = self._select(episode, needs)
        self.last_selection = selection
        #: 0 档 / observe / off / shadow 一律不出站（shadow 仍产出影子报告）
        injecting = knob_info is None or bool(knob_info["inject"])
        #: `c=0`（0 档 / 归零）连编译都不做：理性档不得因编译失败而 422
        skip_compile = knob_info is not None and float(knob_info["c"]) <= 0.0
        shadow_rows: list[dict[str, Any]] = []

        evaluated: list[EvaluatedCandidate] = []
        filtered: list[dict[str, Any]] = []
        for candidate in (() if skip_compile else selection.candidates):
            artifact = self._compile(candidate)
            if knob_info is not None:
                artifact = self._apply_knob(artifact, knob_info)
            recomputed = self._recompute(artifact)
            if not injecting:
                # shadow / observe / off / 0 档：只写影子报告，不出站（零 binding）
                shadow_rows.append(
                    {
                        "candidate_id": candidate.candidate_id,
                        "candidate_execution_hash": recomputed,
                        "c": knob_info["c"],
                        "alpha_scale": knob_info["alpha_scale"],
                        "mode": knob_info["mode"],
                        "direction_ids": [direction.dir_id for direction in candidate.directions],
                    }
                )
                continue
            try:
                summary = self._attest(artifact, recomputed, ts)
            except ServiceError as exc:
                filtered.append(
                    {
                        "candidate_id": candidate.candidate_id,
                        "error_code": exc.code,
                        "coverage": _coverage_of(exc),
                        "unavailable": list(candidate.unavailable),
                    }
                )
                continue
            evaluated.append(
                EvaluatedCandidate(
                    candidate=candidate,
                    artifact=artifact,
                    candidate_execution_hash=recomputed,
                    attestation=summary,
                )
            )

        if injecting and selection.candidates and not evaluated:
            first = filtered[0]["error_code"] if filtered else "a10_unavailable"
            raise ServiceError(
                first,
                "全部候选均未通过 A10 校验，本次预检不签发任何 binding",
                details={
                    "filtered_candidates": filtered,
                    "unavailable": list(selection.unavailable),
                    "chat_continues_null": True,
                },
            )

        expires_at = self._expires_at(meta, ts)
        steer_request_id = self.allocator.next_request_id()
        bindings: list[dict[str, Any]] = []
        candidates_out: list[dict[str, Any]] = []
        for item in evaluated:
            binding_id = f"bind-{steer_request_id}-{item.candidate.candidate_id}"
            record = BindingRecord(
                binding_id=binding_id,
                cxo_agent_id=meta["cxo_agent_id"],
                session_id=meta["session_id"],
                turn_id=meta["turn_id"],
                generation_round=meta["generation_round"],
                steer_request_id=steer_request_id,
                state_version=meta["state_version"],
                intent_id=meta["intent_id"],
                intent_version=meta["intent_version"],
                engine_slot=meta["engine_slot"],
                candidate_execution_hash=item.candidate_execution_hash,
                a10_attestation_id=str(item.attestation["a10_attestation_id"]),
                expires_at=expires_at,
                candidate_id=item.candidate.candidate_id,
                cx_agent_id=cx_agent_id,
            )
            self.store.issue(record, now=ts)
            bindings.append(record.to_public())
            candidates_out.append(
                {
                    "candidate_id": item.candidate.candidate_id,
                    "candidate_execution_hash": item.candidate_execution_hash,
                    "a10_status": "passed",
                    "direction_ids": [direction.dir_id for direction in item.candidate.directions],
                }
            )

        self.allocator.register(
            IssuedRecord(
                steer_request_id=steer_request_id,
                trace_id=meta["trace_id"],
                cxo_agent_id=meta["cxo_agent_id"],
                cx_agent_id=cx_agent_id,
                session_id=meta["session_id"],
                turn_id=meta["turn_id"],
                generation_round=meta["generation_round"],
                intent_id=meta["intent_id"],
                intent_version=meta["intent_version"],
                state_version=meta["state_version"],
                engine_slot=meta["engine_slot"],
                expires_at=expires_at,
                candidate_hashes=tuple(item.candidate_execution_hash for item in evaluated),
                binding_ids=tuple(binding["binding_id"] for binding in bindings),
            )
        )
        self._audit_knob(
            meta,
            knob_info,
            ts=ts,
            steer_request_id=steer_request_id,
            candidates=candidates_out,
            shadow_report=shadow_rows,
            inject=injecting,
        )
        return {
            "precheck": {
                "steer_request_id": steer_request_id,
                "candidates": candidates_out,
                "expires_at": _timestamp(expires_at),
            },
            "bindings": bindings,
        }

    # ------------------------------------------------------------ 旋钮
    def _knob_config(self) -> dict[str, Any]:
        """旋钮策略：:data:`DEFAULT_KNOB_POLICY` + `config["knob"]` 覆盖。"""
        cfg = dict(DEFAULT_KNOB_POLICY)
        override = self.config.get("knob")
        if isinstance(override, Mapping):
            cfg.update(dict(override))
        return cfg

    def _resolve_knob(
        self,
        knob: float | int | Mapping[str, Any] | None,
        meta: Mapping[str, Any],
        ts: float,
    ) -> dict[str, Any] | None:
        """在 precheck 前确定旋钮（`None` = 未启用，保留既有行为）。

        变化率以 `(cxo_agent_id, engine_slot)` 为账本键逐轮累计；**只拦上调**
        （降档与归零是安全方向，不得被变化率拦住）。被拒时先落审计行再抛 422。
        """
        if knob is None:
            return None
        cfg = self._knob_config()
        limit = float(cfg.get("max_delta_per_min", DEFAULT_KNOB_POLICY["max_delta_per_min"]))
        key = (str(meta.get("cxo_agent_id") or ""), int(meta.get("engine_slot") or 0))
        last = self._knob_ledger.get(key)
        requested: Any = None
        try:
            data = _knob_mapping(knob)
            requested = data.get("emotion_intensity", data.get("intensity", data.get("knob")))
            zeroed = bool(data.get("zeroed", False))
            in_range = (
                isinstance(requested, (int, float))
                and not isinstance(requested, bool)
                and 0.0 <= float(requested) <= 1.0
            )
            if last is not None and in_range and not zeroed:
                previous, previous_ts = last
                elapsed = max(0.0, ts - previous_ts)
                allowed = limit * elapsed / 60.0
                delta = float(requested) - float(previous)
                if delta > allowed + 1e-12:
                    raise affect_decision.KnobRejection(
                        "knob_rate_limited",
                        f"旋钮上调 {delta:.4f} 超过 {elapsed:.1f}s 内允许的 {allowed:.4f}"
                        f"（max_delta_per_min={limit}）",
                        details={
                            "previous": previous,
                            "requested": float(requested),
                            "allowed": allowed,
                            "elapsed_s": elapsed,
                        },
                    )
            info = affect_decision.resolve_knob(
                data,
                layer=data.get("layer"),
                config=cfg,
                trace_id=str(meta.get("trace_id") or ""),
            )
        except affect_decision.KnobRejection as exc:
            self._audit_knob(meta, None, ts=ts, rejected=exc, requested=requested)
            raise ServiceError(
                "motivation_event_invalid",
                f"旋钮被拒: {exc}",
                status=422,
                details={"code": exc.code, **dict(exc.details)},
            ) from exc
        intensity = float(info["emotion_intensity"])
        info["alpha_scale"] = 0.0 if float(info["c"]) <= 0.0 else intensity ** float(info["gamma"])
        self._knob_ledger[key] = (intensity, ts)
        return info

    @staticmethod
    def _apply_knob(
        artifact: ExecutionArtifact, knob_info: Mapping[str, Any]
    ) -> ExecutionArtifact:
        """把旋钮强度写进执行制品的 α 字段（`alpha_abs × knob^γ`）。

        只改 `steer.units[].alpha_abs`（强度/α 字段），不动 gate / 方向；payload 深拷贝，
        不改调用方持有的制品。hash 由调用方按**实际值**重算（A10 按实际值绑定）。
        """
        scale = float(knob_info.get("alpha_scale") or 0.0)
        if scale == 1.0:
            return artifact
        payload = copy.deepcopy(dict(artifact.payload))
        steer = payload.get("steer")
        if isinstance(steer, dict):
            units = steer.get("units")
            if isinstance(units, list):
                for unit in units:
                    if not isinstance(unit, dict):
                        continue
                    alpha = unit.get("alpha_abs")
                    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
                        continue
                    unit["alpha_abs"] = float(alpha) * scale
        return ExecutionArtifact(payload=payload, candidate_execution_hash="")

    def _audit_knob(
        self,
        meta: Mapping[str, Any],
        info: Mapping[str, Any] | None,
        *,
        ts: float,
        rejected: affect_decision.KnobRejection | None = None,
        requested: Any = None,
        steer_request_id: int | None = None,
        candidates: list[dict[str, Any]] | tuple[Any, ...] = (),
        shadow_report: list[dict[str, Any]] | tuple[Any, ...] = (),
        inject: bool | None = None,
    ) -> None:
        """旋钮审计行（内存态）：最小字段集 + 结果与拒绝原因，不含原文/原图/张量。"""
        row: dict[str, Any] = {
            "ts": round(float(ts), 3),
            "event": "knob",
            "trace_id": str(meta.get("trace_id") or ""),
            "cxo_agent_id": meta.get("cxo_agent_id"),
            "engine_slot": meta.get("engine_slot"),
            "steer_request_id": steer_request_id,
            "knob": requested if info is None else info.get("emotion_intensity"),
            "c": None if info is None else info.get("c"),
            "c_max": None if info is None else info.get("c_max_effective"),
            "gamma": None if info is None else info.get("gamma"),
            "config_version": None if info is None else info.get("config_version"),
            "mode": None if info is None else info.get("mode"),
            "shadow": None if info is None else info.get("shadow"),
            "zeroed": None if info is None else info.get("zeroed"),
            "rate_limit_applied": None if info is None else info.get("rate_limit_applied"),
            "inject": bool(inject) if info is not None else False,
            "rejected": rejected is not None,
            "error_code": None if rejected is None else rejected.code,
            "candidates": [dict(item) for item in candidates],
            "shadow_report": [dict(item) for item in shadow_report],
        }
        if rejected is not None and info is None:
            # 被拒时记录触发阈值所需的配置口径（`c` 未产生，不伪造 0）
            cfg = self._knob_config()
            row["c_max"] = cfg.get("c_max")
            row["gamma"] = cfg.get("gamma")
            row["config_version"] = str(
                cfg.get("config_version")
                or f"{affect_decision.KNOB_VERSION}+{affect_decision.DECISION_VERSION}"
            )
        self._knob_audit.append(row)

    # ------------------------------------------------------------ 内部
    def _validate_intent(self, intent: Mapping[str, Any], state_version: int,
                         ts: float) -> dict[str, Any]:
        if not isinstance(intent, Mapping):
            raise ServiceError("motivation_event_invalid", "intent 必须是对象", status=422)
        if "steer_request_id" in intent:
            raise ServiceError(
                "request_id_not_issued",
                "预检请求体不得自带 steer_request_id（request id 只能由服务端签发）",
                details={"field": "steer_request_id"},
            )
        forbidden = _forbidden_fields(intent)
        if forbidden:
            raise ServiceError(
                "motivation_event_invalid",
                f"intent 携带客户端不得下发的系数字段: {forbidden}",
                status=422,
                details={"forbidden_fields": forbidden},
            )
        for key in ("intent_id", "cxo_agent_id"):
            if not isinstance(intent.get(key), str) or not intent.get(key):
                raise ServiceError(
                    "motivation_event_invalid",
                    f"intent 缺少必填字段 {key}",
                    status=422,
                    details={"field": key},
                )
        intent_version = intent.get("intent_version")
        if not _is_int(intent_version) or int(intent_version) < 1:
            raise ServiceError(
                "motivation_event_invalid",
                f"intent.intent_version 必须是 ≥1 的整数，实际 {intent_version!r}",
                status=422,
                details={"field": "intent_version"},
            )
        if not _is_int(state_version) or int(state_version) < 0:
            raise ServiceError(
                "motivation_event_invalid",
                f"state_version 必须是非负整数，实际 {state_version!r}",
                status=422,
                details={"field": "state_version"},
            )
        declared = intent.get("state_version", state_version)
        if not _is_int(declared):
            raise ServiceError(
                "motivation_event_invalid",
                f"intent.state_version 必须是整数，实际 {declared!r}",
                status=422,
                details={"field": "state_version"},
            )
        if int(declared) < int(state_version):
            raise ServiceError(
                "intent_state_version_stale",
                f"intent.state_version={declared} 落后于当前 {state_version}，须重新仲裁",
                details={"intent_state_version": int(declared), "state_version": int(state_version)},
            )
        if int(declared) > int(state_version):
            raise ServiceError(
                "motivation_event_invalid",
                f"intent.state_version={declared} 超前当前 {state_version}",
                status=422,
                details={"field": "state_version"},
            )
        ttl_s = intent.get("ttl_s")
        if ttl_s is not None:
            if isinstance(ttl_s, bool) or not isinstance(ttl_s, (int, float)) or float(ttl_s) <= 0:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"intent.ttl_s 必须为正数，实际 {ttl_s!r}",
                    status=422,
                    details={"field": "ttl_s"},
                )
            if float(ttl_s) > MAX_INTENT_TTL_S:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"intent.ttl_s={ttl_s} 超过上限 {MAX_INTENT_TTL_S}",
                    status=422,
                    details={"field": "ttl_s"},
                )
        expires_ts = None
        if intent.get("expires_at") is not None:
            expires_ts = _parse_timestamp(str(intent["expires_at"]))
            if expires_ts <= ts:
                raise ServiceError(
                    "intent_expired",
                    f"intent 已过期（expires_at={intent['expires_at']}）",
                    details={"intent_id": str(intent["intent_id"])},
                )
            if expires_ts > ts + MAX_INTENT_TTL_S:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"intent.expires_at 超过 ttl 上限 {MAX_INTENT_TTL_S}s（T7 运行期收紧）",
                    status=422,
                    details={"field": "expires_at"},
                )
        generation_round = intent.get("generation_round", 1)
        if not _is_int(generation_round) or int(generation_round) < 1:
            raise ServiceError(
                "motivation_event_invalid",
                f"generation_round 必须是 ≥1 的整数，实际 {generation_round!r}",
                status=422,
                details={"field": "generation_round"},
            )
        engine_slot = intent.get("engine_slot", 0)
        if not _is_int(engine_slot) or int(engine_slot) < 0:
            raise ServiceError(
                "motivation_event_invalid",
                f"engine_slot 必须是非负整数，实际 {engine_slot!r}",
                status=422,
                details={"field": "engine_slot"},
            )
        return {
            "intent_id": str(intent["intent_id"]),
            "intent_version": int(intent_version),
            "cxo_agent_id": str(intent["cxo_agent_id"]),
            "state_version": int(state_version),
            "session_id": str(intent.get("session_id") or f"session-{intent['intent_id']}"),
            "turn_id": str(intent.get("turn_id") or f"turn-{intent['intent_id']}-{intent_version}"),
            "generation_round": int(generation_round),
            "engine_slot": int(engine_slot),
            "trace_id": str(intent.get("trace_id") or uuid.uuid4().hex),
            "expires_at": expires_ts,
        }

    def _expires_at(self, meta: Mapping[str, Any], ts: float) -> float:
        candidates = [ts + self.intent_ttl_s]
        if meta.get("expires_at") is not None:
            candidates.append(float(meta["expires_at"]))
        return min(candidates)

    def _select(self, episode: Mapping[str, Any],
                needs: Mapping[str, Any] | None) -> SelectionResult:
        try:
            selection = select_directions(episode, needs, self.mapping_config)
        except ContractError as exc:
            raise _contract_to_service_error(exc) from exc
        rejected = selection.rejected_code
        if rejected is None or rejected in INTERNAL_REASONS:
            # 内部原因只进 unavailable / details，不得作 error_code 输出（§6.2）
            return selection
        raise ServiceError(
            rejected,
            f"预检不可用: {rejected}",
            status=409,
            details={"unavailable": list(selection.unavailable)},
        )

    def _compile(self, candidate: Candidate) -> ExecutionArtifact:
        try:
            artifact = self.compiler(candidate)
        except ServiceError:
            # 合同错误码逐码状态优先：ServiceError 是 ContractError 子类，
            # 不得被下方改写成 422 motivation_event_invalid（如 a10_unavailable 保持 409）
            raise
        except ContractError as exc:
            raise _contract_to_service_error(exc) from exc
        if not isinstance(artifact, ExecutionArtifact):
            artifact = ExecutionArtifact(
                payload=dict(artifact), candidate_execution_hash=""
            )
        return artifact

    @staticmethod
    def _recompute(artifact: ExecutionArtifact) -> str:
        """R1：从实际待发 payload 重算 hash（不信任任何缓存的 hash 字段）。"""
        try:
            return execution_hash(artifact.payload)
        except ContractError as exc:
            raise _contract_to_service_error(exc) from exc

    def _attestation_of(self, payload: Mapping[str, Any],
                        recomputed: str) -> Mapping[str, Any] | None:
        if callable(self.attestations):
            return self.attestations(payload)
        return dict(self.attestations).get(recomputed)

    def _attest(self, artifact: ExecutionArtifact, recomputed: str,
                ts: float) -> dict[str, Any]:
        fingerprint = source_fingerprint(artifact.payload)
        summary = self.a10_cache.get(recomputed, fingerprint, now=ts)
        if summary is None:
            attestation = self._attestation_of(artifact.payload, recomputed)
            if attestation is None:
                raise ServiceError(
                    "a10_unavailable",
                    "缺少 A10 attestation（报告不可读即不得注入）",
                    details={"candidate_execution_hash": recomputed},
                )
            summary = attestation_summary(attestation)
            self.a10_cache.put(recomputed, fingerprint, summary, now=ts)
        try:
            verify_attestation(
                artifact.payload, summary, expected_compat_sha256=self.compat_sha256
            )
        except ServiceError:
            self.a10_cache.invalidate(recomputed)
            raise
        return summary


def _forbidden_fields(intent: Mapping[str, Any]) -> list[str]:
    """客户端不得下发的系数/标定字段（含 direction_selection.directions 内）。"""
    offenders: set[str] = set()
    selection = intent.get("direction_selection")
    if isinstance(selection, Mapping):
        for direction in selection.get("directions") or ():
            if not isinstance(direction, Mapping):
                continue
            for name in FORBIDDEN_INTENT_FIELDS:
                if name in direction:
                    offenders.add(f"direction_selection.directions[].{name}")
    for name in FORBIDDEN_INTENT_FIELDS:
        if name in intent:
            offenders.add(name)
    return sorted(offenders)


def _knob_mapping(knob: float | int | Mapping[str, Any]) -> dict[str, Any]:
    """把旋钮入参归一为映射（`Mapping` 浅拷贝；数值 → `emotion_intensity`；布尔即拒）。"""
    if isinstance(knob, Mapping):
        return dict(knob)
    if isinstance(knob, bool):
        raise affect_decision.KnobRejection("knob_out_of_range", "knob 不得为布尔值")
    if isinstance(knob, (int, float)):
        return {"emotion_intensity": float(knob)}
    raise affect_decision.KnobRejection(
        "knob_out_of_range", f"knob 类型不受支持: {type(knob).__name__}"
    )


def _coverage_of(error: ServiceError) -> dict[str, Any]:
    details = error.details or {}
    coverage = details.get("coverage")
    return dict(coverage) if isinstance(coverage, Mapping) else {}


# --------------------------------------------------------------------------
# 留存载体与 TTL（T15：请求缓存 / 视觉张量 ref / 研究导出 ref）
# --------------------------------------------------------------------------
#: FR-13 留存矩阵：短期判定/主模型请求缓存最多 300s。
DEFAULT_REQUEST_CACHE_TTL_S = 300.0

#: FR-13：完整视觉隐状态默认不落盘；授权后最长 24h。
DEFAULT_VISUAL_LATENT_TTL_S = 24 * 3600.0

#: 可删除在线数据的载体类别（与 FR-13 的删除要求逐行对应）。
RETENTION_KINDS: tuple[str, ...] = ("request_cache", "visual_latent", "research_ref")


@dataclass
class RetentionPolicy:
    """留存策略（默认最小：完整张量不落盘、请求缓存 ≤300s、导出由清单管理）。"""

    request_cache_ttl_s: float = DEFAULT_REQUEST_CACHE_TTL_S
    visual_latent_ttl_s: float = DEFAULT_VISUAL_LATENT_TTL_S
    visual_latent_enabled: bool = False

    def __post_init__(self) -> None:
        """TTL 上限写死：请求缓存不得超 300s、视觉隐状态不得超 24h（超出即拒，不就近截断）。"""
        for name, value, ceiling in (
            ("request_cache_ttl_s", self.request_cache_ttl_s, DEFAULT_REQUEST_CACHE_TTL_S),
            ("visual_latent_ttl_s", self.visual_latent_ttl_s, DEFAULT_VISUAL_LATENT_TTL_S),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ServiceError(
                    "motivation_event_invalid", f"{name} 必须为数值，实际 {value!r}",
                    status=422, details={"field": name},
                )
            if not 0 < float(value) <= ceiling:
                raise ServiceError(
                    "motivation_event_invalid",
                    f"{name}={value} 超出 (0, {ceiling}]",
                    status=422,
                    details={"field": name, "ceiling_s": ceiling},
                )


@dataclass
class RetainedItem:
    """一条可删除在线数据（删除后清空 payload，但保留 ref/epoch 以支撑回执与幂等）。"""

    kind: str
    ref: str
    stored_at: float
    expires_at: float | None = None
    request_id: str | None = None
    trace_id: str | None = None
    export_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    deleted: bool = False
    deletion_epoch: int = 0

    def readable(self, now: float) -> bool:
        """未删除且未过期才可读（已删行不得因过期/重投而复活）。"""
        if self.deleted:
            return False
        return self.expires_at is None or now < self.expires_at


class RetentionStore:
    """CX-S 侧可删除在线数据的唯一内存载体（TTL 由注入时钟判定）。

    三类载体与 FR-13 三行删除要求一一对应：``request_cache``（按 trace/request 清除）、
    ``visual_latent``（按 ref/request/trace 删除）、``research_ref``（按 export_id 删除）。
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        policy: RetentionPolicy | None = None,
    ) -> None:
        self._clock = clock or time.time
        self.policy = policy or RetentionPolicy()
        self._items: dict[str, RetainedItem] = {}
        self._exports: dict[str, list[str]] = {}
        self.deleted_total = 0

    def _now(self, now: float | None) -> float:
        """统一时间源（测试可注入 ``now`` 覆盖）。"""
        return self._clock() if now is None else float(now)

    # ---------------------------------------------------------------- 写入
    def put(
        self,
        kind: str,
        *,
        ref: str | None = None,
        request_id: str | None = None,
        trace_id: str | None = None,
        export_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        ttl_s: float | None = None,
        now: float | None = None,
    ) -> str:
        """登记一条留存数据，返回其 ref（重复 ref 覆盖旧值，不新增行）。

        Raises:
            ServiceError: 未知载体 422；``visual_latent`` 未授权 403（默认不落盘）。
        """
        if kind not in RETENTION_KINDS:
            raise ServiceError(
                "motivation_event_invalid",
                f"未知留存载体 {kind!r}，可选 {list(RETENTION_KINDS)}",
                status=422,
                details={"field": "kind", "kind": kind},
            )
        if kind == "visual_latent" and not self.policy.visual_latent_enabled:
            # FR-13：完整张量默认不落盘；未授权即拒绝写入，不得静默丢弃后声称已留存
            raise ServiceError(
                "privacy_authorization_required",
                "visual_latent_retention 未授权，完整视觉隐状态不得落盘",
                status=403,
                details={"kind": kind, "consent_key": "visual_latent_retention"},
            )
        stamp = self._now(now)
        if ttl_s is None:
            ttl_s = (
                self.policy.request_cache_ttl_s if kind == "request_cache"
                else self.policy.visual_latent_ttl_s if kind == "visual_latent"
                else None
            )
        item_ref = str(ref or f"{kind}-{uuid.uuid4().hex[:16]}")
        self._items[item_ref] = RetainedItem(
            kind=kind,
            ref=item_ref,
            stored_at=stamp,
            expires_at=(stamp + float(ttl_s)) if ttl_s else None,
            request_id=request_id,
            trace_id=trace_id,
            export_id=export_id,
            payload=dict(payload or {}),
        )
        if export_id:
            manifest = self._exports.setdefault(str(export_id), [])
            if item_ref not in manifest:
                manifest.append(item_ref)
        return item_ref

    # ---------------------------------------------------------------- 读取
    def get(self, ref: str, *, now: float | None = None) -> RetainedItem | None:
        """按 ref 取可读行（已删/过期/未知一律 None）。"""
        item = self._items.get(str(ref))
        if item is None or not item.readable(self._now(now)):
            return None
        return item

    def read(self, ref: str, *, now: float | None = None) -> dict[str, Any] | None:
        """读取内容（旧 ref 在删除后必须返回 None，供 AC-10 旧 ref 校验）。"""
        item = self.get(ref, now=now)
        return None if item is None else dict(item.payload)

    def readable(self, ref: str, *, now: float | None = None) -> bool:
        """该 ref 当前是否仍可读。"""
        return self.get(ref, now=now) is not None

    def export_manifest(self, export_id: str) -> list[str]:
        """导出清单（按 export_id 列出成员 ref；删除后清单本身保留以便重放核对）。"""
        return list(self._exports.get(str(export_id), ()))

    def counts(self) -> dict[str, int]:
        """未删除（含过期未清）的逐类计数。"""
        body = {kind: 0 for kind in RETENTION_KINDS}
        for item in self._items.values():
            if not item.deleted:
                body[item.kind] = body.get(item.kind, 0) + 1
        return body

    # ---------------------------------------------------------------- 删除与清理
    def delete(
        self,
        *,
        epoch: int,
        trace_id: str | None = None,
        request_ids: tuple[str, ...] | list[str] = (),
        refs: tuple[str, ...] | list[str] = (),
        export_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, int]:
        """按 trace / request / ref / export 选择集就地删除，返回逐类计数。

        选择集为空 ⇒ 不命中任何行（``total=0``）：不得用"没找到"冒充"已删除"，
        调用方（:meth:`DeletionStore.execute`）据此决定回执状态。
        """
        wanted_refs = {str(item) for item in refs}
        wanted_requests = {str(item) for item in request_ids}
        stamp = self._now(now)
        counts = {kind: 0 for kind in RETENTION_KINDS}
        already = 0
        for item in self._items.values():
            matched = (
                (trace_id is not None and item.trace_id == str(trace_id))
                or (item.ref in wanted_refs)
                or (item.request_id is not None and item.request_id in wanted_requests)
                or (export_id is not None and item.export_id == str(export_id))
            )
            if not matched:
                continue
            if item.deleted:
                already += 1
                continue
            item.payload.clear()
            item.deleted = True
            item.deletion_epoch = int(epoch)
            counts[item.kind] = counts.get(item.kind, 0) + 1
            self.deleted_total += 1
        del stamp  # 删除不依赖时钟：过期行同样必须置删（否则过期即"消失"无法回执）
        counts["total"] = sum(counts.get(kind, 0) for kind in RETENTION_KINDS)
        counts["already_deleted"] = already
        return counts

    def sweep(self, *, now: float | None = None) -> int:
        """TTL 清理：物理移除已删除或已过期的行，返回移除条数。"""
        stamp = self._now(now)
        expired = [
            ref for ref, item in self._items.items()
            if item.deleted or (item.expires_at is not None and stamp >= item.expires_at)
        ]
        for ref in expired:
            self._items.pop(ref, None)
        return len(expired)


# --------------------------------------------------------------------------
# 删除作业（E5：14 条迁移 + 真实删除执行 + 回执聚合）
# --------------------------------------------------------------------------
@dataclass
class DeletionReceipt:
    """`deletionReceipt` 线路形态（主 schema 8 必填 + 可选计数）。"""

    deletion_id: str
    status: str = "accepted"
    cxo_delete_ok: bool = False
    cx_s_delete_ok: bool = False
    all_old_refs_unreadable: bool = False
    failures: tuple[str, ...] = ()
    next_retry_at: str | None = None
    deletion_epoch: int = 1
    cxo_deleted: int = 0
    cx_s_deleted: int = 0

    def to_public(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "deletion_id": self.deletion_id,
            "status": self.status,
            "cxo_delete_ok": self.cxo_delete_ok,
            "cx_s_delete_ok": self.cx_s_delete_ok,
            "all_old_refs_unreadable": self.all_old_refs_unreadable,
            "deletion_epoch": self.deletion_epoch,
            "failures": list(self.failures),
            "next_retry_at": self.next_retry_at,
        }
        if self.cxo_deleted:
            body["cxo_deleted"] = self.cxo_deleted
        if self.cx_s_deleted:
            body["cx_s_deleted"] = self.cx_s_deleted
        return body


class DeletionStore:
    """删除回执 store：14 条迁移 + R3/R5 不变式 + 真实删除执行与 TTL 清理。

    执行链固定为 ``submit``（accepted）→ ``start``/``execute``（propagating）→
    ``finish|fail``：``deleted`` 只能由 :meth:`execute` 在两仓均删净且旧 ref 不可读时进入。
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        retention: RetentionStore | None = None,
        retry_interval_s: float = 5.0,
    ) -> None:
        self._clock = clock or time.time
        self._receipts: dict[str, DeletionReceipt] = {}
        self._requests: dict[str, dict[str, Any]] = {}
        self.retention = retention if retention is not None else RetentionStore(clock=self._clock)
        self.retry_interval_s = float(retry_interval_s)
        self.deletion_epoch = 0

    def _now(self, now: float | None) -> float:
        return self._clock() if now is None else float(now)

    def assert_transition(self, from_status: str, to_status: str) -> None:
        """逐行强制 deletionReceipt 14 条迁移（合法 8 / 非法 6）。"""
        if (from_status, to_status) in DELETION_TRANSITIONS:
            return
        code = DELETION_ILLEGAL_CODES.get((from_status, to_status), "deletion_failed")
        raise ServiceError(
            code,
            f"非法 deletion 回执迁移 {from_status}→{to_status}",
            status=409 if code == "deletion_in_progress" else 503,
            details={"from_status": from_status, "to_status": to_status},
        )

    def submit(self, deletion_id: str, *, authorized: bool,
               now: float | None = None, scope: str = "agent",
               target_id: str | None = None, trace_id: str | None = None,
               request_ids: tuple[str, ...] | list[str] = (),
               refs: tuple[str, ...] | list[str] = (),
               include_history: bool = False) -> DeletionReceipt:
        """D02 / R5：未授权 403；同 `deletion_id` 重复提交 409 且不改写回执。

        Args:
            deletion_id: CX-O 分配的删除作业 id（同一 id 重复提交只能轮询）。
            authorized: 授权范围是否非空（空授权一律 403，不得以重试绕过）。
            scope / target_id: 删除作用域与作用目标（``export`` 时 target_id 为 export_id）。
            trace_id / request_ids / refs: 删除选择集（按 trace / request / ref 定位在线数据）。
            include_history: 是否包含历史副本（研究导出清单用）。
        """
        del include_history
        if not authorized:
            raise ServiceError(
                "privacy_authorization_required",
                "删除作业缺少授权范围，禁止以重试绕过",
                status=403,
                details={"deletion_id": str(deletion_id)},
            )
        if scope not in DELETION_SCOPES:
            raise ServiceError(
                "motivation_event_invalid",
                f"非法删除作用域 {scope!r}，可选 {list(DELETION_SCOPES)}",
                status=422,
                details={"field": "scope", "scope": scope},
            )
        existing = self._receipts.get(str(deletion_id))
        if existing is not None:
            raise ServiceError(
                "deletion_in_progress",
                f"deletion_id={deletion_id} 已在执行（status={existing.status}），只能轮询",
                status=409,
                details={"deletion_id": existing.deletion_id,
                         "status": existing.status,
                         "deletion_epoch": existing.deletion_epoch},
            )
        self.deletion_epoch += 1
        receipt = DeletionReceipt(
            deletion_id=str(deletion_id), status="accepted",
            deletion_epoch=self.deletion_epoch,
        )
        self._receipts[receipt.deletion_id] = receipt
        self._requests[receipt.deletion_id] = {
            "scope": str(scope),
            "target_id": target_id,
            "trace_id": trace_id,
            "request_ids": tuple(str(item) for item in request_ids),
            "refs": tuple(str(item) for item in refs),
            "submitted_at": self._now(now),
        }
        return receipt

    def get(self, deletion_id: str) -> DeletionReceipt:
        receipt = self._receipts.get(str(deletion_id))
        if receipt is None:
            raise ServiceError(
                "deletion_failed",
                f"deletion_id={deletion_id} 不存在对应回执",
                status=503,
                details={"deletion_id": str(deletion_id), "reason": "receipt_missing"},
            )
        return receipt

    def start(self, deletion_id: str, *, now: float | None = None) -> DeletionReceipt:
        """D01 `accepted→propagating`（先置 propagating 再发对端）。"""
        del now
        receipt = self.get(deletion_id)
        self.assert_transition(receipt.status, "propagating")
        receipt.status = "propagating"
        return receipt

    def finish(self, deletion_id: str, *, cx_s_delete_ok: bool,
               all_old_refs_unreadable: bool, cx_s_deleted: int = 0) -> DeletionReceipt:
        """D03 `propagating→deleted`：唯一进入 deleted 的路径（两侧 ok + 旧 ref 全不可读）。"""
        receipt = self.get(deletion_id)
        if not (cx_s_delete_ok and all_old_refs_unreadable):
            raise ServiceError(
                "deletion_failed",
                "删除未完成（一侧失败或旧 ref 仍可读），不得宣称 deleted",
                status=503,
                details={"deletion_id": receipt.deletion_id, "cx_s_delete_ok": cx_s_delete_ok,
                         "all_old_refs_unreadable": all_old_refs_unreadable},
            )
        self.assert_transition(receipt.status, "deleted")
        receipt.status = "deleted"
        receipt.cx_s_delete_ok = True
        receipt.all_old_refs_unreadable = True
        receipt.cx_s_deleted = int(cx_s_deleted)
        receipt.failures = ()
        receipt.next_retry_at = None
        return receipt

    def fail(self, deletion_id: str, *, failures: list[str],
             retry_at: str | None = None) -> DeletionReceipt:
        """D04/D05 `propagating→failed|pending_retry`，随后 503（D06 只增 `deletion_epoch`）。"""
        receipt = self.get(deletion_id)
        target = "pending_retry" if retry_at else "failed"
        self.assert_transition(receipt.status, target)
        receipt.status = target
        receipt.failures = tuple(str(item) for item in failures)
        receipt.next_retry_at = retry_at
        raise ServiceError(
            "deletion_failed",
            "删除作业失败，按 deletion_id 轮询（不得宣称 deleted）",
            status=503,
            details={
                "deletion_id": receipt.deletion_id,
                "status": receipt.status,
                "failures": list(receipt.failures),
                "next_retry_at": receipt.next_retry_at,
            },
        )

    # ------------------------------------------------------------ 真实删除执行
    def execute(
        self,
        deletion_id: str,
        *,
        cxo_delete_ok: bool = True,
        now: float | None = None,
    ) -> DeletionReceipt:
        """按提交时的选择集执行真实删除并推进回执（幂等：终态直接返回旧回执）。

        顺序固定：``accepted|pending_retry → propagating`` → 按 trace/request/ref/export
        就地删除 → 校验旧 ref 不可读 → ``finish``（deleted）或 ``fail``（passed 重试时间）。

        Args:
            cxo_delete_ok: 对端（CX-O）是否已删净。冻结 schema 的 `deleted` 要求
                `cxo_delete_ok=true` **且** `cx_s_delete_ok=true`，故对端未确认时只能退到
                `pending_retry`（503），不得宣称 `deleted`。缺省 `True` 保留同进程替身口径。

        Raises:
            ServiceError: 删除失败（503 ``deletion_failed``）或旧 ref 仍可读（不得宣称 deleted）。
        """
        receipt = self.get(deletion_id)
        if receipt.status == "deleted":
            # R5：终态不得改写，重复执行只回放旧回执
            return receipt
        if receipt.status in ("accepted", "pending_retry"):
            self.start(deletion_id, now=now)
        receipt.cxo_delete_ok = bool(cxo_delete_ok)

        request = self._requests.get(receipt.deletion_id) or {}
        scope = str(request.get("scope") or "agent")
        target_id = request.get("target_id")
        refs = tuple(request.get("refs") or ())
        counts = self.retention.delete(
            epoch=receipt.deletion_epoch,
            trace_id=request.get("trace_id"),
            request_ids=tuple(request.get("request_ids") or ()),
            refs=refs,
            export_id=(str(target_id) if scope == "export" and target_id else None),
            now=now,
        )
        readable = [ref for ref in refs if self.retention.readable(ref, now=now)]
        if readable:
            failure = f"cx_s_old_refs_readable:{readable[0]}"
            self.fail(
                deletion_id,
                failures=[failure],
                retry_at=_timestamp(self._now(now) + self.retry_interval_s),
            )
        if not receipt.cxo_delete_ok:
            # 对端未确认删净 → D05：pending_retry + 503（`deleted` 需要两侧 ok，不可抢跑）
            self.fail(
                deletion_id,
                failures=["cxo_delete_ok_false"],
                retry_at=_timestamp(self._now(now) + self.retry_interval_s),
            )
        return self.finish(
            deletion_id,
            cx_s_delete_ok=True,
            all_old_refs_unreadable=True,
            cx_s_deleted=int(counts.get("total", 0)),
        )

    def sweep(self, *, now: float | None = None) -> dict[str, int]:
        """TTL 清理（短期请求缓存 ≤300s / 视觉隐状态 ≤24h / 已删除行物理移除）。"""
        removed = self.retention.sweep(now=now)
        return {"removed": int(removed), **self.retention.counts()}

    def retention_snapshot(self) -> dict[str, Any]:
        """留存载体计数（审计用：不含原文/原图/完整张量）。"""
        return {"counts": self.retention.counts(),
                "deleted_total": self.retention.deleted_total,
                "visual_latent_enabled": self.retention.policy.visual_latent_enabled}


# --------------------------------------------------------------------------
# 能力查询（E4；字段集见 t7 §8-未决 2，未冻结）
# --------------------------------------------------------------------------
def capabilities(
    *,
    model_tag: str = "qwen3.6-35b-a3b",
    engine: str = "strata_q36",
    n_streams: int = 1,
    weights_sha256: str | None = None,
    bind_ack: bool = False,
    agent_mapping: AgentMapper | None = None,
    a10: Mapping[str, Any] | None = None,
    join_budget_ms: int = DEFAULT_JOIN_BUDGET_MS,
) -> dict[str, Any]:
    """能力协商快照：q36/q4、视觉、tap、decision、vLLM=planned。

    `bind_ack=false` 时 `ac14_proven` 必须为 false（`t9` §5 红线 5：
    `bind_ack` 缺失不得声称 AC-14 通过）。字段集尚未冻结（`t7` §8-2），
    本实现按 FR-15 最小集给出，改字段须先冻结契约。
    """
    supported = str(model_tag) in AFFECT_SUPPORTED_MODEL_TAGS
    streams = int(n_streams)
    return {
        "schema_version": SCHEMA_VERSION,
        "model": {
            "tag": str(model_tag),
            "engine": str(engine),
            "n_streams": streams,
            "weights_sha256": str(weights_sha256) if weights_sha256 else None,
        },
        "affect": {
            "text_steer": bool(supported),
            #: q36 = 单流方向集；q4 = 四流（write_weight 长度 4，A10 只覆盖 stream 0）
            "q36": bool(supported and streams == 1),
            "q4": bool(supported and streams == 4),
            "a10_only_covers_stream0": bool(streams > 1),
        },
        "visual": {
            "supported": True,
            "calibration_required": True,
            "max_single_weight": 0.2,
            "max_total_weight": 0.3,
        },
        "tap": {
            "supported": True,
            "unsupported_code": "visual_tap_unsupported",
        },
        "decision": {
            "join_budget_ms": int(join_budget_ms),
            "bind_ack": bool(bind_ack),
            "ac14_proven": bool(bind_ack),
            "engine_slot": 0,
        },
        "vllm": {"status": "planned"},
        "a10": dict(a10 or {"status": "unknown"}),
        "agent_mapping": (
            agent_mapping.snapshot() if agent_mapping is not None
            else {"mapping_version": "", "entries": {}}
        ),
        "unsupported_model_for_affect": (None if supported else "unsupported_model_for_affect"),
    }


# --------------------------------------------------------------------------
# 端点服务装配（E1–E6 + 判定）
# --------------------------------------------------------------------------
class AffectServices:
    """affect 端点的服务装配（E1–E6 + 判定 + 类 JEV/appraisal；HTTP 层只做鉴权/协议转换/错误信封）。

    判定权全部留在下层：`precheck` / `bindings` / `deletions` / `affect_decision`。
    本类只把"端点语义"收敛为可单测的方法，不读 HTTP、不读写全局状态。
    """

    def __init__(
        self,
        *,
        precheck: PrecheckService,
        bindings: BindingStore,
        deletions: DeletionStore,
        allocator: RequestIdAllocator,
        agents: AgentMapper,
        capabilities_config: Mapping[str, Any] | None = None,
        decision_config: Mapping[str, Any] | None = None,
        catalog_path: str | Path | None = None,
        jev_judge: Any = None,
        jev_bank_path: str | Path | None = None,
        jev_tolerance: float | None = None,
    ) -> None:
        self.precheck = precheck
        self.bindings = bindings
        self.deletions = deletions
        self.allocator = allocator
        self.agents = agents
        self.capabilities_config = dict(capabilities_config or {})
        self.decision_config = dict(decision_config or {})
        self.catalog_path = catalog_path
        self.jev_bank_path = jev_bank_path
        self.jev_judge = (
            jev_judge if jev_judge is not None else jev.RuleJevJudge(tolerance=jev_tolerance)
        )
        #: 目录惰性装载（首次判定才读盘；失败原因只留在本进程内存）
        self._catalog: affect_decision.EmotionCatalog | None = None
        self._catalog_error = ""
        self._jev_bank: jev.QuestionBank | None = None

    # ------------------------------------------------- E7 类 JEV / appraisal
    def _load_jev_bank(self) -> jev.QuestionBank:
        if self._jev_bank is None:
            self._jev_bank = jev.load_question_bank(self.jev_bank_path)
        return self._jev_bank

    @staticmethod
    def _raise_jev(exc: jev.JevError) -> None:
        raise ServiceError(
            exc.code, exc.message, status=exc.status, details=exc.details
        ) from exc

    async def jev(
        self,
        question: Mapping[str, Any],
        observation_text: str,
        *,
        vision_handle: str | None = None,
    ) -> dict[str, Any]:
        """类 JEV 单题判定：`jevQuestion` + 观测文本 → `jevResult`（不读 vision 内容）。"""
        if not isinstance(observation_text, str) or not observation_text.strip():
            raise ServiceError(
                "motivation_event_invalid",
                "observation_text 必须为非空字符串",
                status=422,
                details={"field": "observation_text"},
            )
        try:
            bank = self._load_jev_bank()
            built = jev.build_jev_question(
                question, observation_text, prompt_contracts=bank.prompt_contracts
            )
            return await self.jev_judge.decide(built, vision_handle=vision_handle)
        except jev.JevError as exc:
            self._raise_jev(exc)

    async def appraise(
        self,
        observation_text: str,
        *,
        include_decision: bool = False,
        state: Mapping[str, Any] | None = None,
        knob: float | int | Mapping[str, Any] | None = None,
        context: Mapping[str, Any] | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """24 题库类 JEV 编排 → 受限 appraisal + projection +（可选）decision。"""
        if not isinstance(observation_text, str) or not observation_text.strip():
            raise ServiceError(
                "motivation_event_invalid",
                "observation_text 必须为非空字符串",
                status=422,
                details={"field": "observation_text"},
            )
        try:
            bank = self._load_jev_bank()
            result = jev.appraise(
                observation_text,
                judge=self.jev_judge,
                bank=bank,
                tolerance=self.jev_judge.tolerance,
            )
        except jev.JevError as exc:
            self._raise_jev(exc)
        if include_decision and result.get("appraisal") is not None:
            episode = jev.appraisal_to_episode(result["appraisal"])
            result["decision"] = self.decide(
                state, episode, knob, context=context, config=config
            )
        return result

    # ------------------------------------------------------------ E1 precheck
    def prepare(
        self,
        intent: Mapping[str, Any],
        episode: Mapping[str, Any],
        state_version: int,
        *,
        needs: Mapping[str, Any] | None = None,
        knob: float | int | Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """E1：签发 request id + binding，返回 `precheckResponse`（形状由 T7 冻结）。"""
        return self.precheck.prepare(
            intent, episode, state_version, needs=needs, knob=knob
        )

    # ------------------------------------------------------------ E2 bind
    def bind(
        self,
        binding_id: str,
        steer_request_id: int,
        *,
        context: Mapping[str, Any] | None = None,
        payload: Mapping[str, Any] | None = None,
        candidate_execution_hash: str | None = None,
        ack: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """E2：`prepared → selected → committed`，并把该 request id 标记为已消费。

        Raises:
            ServiceError: `request_id_not_issued`（id 未签发或 binding 不属于该 id）、
                `intent_expired`、`decision_binding_rejected`（重放 / 单活动冲突 /
                上下文不一致 / 非法迁移）、`candidate_hash_mismatch`（R2 重算不等）。
        """
        record = self.allocator.lookup(int(steer_request_id))
        if str(binding_id) not in record.binding_ids:
            raise ServiceError(
                "request_id_not_issued",
                f"binding_id={binding_id} 不属于 steer_request_id={steer_request_id}",
                details={
                    "binding_id": str(binding_id),
                    "steer_request_id": record.steer_request_id,
                },
            )
        binding = self.bindings.get(binding_id)
        if candidate_execution_hash is not None and str(candidate_execution_hash) != str(
            binding.candidate_execution_hash
        ):
            raise ServiceError(
                "candidate_hash_mismatch",
                "bind 提交的 candidate_execution_hash 与签发记录不一致",
                details={
                    "binding_id": binding.binding_id,
                    "expected": binding.candidate_execution_hash,
                    "submitted": str(candidate_execution_hash),
                },
            )
        # 先消费再迁移：失败也 burn 掉该 id（fail-closed，禁止重放）
        self.allocator.consume(int(steer_request_id))
        self.bindings.select(binding_id, context=context)
        committed = self.bindings.commit(binding_id, payload=payload)
        if ack is not None:
            committed.ack = dict(ack)
        return committed.to_public()

    # ------------------------------------------------------------ E3 ack
    def ack(self, steer_request_id: int, *, binding_id: str | None = None) -> dict[str, Any]:
        """E3：只读查询（指定 `binding_id` → `issuedBinding`；否则状态摘要 + 全部 binding）。"""
        record = self.allocator.lookup(int(steer_request_id))
        if binding_id not in (None, ""):
            if str(binding_id) not in record.binding_ids:
                raise ServiceError(
                    "request_id_not_issued",
                    f"binding_id={binding_id} 不属于 steer_request_id={steer_request_id}",
                    details={
                        "binding_id": str(binding_id),
                        "steer_request_id": record.steer_request_id,
                    },
                )
            return self.bindings.get(str(binding_id)).to_public()
        return {
            "steer_request_id": record.steer_request_id,
            "trace_id": record.trace_id,
            "cxo_agent_id": record.cxo_agent_id,
            "cx_agent_id": record.cx_agent_id,
            "expires_at": _timestamp(record.expires_at),
            "consumed": bool(record.consumed),
            "bindings": [
                self.bindings.get(item).to_public() for item in record.binding_ids
            ],
        }

    # ------------------------------------------------------------ E4 capabilities
    def capabilities(self) -> dict[str, Any]:
        """E4：能力协商快照（`bind_ack=false` 时 `ac14_proven` 必为 false）。"""
        return capabilities(agent_mapping=self.agents, **self.capabilities_config)

    # ------------------------------------------------------------ E5 delete
    def delete(
        self,
        deletion_id: str,
        *,
        authorized: bool,
        cxo_delete_ok: bool = False,
        scope: str = "agent",
        target_id: str | None = None,
        trace_id: str | None = None,
        request_ids: tuple[str, ...] | list[str] = (),
        refs: tuple[str, ...] | list[str] = (),
        include_history: bool = False,
    ) -> dict[str, Any]:
        """E5：提交并立即执行删除作业，返回 `deletionReceipt` 线路形态。

        `cxo_delete_ok` 是对端（CX-O）已删净的确认：冻结 schema 的 `deleted` 要求两侧
        都为 true，缺省 `False` 即 fail-closed（只能得到 `pending_retry` + 503）。

        Raises:
            ServiceError: `privacy_authorization_required`（403）、`deletion_in_progress`
                （409，同 id 重复提交）、`motivation_event_invalid`（422，非法 scope）、
                `deletion_failed`（503，删不净 / 旧 ref 仍可读 / 对端未确认）。
        """
        self.deletions.submit(
            deletion_id,
            authorized=authorized,
            scope=scope,
            target_id=target_id,
            trace_id=trace_id,
            request_ids=request_ids,
            refs=refs,
            include_history=include_history,
        )
        return self.deletions.execute(deletion_id, cxo_delete_ok=cxo_delete_ok).to_public()

    # ------------------------------------------------------------ 判定
    def decide(
        self,
        state: Mapping[str, Any] | None,
        episode: Mapping[str, Any] | None,
        knob: float | int | Mapping[str, Any] | None = None,
        *,
        context: Mapping[str, Any] | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """判定端点：`state/episode/knob` → `Decision`（纯函数，见 `affect_decision.decide`）。

        Raises:
            ServiceError: `motivation_event_invalid`（422，旋钮/配置被拒；原内部码在
                `details.code`）、`cx_s_unavailable`（503，目录不可读）。
        """
        merged = dict(self.decision_config)
        if isinstance(config, Mapping):
            merged.update(dict(config))
        try:
            return affect_decision.decide(
                state,
                episode,
                knob,
                catalog=self._load_catalog(),
                context=context,
                config=merged or None,
            )
        except affect_decision.KnobRejection as exc:
            raise ServiceError(
                "motivation_event_invalid",
                f"判定被拒: {exc}",
                status=422,
                details={"code": exc.code, **dict(exc.details)},
            ) from exc

    def _load_catalog(self) -> affect_decision.EmotionCatalog:
        """惰性装载情绪方向目录（失败即 `cx_s_unavailable`，不伪造内置表）。"""
        if self._catalog is not None:
            return self._catalog
        if self._catalog_error:
            raise ServiceError(
                "cx_s_unavailable",
                f"情绪方向目录不可用: {self._catalog_error}",
                status=503,
                details={"reason": "catalog_unavailable"},
            )
        try:
            self._catalog = affect_decision.load_catalog(self.catalog_path)
        except (OSError, affect_decision.KnobRejection) as exc:
            self._catalog_error = str(exc)
            raise ServiceError(
                "cx_s_unavailable",
                f"情绪方向目录不可用: {exc}",
                status=503,
                details={"reason": "catalog_unavailable"},
            ) from exc
        return self._catalog


def _unavailable_compiler(_candidate: Any) -> ExecutionArtifact:
    """未装配候选编译器时的占位：不得伪造制品（预检按 `a10_unavailable` 拒绝）。"""
    raise ServiceError(
        "a10_unavailable",
        "服务未装配候选编译器（A10 执行制品不可生成）",
        details={"reason": "affect_compiler_unavailable"},
    )


def _allocator_from(
    cfg: Mapping[str, Any], clock: Callable[[], float] | None
) -> RequestIdAllocator:
    """按配置装配 request id 分配器（显式 epoch 文件优先，其次显式代次，最后进程内 1）。"""
    epoch_path = cfg.get("precheck_epoch_path")
    if epoch_path:
        return RequestIdAllocator(epoch_path=epoch_path, clock=clock)
    epoch = cfg.get("precheck_epoch")
    return RequestIdAllocator(
        epoch=int(epoch) if epoch is not None else DEFAULT_PRECHECK_EPOCH, clock=clock
    )


def _retention_policy(cfg: Mapping[str, Any]) -> RetentionPolicy:
    """留存策略：只吃显式配置项，缺省沿用 :class:`RetentionPolicy` 的最小值。"""
    policy = cfg.get("retention")
    if not isinstance(policy, Mapping):
        return RetentionPolicy()
    return RetentionPolicy(
        request_cache_ttl_s=float(
            policy.get("request_cache_ttl_s", DEFAULT_REQUEST_CACHE_TTL_S)
        ),
        visual_latent_ttl_s=float(
            policy.get("visual_latent_ttl_s", DEFAULT_VISUAL_LATENT_TTL_S)
        ),
        visual_latent_enabled=bool(policy.get("visual_latent_enabled", False)),
    )


def build_services(
    *,
    config: Mapping[str, Any] | None = None,
    model_tag: str = "qwen3.6-35b-a3b",
    engine: str = "strata_q36",
    n_streams: int = 1,
    weights_sha256: str | None = None,
    bind_ack: bool = False,
    jev_bank_path: str | Path | None = None,
    jev_tolerance: float | None = None,
    clock: Callable[[], float] | None = None,
) -> AffectServices:
    """按配置装配六个端点的服务（缺编译器 / A10 报告时预检 fail-closed）。

    Args:
        config: `service.yaml` 的 `affect` 段（或同名 mapping）；识别键：
            `compiler`（callable）/ `attestations`（mapping 或 callable）/
            `cx_agent_mapping` / `agent_mapping_audit_path` / `mapping_config` /
            `precheck_epoch_path`（优先）/ `precheck_epoch` / `intent_ttl_s` /
            `compat_sha256` / `knob_policy` / `a10_cache_ttl_s` / `retention` /
            `catalog_path` / `decision_config` / `join_budget_ms`。
        model_tag / engine / n_streams / weights_sha256 / bind_ack: 能力查询回显项。
        clock: 注入时钟（测试用；缺省 `time.time`）。
    """
    cfg = dict(config or {})
    allocator = _allocator_from(cfg, clock)
    agents = AgentMapper(
        cfg.get("cx_agent_mapping") or {},
        audit_path=cfg.get("agent_mapping_audit_path"),
    )
    store = BindingStore(clock=clock)
    deletions = DeletionStore(
        clock=clock,
        retention=RetentionStore(clock=clock, policy=_retention_policy(cfg)),
    )
    compiler = cfg.get("compiler")
    precheck = PrecheckService(
        allocator=allocator,
        agents=agents,
        compiler=compiler if callable(compiler) else _unavailable_compiler,
        attestations=cfg.get("attestations") or {},
        store=store,
        a10_cache=AttestationCache(
            ttl_s=float(cfg.get("a10_cache_ttl_s", DEFAULT_A10_CACHE_TTL_S)), clock=clock
        ),
        mapping_config=cfg.get("mapping_config") or {},
        config={
            "intent_ttl_s": float(cfg.get("intent_ttl_s", DEFAULT_INTENT_TTL_S)),
            "compat_sha256": cfg.get("compat_sha256"),
            "knob": dict(cfg.get("knob_policy") or {}),
        },
        clock=clock,
    )
    capability_config = {
        "model_tag": str(model_tag),
        "engine": str(engine),
        "n_streams": int(n_streams),
        "weights_sha256": weights_sha256,
        "bind_ack": bool(bind_ack),
        "join_budget_ms": int(cfg.get("join_budget_ms", DEFAULT_JOIN_BUDGET_MS)),
        "a10": cfg.get("a10"),
    }
    return AffectServices(
        precheck=precheck,
        bindings=store,
        deletions=deletions,
        allocator=allocator,
        agents=agents,
        capabilities_config=capability_config,
        decision_config=cfg.get("decision_config") or {},
        catalog_path=cfg.get("catalog_path"),
        jev_bank_path=cfg.get("jev_bank_path", jev_bank_path),
        jev_tolerance=jev_tolerance,
    )


__all__ = [
    "ACTIVE_BINDING_STATUSES",
    "AFFECT_SUPPORTED_MODEL_TAGS",
    "BINDING_ILLEGAL_CODES",
    "BINDING_STATUSES",
    "BINDING_TRANSITIONS",
    "DEFAULT_A10_CACHE_TTL_S",
    "DEFAULT_INTENT_TTL_S",
    "DEFAULT_JOIN_BUDGET_MS",
    "DEFAULT_PRECHECK_EPOCH",
    "DEFAULT_KNOB_POLICY",
    "DEFAULT_REQUEST_CACHE_TTL_S",
    "DEFAULT_VISUAL_LATENT_TTL_S",
    "DELETION_ILLEGAL_CODES",
    "DELETION_SCOPES",
    "DELETION_TRANSITIONS",
    "FORBIDDEN_INTENT_FIELDS",
    "INTERNAL_REASONS",
    "MAX_INTENT_TTL_S",
    "PARENT_CODE_BY_CODE",
    "REQUEST_ID_STRIDE",
    "RETENTION_KINDS",
    "RETRY_BY_CODE",
    "SCHEMA_VERSION",
    "TERMINAL_BINDING_STATUSES",
    "AffectServices",
    "AgentMapper",
    "AttestationCache",
    "BindingRecord",
    "BindingStore",
    "DeletionReceipt",
    "DeletionStore",
    "EvaluatedCandidate",
    "IssuedRecord",
    "PrecheckService",
    "RequestIdAllocator",
    "RetainedItem",
    "RetentionPolicy",
    "RetentionStore",
    "ServiceError",
    "TrackDecision",
    "attestation_summary",
    "build_services",
    "capabilities",
    "resolve_track",
    "source_fingerprint",
    "verify_attestation",
]
