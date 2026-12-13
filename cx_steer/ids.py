"""IdRegistry：pairs.json 解析、dir_slot 分配与 dir_registry_sha256 输入。

口径（§5.5 / §5.5.1 / §10.2）：
- `mode` / `k_add` 不接受客户端覆盖；`k_add` 是纯 preset 参数，历史遗留 pairs.json
  若仍带 `k_add` 键 → 忽略并告警（运行时只取 `preset.k_add`）。
- pairs.json 的 `layer_group` 是离线扫描建议，不参与运行时判定、不进哈希，
  只留 `pair_declared_group` 审计对照。
- `dir_registry_sha256 = sha256(排序后的 id→index 表 + 每对 mode)`，
  不含 `layer_group` 声明、不含 `k_add`。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from .canonical import hash_canonical
from .errors import ContractError
from .types import GROUP_FROM_NAME, GROUP_NAME, IdRegistry, PairDecl, PairMode

#: 方向槽位上界（协议上界，slot ∈ [0, max_dirs)）；引擎侧 `kMaxDirs` 与之一致
MAX_DIRS = 256

#: v1 冻结的旧上界：旧标定产物（`steer_vectors.json` 的 `max_dirs=16`）与 q4-lite 引擎仍按 16
LEGACY_MAX_DIRS = 16

#: bipolar 判定的 cos 上界（⟨v̂_a,v̂_b⟩ ≤ −0.95 才允许）
BIPOLAR_COS_MAX = -0.95

_MODES: dict[str, PairMode] = {
    "bipolar": PairMode.BIPOLAR,
    "independent": PairMode.INDEPENDENT,
}

#: 顶层保留键：不是配对声明
_RESERVED_KEYS = frozenset({"slots", "k_add", "version", "meta", "layer_groups", "max_dirs"})


def resolve_max_dirs(doc: Mapping, *, default: int = MAX_DIRS) -> int:
    """方向槽位上界的唯一解析口（`steer_vectors.json` / `pairs.json` 的 `max_dirs`）。

    - 缺省（文档无 `max_dirs`）→ `default`；
    - 声明值必须是整数且落在 `[1, MAX_DIRS]`（=256），否则抛 `ContractError`。
    """
    if not isinstance(doc, Mapping):
        raise ContractError("方向表文档必须是 JSON 对象")
    raw = doc.get("max_dirs")
    if raw is None:
        value = int(default)
    elif isinstance(raw, bool) or not isinstance(raw, int):
        raise ContractError(f"max_dirs 必须是整数，实际 {raw!r}")
    else:
        value = raw
    if not 1 <= value <= MAX_DIRS:
        raise ContractError(f"max_dirs={value} 越界（允许 [1,{MAX_DIRS}]）")
    return value


def load_pairs(pairs_json: dict, *, max_dirs: int = MAX_DIRS) -> IdRegistry:
    """解析 pairs.json → IdRegistry（COLD 期定死）。

    结构::

        {
          "slots": {"valence_pos": 3, "valence_neg": 7},   # 可选，显式 id→slot
          "valence_pair": {"a": "valence_pos", "b": "valence_neg",
                           "cos": -0.42, "mode": "independent",
                           "layer_group": "QSA"}          # layer_group 仅审计
        }

    未在 `slots` 中列出的 id 按出现顺序（a 先 b 后）分配最小空闲 slot。

    `max_dirs` 缺省 `MAX_DIRS`（256）；文档若自带 `max_dirs` 声明则只会**收紧**上界
    （`min(调用方, 声明)`，见 `resolve_max_dirs`），不会放宽调用方给出的上界。
    """
    if not isinstance(pairs_json, Mapping):
        raise ContractError("pairs.json 必须是 JSON 对象")
    max_dirs = min(max_dirs, resolve_max_dirs(pairs_json, default=max_dirs))
    if max_dirs <= 0:
        raise ContractError(f"max_dirs 必须为正整数，实际 {max_dirs!r}")

    if "k_add" in pairs_json:
        logging.warning(
            "pairs.json 含已废弃的 k_add 键（%r），已忽略；运行时只取 preset.k_add",
            pairs_json["k_add"],
        )

    decls: dict[str, PairDecl] = {}
    id_owner: dict[str, str] = {}
    appearance: list[str] = []

    for pair_id, raw in pairs_json.items():
        key = str(pair_id)
        if key in _RESERVED_KEYS:
            continue
        if not isinstance(raw, Mapping):
            # 非配对元数据（如 "version": 3）直接跳过
            continue
        a = raw.get("a")
        b = raw.get("b")
        if not isinstance(a, str) or not a or not isinstance(b, str) or not b:
            raise ContractError(f"pair {key!r} 缺少字符串字段 a/b")
        if a == b:
            raise ContractError(f"pair {key!r} 的 a 与 b 相同（{a!r}）")
        for dir_id in (a, b):
            if dir_id in id_owner:
                raise ContractError(
                    f"方向 id {dir_id!r} 同时出现在 pair {id_owner[dir_id]!r} 与 {key!r}"
                )
            id_owner[dir_id] = key

        if "cos" not in raw:
            raise ContractError(f"pair {key!r} 缺少 cos")
        cos = float(raw["cos"])

        mode_raw = str(raw.get("mode", "")).strip().lower()
        if mode_raw not in _MODES:
            raise ContractError(
                f"pair {key!r} 的 mode 必须是 {sorted(_MODES)}，实际 {raw.get('mode')!r}"
            )
        mode = _MODES[mode_raw]
        if mode is PairMode.BIPOLAR and not cos <= BIPOLAR_COS_MAX:
            raise ContractError(
                f"pair {key!r} 声明 bipolar 但 cos={cos} > {BIPOLAR_COS_MAX}（需 ≤ {BIPOLAR_COS_MAX}）"
            )

        decls[key] = PairDecl(
            pair_id=key,
            a=a,
            b=b,
            cos=cos,
            mode=mode,
            layer_group=_group_name(raw.get("layer_group")),
        )
        appearance.extend((a, b))

    slots = _resolve_slots(pairs_json.get("slots"), appearance, max_dirs)
    return IdRegistry(slots=slots, pairs=decls, max_dirs=max_dirs)


def dir_registry_payload(registry: IdRegistry) -> list:
    """dir_registry_sha256 的规范化输入（id→slot + 每对 a/b/mode）。

    不含 `layer_group` 声明（离线扫描建议）、不含 `k_add`（纯 preset 参数）。
    """
    payload: list[Any] = [
        ["dir", dir_id, int(slot)] for dir_id, slot in sorted(registry.slots.items())
    ]
    payload.extend(
        ["pair", p.pair_id, p.a, p.b, _mode_name(p.mode)]
        for p in sorted(registry.pairs.values(), key=lambda d: d.pair_id)
    )
    return payload


def dir_registry_sha256(registry: IdRegistry) -> str:
    """`sha256(排序后的 id→index 表 + 每对 mode)`（canonical 编码）。"""
    return hash_canonical(dir_registry_payload(registry))


def _resolve_slots(raw_slots: Any, appearance: list[str], max_dirs: int) -> dict[str, int]:
    if raw_slots is None:
        raw_slots = {}
    if not isinstance(raw_slots, Mapping):
        raise ContractError("pairs.json 的 slots 必须是 {id: slot} 对象")

    slots: dict[str, int] = {}
    used: dict[int, str] = {}
    for dir_id, value in raw_slots.items():
        key = str(dir_id)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ContractError(f"slots[{key!r}] 必须是整数，实际 {value!r}")
        if not 0 <= value < max_dirs:
            raise ContractError(f"slots[{key!r}]={value} 越界（允许 [0,{max_dirs})）")
        if value in used:
            raise ContractError(f"slot {value} 重复分配给 {used[value]!r} 与 {key!r}")
        used[value] = key
        slots[key] = value

    next_free = 0
    for dir_id in appearance:
        if dir_id in slots:
            continue
        while next_free in used:
            next_free += 1
        if next_free >= max_dirs:
            raise ContractError(f"方向数超过 max_dirs={max_dirs}，无法为 {dir_id!r} 分配 slot")
        slots[dir_id] = next_free
        used[next_free] = dir_id
    return slots


def _group_name(value: Any) -> str:
    """把 layer_group 声明规范化为 "GDN"/"QSA"（未知值原样保留，仅审计用）。"""
    if value is None:
        return ""
    name = str(value)
    group = GROUP_FROM_NAME.get(name) if name in GROUP_FROM_NAME else GROUP_FROM_NAME.get(name.upper())
    return GROUP_NAME[group] if group is not None else name


def _mode_name(mode: PairMode) -> str:
    return "bipolar" if mode is PairMode.BIPOLAR else "independent"
