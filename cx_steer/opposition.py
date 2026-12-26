"""AC-18 单卡线对立方向抑制与零向量守卫（方向向量空间的共享语义）。

口径（只读来源）：
- `.trae/specs/expand-emotion-directions-171/spec.md`「对立方向抑制与符号约定」/ AC-18：
  `v_eff = normalize(v_pos − λ·v_opp)`，λ 默认 0.3，注入与 A10 均按 `v_eff`；
  `‖v‖₂ < 1e-6` 必须拒绝并记 `direction_degenerate`；`c ≥ 0`，禁止用负 c 冒充对立。
- `.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md` §1.5（单卡线口径）。
- `data/generated/emotion171/opposition_pairs.json`：pairs / lambda_default / zero_guard。

约束（写死）：
- 纯函数：不写盘、不读全局状态、不 import `cx_serve` / `cx_calib`；
- **默认不启用**：只有调用方显式传入 config 时才计算 `v_eff`；λ=0 或未配置时保持原向量；
- 零向量校验始终针对显式传入的方向向量执行（拒绝，不静默注入）；
- 不实现 Qwen4 `δ` 限幅 / `w_s ∈ [0.2, 1.8]`（属 Qwen4 线，AC-11 本轮不实现）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .errors import ContractError

#: 仓库根（AGENTS.md §三-1：禁止相对路径与 `..` 逃逸）
ROOT = Path(__file__).resolve().parents[1]

#: 对立对配置文件默认路径（只读输入）
DEFAULT_OPPOSITION_PATH = ROOT / "data" / "generated" / "emotion171" / "opposition_pairs.json"

#: 缺省 λ（与 opposition_pairs.json 的 `lambda_default` 同口径）
DEFAULT_LAMBDA = 0.3

#: 零向量阈值（与 opposition_pairs.json 的 `zero_guard.min_norm` 同口径）
DEFAULT_MIN_NORM = 1e-6

#: 内部原因词（与 spec AC-18 同口径；不进 public 冻结 38 码表）
DEGENERATE_REASON = "direction_degenerate"

#: 数值比较容差
_TIE_EPS = 1e-12

_F32 = np.float32


def normalize_opposition_config(
    doc: Mapping[str, Any] | None,
    *,
    enabled: bool = True,
    source: str = "",
) -> dict[str, Any]:
    """把 `opposition_pairs.json` 或调用方配置归一为只读配置字典。

    Raises:
        ContractError: 配置不是对象 / λ 或阈值非法 / pair 缺少字段。
    """
    if doc is None:
        return {
            "enabled": False,
            "version": "",
            "lambda_default": DEFAULT_LAMBDA,
            "pairs": [],
            "min_norm": DEFAULT_MIN_NORM,
            "degenerate_code": DEGENERATE_REASON,
            "source": str(source),
        }
    if isinstance(doc, bool) or not isinstance(doc, Mapping):
        raise ContractError("opposition 配置必须是对象", status=422, code="opposition_config_invalid")
    state = doc.get("enabled", enabled)
    if not isinstance(state, bool):
        raise ContractError(
            f"opposition.enabled 必须是布尔值，实际 {state!r}",
            status=422,
            code="opposition_config_invalid",
        )
    lam_default = _finite_nonneg(doc.get("lambda_default", DEFAULT_LAMBDA), "lambda_default")
    zero_guard = doc.get("zero_guard")
    if zero_guard is not None and not isinstance(zero_guard, Mapping):
        raise ContractError(
            "opposition.zero_guard 必须是对象", status=422, code="opposition_config_invalid"
        )
    guard = dict(zero_guard or {})
    min_norm = _finite_nonneg(
        doc.get("min_norm", guard.get("min_norm", DEFAULT_MIN_NORM)), "min_norm"
    )
    if min_norm <= 0.0:
        raise ContractError(
            f"opposition.min_norm 必须大于 0，实际 {min_norm!r}",
            status=422,
            code="opposition_config_invalid",
        )
    code = str(doc.get("degenerate_code") or guard.get("code") or DEGENERATE_REASON)
    if not code:
        raise ContractError(
            "opposition.zero_guard.code 必须是非空字符串",
            status=422,
            code="opposition_config_invalid",
        )

    raw_pairs = doc.get("pairs") or ()
    if isinstance(raw_pairs, (str, bytes)) or not isinstance(raw_pairs, Sequence):
        raise ContractError(
            "opposition.pairs 必须是数组", status=422, code="opposition_config_invalid"
        )
    pairs: list[dict[str, Any]] = []
    for index, item in enumerate(raw_pairs):
        where = f"pairs[{index}]"
        if isinstance(item, Mapping):
            pos = item.get("pos")
            neg = item.get("neg")
            lam_raw = item.get("lambda", lam_default)
        elif isinstance(item, (list, tuple)) and len(item) == 3:
            pos, neg, lam_raw = item
        else:
            raise ContractError(
                f"{where} 必须是 {{pos, neg, lambda}} 对象", status=422,
                code="opposition_config_invalid",
            )
        if not isinstance(pos, str) or not pos or not isinstance(neg, str) or not neg:
            raise ContractError(
                f"{where} 缺少非空字符串 pos/neg", status=422, code="opposition_config_invalid"
            )
        if pos == neg:
            raise ContractError(
                f"{where} 的 pos 与 neg 相同（{pos!r}）", status=422,
                code="opposition_config_invalid",
            )
        lam = _finite_nonneg(lam_raw, f"{where}.lambda")
        pairs.append({"pos": pos, "neg": neg, "lambda": lam})
    return {
        "enabled": bool(state),
        "version": str(doc.get("version") or ""),
        "lambda_default": lam_default,
        "pairs": pairs,
        "min_norm": min_norm,
        "degenerate_code": code,
        "source": str(source or doc.get("source") or ""),
    }


def load_opposition_config(
    path: str | Path | None = None, *, enabled: bool = True
) -> dict[str, Any]:
    """装载对立对配置（缺省 `data/generated/emotion171/opposition_pairs.json`，只读）。"""
    target = Path(path) if path is not None else DEFAULT_OPPOSITION_PATH
    if not target.is_file():
        raise ContractError(
            f"对立对配置不存在: {target}", status=422, code="opposition_config_missing"
        )
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(
            f"对立对配置不可解析: {target}: {exc}",
            status=422,
            code="opposition_config_invalid",
        ) from exc
    return normalize_opposition_config(doc, enabled=enabled, source=str(target))


def effective_vector(
    dir_id: str,
    vector: Sequence[float] | Any,
    vectors: Mapping[str, Any] | None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """计算单方向的有效单位向量 `v_eff = normalize(v_pos − Σ λ·v_opp)`。

    - `config is None` 或 `enabled=false` 或 λ=0 / 无配对：保持原向量（不重新归一化），
      但仍执行零向量守卫（`‖v‖₂ < min_norm` → `direction_degenerate`）；
    - 选中方向是 pair 的 `neg` 侧时对称处理：抑制其 `pos` 对方；
    - 同一方向命中多对（如 `calm` 同时对上 `afraid` / `angry`）时按 pairs 顺序累加。

    Returns:
        `{dir_id, v_eff, changed, lambda_applied, opp_ids, norm_pos, norm_raw,
        cosine_vs_pos, audit}`；`audit` 全部为非空、非 None 的 JSON 安全值。

    Raises:
        ContractError: `direction_degenerate`（原向量或 `v_eff` 退化）/ `direction_vector_missing`
            （配对对方缺向量）/ `direction_vector_invalid`（非一维 / 非有限 / 维度不等）。
    """
    cfg = normalize_opposition_config(config)
    arr = _as_vector(vector, f"direction {dir_id!r}")
    norm_pos = float(np.linalg.norm(arr))
    min_norm = float(cfg["min_norm"])
    code = str(cfg["degenerate_code"])
    if not math.isfinite(norm_pos) or norm_pos < min_norm:
        raise _degenerate_error(dir_id, norm_pos, min_norm, code)

    pairs = _pairs_for(str(dir_id), cfg["pairs"])
    active = [(opp, float(lam)) for opp, lam in pairs if float(lam) > 0.0]
    if not cfg["enabled"] or not active:
        row = {
            "dir_id": str(dir_id),
            "changed": False,
            "opp_ids": [],
            "lambda_total": 0.0,
            "norm_pos": norm_pos,
            "norm_raw": norm_pos,
            "cosine_vs_pos": 1.0,
            "v_eff_sha256": vector_sha256(arr.tolist()),
        }
        return {
            "dir_id": str(dir_id),
            "v_eff": [float(x) for x in arr],
            "changed": False,
            "lambda_applied": 0.0,
            "opp_ids": [],
            "norm_pos": norm_pos,
            "norm_raw": norm_pos,
            "cosine_vs_pos": 1.0,
            "audit": row,
        }

    source = vectors if isinstance(vectors, Mapping) else {}
    acc = arr.astype(np.float64)
    opp_ids: list[str] = []
    lambda_total = 0.0
    for opp_id, lam in active:
        if opp_id not in source:
            raise ContractError(
                f"方向 {dir_id!r} 的对立方向 {opp_id!r} 缺少向量（拒绝静默跳过抑制）",
                status=422,
                code="direction_vector_missing",
            )
        opp = _as_vector(source[opp_id], f"opposite {opp_id!r}")
        if opp.shape != arr.shape:
            raise ContractError(
                f"方向 {dir_id!r} 与其对立方向 {opp_id!r} 维度不等: "
                f"{arr.size} != {opp.size}",
                status=422,
                code="direction_vector_invalid",
            )
        opp_norm = float(np.linalg.norm(opp))
        if not math.isfinite(opp_norm) or opp_norm < min_norm:
            raise _degenerate_error(opp_id, opp_norm, min_norm, code)
        acc = acc - lam * opp
        opp_ids.append(opp_id)
        lambda_total += lam

    norm_raw = float(np.linalg.norm(acc))
    if not math.isfinite(norm_raw) or norm_raw < min_norm:
        raise _degenerate_error(
            dir_id, norm_raw, min_norm, code, opp_ids=opp_ids, lambda_total=lambda_total
        )
    v_eff = acc / norm_raw
    cos = float(np.dot(v_eff, arr) / (float(np.linalg.norm(v_eff)) * norm_pos))
    cos = max(-1.0, min(1.0, cos))
    row = {
        "dir_id": str(dir_id),
        "changed": True,
        "opp_ids": list(opp_ids),
        "lambda_total": float(lambda_total),
        "norm_pos": norm_pos,
        "norm_raw": norm_raw,
        "cosine_vs_pos": cos,
        "v_eff_sha256": vector_sha256(v_eff.tolist()),
    }
    return {
        "dir_id": str(dir_id),
        "v_eff": [float(x) for x in v_eff],
        "changed": True,
        "lambda_applied": float(lambda_total),
        "opp_ids": list(opp_ids),
        "norm_pos": norm_pos,
        "norm_raw": norm_raw,
        "cosine_vs_pos": cos,
        "audit": row,
    }


def vector_sha256(vector: Sequence[float] | Any) -> str:
    """单位方向向量的确定性 sha256（binary32 规范化 JSON，供 A10/审计绑定）。"""
    arr = _as_vector(vector, "vector")
    values: list[float] = []
    for x in arr:
        f = float(_F32(float(x)))
        if not math.isfinite(f):
            raise ContractError(
                f"方向向量含非有限值（binary32 溢出）: {float(x)!r}",
                status=422,
                code="direction_vector_invalid",
            )
        values.append(0.0 if f == 0.0 else f)
    text = json.dumps(values, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply_opposition_table(
    directions_table: Mapping[str, Any],
    slot_by_dir: Mapping[str, int],
    config: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """把对立抑制应用到 `{slot: {layer: [hidden]}}` 方向表（A10/引擎表同一口径）。

    Returns:
        `(new_table, audit_rows)`；`new_table` 为深拷贝，未命中的 slot/layer 原样保留；
        `audit_rows` 每项含 `slot / layer / dir_id / changed / cosine_vs_pos / v_eff_sha256`。
    """
    cfg = normalize_opposition_config(config)
    table = copy.deepcopy(dict(directions_table))
    slots = {str(dir_id): int(slot) for dir_id, slot in slot_by_dir.items()}
    slot_to_dir = {int(slot): str(dir_id) for dir_id, slot in slots.items()}
    rows: list[dict[str, Any]] = []

    for dir_id in sorted(slots):
        target_slot = str(slots[dir_id])
        entry = table.get(target_slot)
        if not isinstance(entry, Mapping):
            continue
        for layer_key in sorted(entry, key=str):
            layer_vectors: dict[str, Any] = {}
            for slot_key, layer_map in table.items():
                if not isinstance(layer_map, Mapping) or layer_key not in layer_map:
                    continue
                try:
                    owner = slot_to_dir.get(int(slot_key))
                except (TypeError, ValueError):
                    owner = None
                if owner is not None:
                    layer_vectors[owner] = layer_map[layer_key]
            if str(dir_id) not in layer_vectors:
                continue
            outcome = effective_vector(
                dir_id, layer_vectors[str(dir_id)], layer_vectors, cfg
            )
            if outcome["changed"]:
                table[target_slot][layer_key] = list(outcome["v_eff"])
            row = dict(outcome["audit"])
            row["slot"] = int(slots[dir_id])
            row["layer"] = str(layer_key)
            rows.append(row)
    return table, rows


def _pairs_for(dir_id: str, pairs: Sequence[Mapping[str, Any]]) -> list[tuple[str, float]]:
    """返回该方向命中的 `(对立 dir_id, λ)` 列表（选 neg 侧时对称指向 pos 侧）。"""
    out: list[tuple[str, float]] = []
    for pair in pairs:
        pos = str(pair["pos"])
        neg = str(pair["neg"])
        lam = float(pair["lambda"])
        if dir_id == pos:
            out.append((neg, lam))
        elif dir_id == neg:
            out.append((pos, lam))
    return out


def _as_vector(value: Any, label: str) -> np.ndarray:
    """把方向向量归一为有限一维 float64 数组（空/多维/非有限即拒）。"""
    try:
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ContractError(
            f"{label} 不是数值向量: {exc}", status=422, code="direction_vector_invalid"
        ) from exc
    if arr.ndim != 1 or arr.size == 0:
        raise ContractError(
            f"{label} 必须是非空一维向量，实际 shape={arr.shape}",
            status=422,
            code="direction_vector_invalid",
        )
    if not bool(np.all(np.isfinite(arr))):
        raise ContractError(
            f"{label} 含 NaN/Inf，拒绝注入", status=422, code="direction_vector_invalid"
        )
    return arr


def _finite_nonneg(value: Any, label: str) -> float:
    """取有限非负实数（bool / 非数值 / NaN / Inf / 负数一律拒）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(
            f"opposition.{label} 必须是数值，实际 {value!r}",
            status=422,
            code="opposition_config_invalid",
        )
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise ContractError(
            f"opposition.{label} 必须是有限非负数，实际 {value!r}",
            status=422,
            code="opposition_config_invalid",
        )
    return number


def _degenerate_error(
    dir_id: str,
    norm: float,
    min_norm: float,
    code: str,
    *,
    opp_ids: Sequence[str] = (),
    lambda_total: float = 0.0,
) -> ContractError:
    extra = ""
    if opp_ids:
        extra = f"（对立 {list(opp_ids)} λ={lambda_total:g}）"
    return ContractError(
        f"方向 {dir_id!r}{extra} 退化（‖v‖₂={norm:.3e} < {min_norm:.1e}），拒绝注入：{code}",
        status=422,
        code=code,
    )


__all__ = [
    "DEFAULT_LAMBDA",
    "DEFAULT_MIN_NORM",
    "DEFAULT_OPPOSITION_PATH",
    "DEGENERATE_REASON",
    "apply_opposition_table",
    "effective_vector",
    "load_opposition_config",
    "normalize_opposition_config",
    "vector_sha256",
]
