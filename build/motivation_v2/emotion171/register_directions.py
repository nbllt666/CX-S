"""T5 方向注册：把 T3 的全量 106 词方向注册进引擎/服务注册表，并给出请求裁剪规则。

口径（写死，改前先读 spec `expand-emotion-directions-171` Task 5 / AC-2 / AC-10）：

1. **槽位**：`pairs.json` / `steer_vectors.json` / `presets.json` 的 `max_dirs` 一律
   `cx_steer.ids.MAX_DIRS`（=256）；正向 slot 直接取 `catalog.json` 的 `dir_slot`
   （0..105，与目录逐词一致），反向 slot 落在保留带 `[128,256)`（`NEG_SLOT_BASE + 序号` =
   128..233），因而与 106 个正向词不重叠，且分配确定；共 212 slots。
2. **层映射**：T3 `directions.npz`（106×2048 float32）的源行来自 HF `hidden_states[20]`
   （`SOURCE_LAYER=20`）；T4e（2026-12-18）实测它与引擎 dump/注入 **engine layer 19**
   严格对齐（方向余弦 0.9986），引擎 layer 20 只有 0.964。人类裁决注入改引擎 layer 19，
   因此本脚本把源行写入 `directions.<slot>."19"`，`layer=19`（`CALIBRATED_LAYERS=(19,)`），
   并在元数据保留 `source_direction_layer=20`；`steer_vectors.json` 仍不是 1..39 引擎整表
   （`engine_loadable=false`），但 A10 可直接以 layer 19 行作为输入。
3. **反向方向是合成而非提取**：`<word>_neg = -v_word`（`cos=-1.0` 精确成立），
   在 `pairs.json` 里标 `cos_source="synthesized_negation"`，不得当作独立提取证据。
4. **标定门槛（2026-12-18 人类裁决修订）**：0.60 不是 steering 闸门；`status` 从 `draft` 升
   `calibrated` 需同时满足
   ① 复算证据 `directions_repeat_verify.json` 通过（逐词 cosine ≥ 0.999 且
      `pass_ge_0.999=true`）；
   ② 行为层验收报告 `data/reports/motivation_v2/behavior_acceptance_12.json` 存在且 `pass=true`
      （意图脑输出在行为/氛围/决策倾向的移动，A/B greedy + 业务样本）。
   T4 12 选 1 数值仅作记录，不再作闸门。行为报告缺失 → 保持 `draft`、`injectable=false`，
   reason=`behavior_acceptance_pending`（AC-10：未标定方向不得注入）。
   **TR-3.2 偏差（2026-12-19 人类裁决 A）**：全量复算 `pass_ge_0.999=false`（`yearning`
   0.998989 < 0.999，1/106 词）。裁决 A 仅接受 T3 边缘偏差并如实记录，不伪造
   `pass_ge_0.999`、不把 `yearning` 的 `verify_pass` 写成 true，也不解除标定门槛。
5. **注册 ≠ 同时注入**：单请求上限由 `directionSelection.maxItems=16`（public 契约，只读）
   与 `cx_steer.compiler.MAX_UNITS=64` 共同决定；`select_for_request()` 负责按
   top-k + 每方向层数裁剪，绝不把全部 106 方向一次注入。

用法::

    python build/motivation_v2/emotion171/register_directions.py
    python build/motivation_v2/emotion171/register_directions.py --promote   # 门槛通过才写 catalog
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer._atomic import replace_with_retry  # noqa: E402
from cx_steer.compiler import MAX_UNITS  # noqa: E402
from cx_steer.ids import MAX_DIRS, dir_registry_sha256, load_pairs  # noqa: E402

#: 情绪方向产物目录（注册表落在此处，不改 `public/`）
EMOTION_DIR = ROOT / "data" / "generated" / "emotion171"
CATALOG_PATH = EMOTION_DIR / "catalog.json"
NPZ_PATH = EMOTION_DIR / "directions.npz"
VERIFY_REPORT_PATH = EMOTION_DIR / "directions_repeat_verify.json"
T4_REPORT_PATH = ROOT / "data" / "reports" / "motivation_v2" / "emotion171_validation_12.json"
BEHAVIOR_REPORT_PATH = ROOT / "data" / "reports" / "motivation_v2" / "behavior_acceptance_12.json"
PUBLIC_EXT_SCHEMA_PATH = ROOT / "public" / "schema" / "motivation_v2_ext.schema.json"

#: 默认标定状态文件名（12 词 pilot 的 `directions_12_calibration.json` 保留不动）
DEFAULT_CALIBRATION_NAME = "directions_106_calibration.json"

#: 默认注入预设名（106 词全量，engine layer 19）
PRESET_NAME = "emotion106_l19"

#: TR-3.2 偏差的人类裁决（2026-12-19）与如实记录文案
HUMAN_DECISION = "A"
DEVIATION_NOTE = "2026-12-19 人类裁决 A：接受 TR-3.2 边缘偏差，如实记录未达阈值"

#: 单请求方向数上限（= public `directionSelection.properties.directions.maxItems`，契约只读）
MAX_DIRS_PER_REQUEST = 16

#: 反向 slot 保留带起点（106 个正向词占 0..105，反向从 128 起）
NEG_SLOT_BASE = 128

#: T4 留出 12 选 1 的历史阈值（仅作记录；2026-12-18 裁决后不作 steering 闸门）
T4_ACCURACY_GATE = 0.60

#: 复算 cosine 门槛（TR-3.2）
VERIFY_COSINE_GATE = 0.999

#: T3 源行层号（HF hidden_states[20]）与引擎注入层号（T4e：HF hidden_states[20] == engine dump layer 19）
SOURCE_LAYER = 20
ENGINE_LAYER = 19

#: 本批唯一已标定/可注入层（引擎层号；源行映射见 SOURCE_LAYER）
CALIBRATED_LAYERS: tuple[int, ...] = (ENGINE_LAYER,)

#: T3 全量实测的典型残差范数（`directions_stats.json::residual_norm_typical`，106 词 127,199 篇）
DEFAULT_RESIDUAL_NORM_TYPICAL = 3.2917


# --------------------------------------------------------------------------
# 基础 IO
# --------------------------------------------------------------------------
def _log(level: str, message: str, *, started: float | None = None) -> None:
    """统一终端输出：`[时间戳] [级别] 内容 (耗时)`。"""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tail = "" if started is None else f" ({time.perf_counter() - started:.2f}s)"
    print(f"[{stamp}] [{level}] {message}{tail}", flush=True)


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: str | Path, document: Any, *, compact: bool = False) -> Path:
    """原子写 JSON（临时文件 + `replace_with_retry`，避免共享冲突半写）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    text = (
        json.dumps(document, ensure_ascii=False, separators=(",", ":"))
        if compact
        else json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    )
    tmp.write_text(text, encoding="utf-8")
    replace_with_retry(tmp, target)
    return target


def max_dirs_per_request_from_schema(path: str | Path = PUBLIC_EXT_SCHEMA_PATH) -> int:
    """只读 public 契约，取 `directionSelection.directions.maxItems`（不改 public）。"""
    schema = _load_json(path)
    item = (
        schema.get("definitions", {})
        .get("directionSelection", {})
        .get("properties", {})
        .get("directions", {})
    )
    value = item.get("maxItems")
    if not isinstance(value, int) or value <= 0:
        raise ValueError(f"{path} 缺少合法的 directionSelection.directions.maxItems（实际 {value!r}）")
    return value


# --------------------------------------------------------------------------
# 输入解析
# --------------------------------------------------------------------------
def _stats_path_for(npz_path: str | Path) -> Path:
    """由方向 npz 路径推导同名统计 JSON：`directions.npz` → `directions_stats.json`；
    `directions_12.npz` → `directions_12_stats.json`。"""
    path = Path(npz_path)
    if path.name == "directions.npz":
        return path.with_name("directions_stats.json")
    return path.with_name(path.stem + "_stats.json")


def load_directions(npz_path: str | Path = NPZ_PATH) -> dict[str, Any]:
    """读 `directions.npz`（或指定 npz）并做几何校验（行范数 1、全 finite、词唯一）。"""
    blob = np.load(Path(npz_path))
    words = [str(w) for w in blob["words"]]
    directions = np.asarray(blob["directions"], dtype=np.float32)
    slots = [int(s) for s in blob["slots"]]
    layer = int(np.asarray(blob["layer"]).reshape(-1)[0])
    if directions.ndim != 2 or directions.shape[0] != len(words):
        raise ValueError(f"directions 形状 {directions.shape} 与词数 {len(words)} 不一致")
    if len(set(words)) != len(words):
        raise ValueError(f"words 含重复：{words}")
    norms = np.linalg.norm(directions, axis=1)
    if not np.isfinite(directions).all():
        raise ValueError("directions 含 NaN/Inf")
    if float(np.abs(norms - 1.0).max()) > 1e-4:
        raise ValueError(f"directions 行范数偏离 1：min={norms.min():.7f} max={norms.max():.7f}")
    return {"words": words, "slots": slots, "directions": directions, "layer": layer}


def load_catalog(catalog_path: str | Path = CATALOG_PATH) -> dict[str, Any]:
    """读目录并校验 `max_dirs` 与协议上界一致。"""
    catalog = _load_json(catalog_path)
    declared = int(catalog.get("max_dirs") or 0)
    if declared != MAX_DIRS:
        raise ValueError(f"catalog.max_dirs={declared} 与协议上界 {MAX_DIRS} 不一致")
    return catalog


def catalog_slots(catalog: Mapping[str, Any]) -> dict[str, int]:
    """`{dir_id: dir_slot}`（逐行校验非负整数）。"""
    out: dict[str, int] = {}
    for row in catalog.get("directions") or []:
        dir_id = str(row.get("dir_id") or "")
        slot = row.get("dir_slot")
        if not dir_id or not isinstance(slot, int) or isinstance(slot, bool):
            raise ValueError(f"catalog 行非法：{row!r}")
        if dir_id in out:
            raise ValueError(f"catalog dir_id 重复：{dir_id}")
        out[dir_id] = int(slot)
    return out


# --------------------------------------------------------------------------
# 注册表构造
# --------------------------------------------------------------------------
def build_slot_map(words: Sequence[str], catalog: Mapping[str, Any]) -> dict[str, int]:
    """正向 slot 取目录；反向 slot 落 `[128,256)`；全部落在 `[0,256)` 且互不重复。"""
    by_id = catalog_slots(catalog)
    missing = [w for w in words if w not in by_id]
    if missing:
        raise ValueError(f"目录缺少方向：{missing}")
    slots: dict[str, int] = {}
    for word in words:
        slots[word] = by_id[word]
    for index, word in enumerate(words):
        neg_slot = NEG_SLOT_BASE + index
        if neg_slot >= MAX_DIRS:
            raise ValueError(f"反向 slot {neg_slot} 越过 max_dirs={MAX_DIRS}")
        slots[f"{word}_neg"] = neg_slot
    values = list(slots.values())
    if len(set(values)) != len(values):
        raise ValueError("slot 分配出现重复")
    if min(values) < 0 or max(values) >= MAX_DIRS:
        raise ValueError(f"slot 越界 [0,{MAX_DIRS})：min={min(values)} max={max(values)}")
    return slots


def build_pairs_doc(
    words: Sequence[str],
    slots: Mapping[str, int],
    *,
    layer: int,
    layer_group: str,
    status: str,
) -> dict[str, Any]:
    """`pairs.json`：每词一对 `bipolar`（`<word>` / `<word>_neg`，cos=−1 由构造成立）。

    `bipolar` 编译为**单轴单侧** 1 个 unit（见 `cx_steer/compiler.py` Step 3），与
    “一个情绪词 = 一个方向”的语义一致；`cos_source` 明示反向是合成向量。
    """
    doc: dict[str, Any] = {
        "version": 1,
        "max_dirs": MAX_DIRS,
        "slots": dict(sorted(slots.items())),
        "meta": {
            "source": "T3 directions.npz（106 词全量，HF hidden_states[20] 源行 → 引擎注入层 19）",
            "layer": int(layer),
            "source_direction_layer": int(SOURCE_LAYER),
            "layer_mapping_note": "T4e 2026-12-18: HF hidden_states[20] == engine dump/steer layer 19 (dir cos 0.9986)",
            "negation": "synthesized_negation（<word>_neg = -v_word，cos=-1 精确成立，非独立提取）",
            "status": status,
            "dir_registry_note": "slot 与 catalog.json 的 dir_slot 逐词一致；反向 slot 落在 [128,256)",
        },
    }
    for word in words:
        doc[f"{word}_pair"] = {
            "a": word,
            "b": f"{word}_neg",
            "cos": -1.0,
            "mode": "bipolar",
            "layer_group": layer_group,
            "layer": int(layer),
            "cos_source": "synthesized_negation",
            "status": status,
        }
    return doc


def build_steer_vectors_doc(
    words: Sequence[str],
    directions: np.ndarray,
    slots: Mapping[str, int],
    *,
    layer: int,
    hidden: int,
    num_layers: int,
    model_tag: str,
    residual_norm_typical: float,
    status: str,
) -> dict[str, Any]:
    """A10 方向表：`directions.<slot>.<layer>`（仅已标定层；不是引擎整表）。"""
    table: dict[str, dict[str, list[float]]] = {}
    for index, word in enumerate(words):
        vector = np.asarray(directions[index], dtype=np.float32)
        table[str(slots[word])] = {str(layer): [float(x) for x in vector]}
        table[str(slots[f"{word}_neg"])] = {str(layer): [float(x) for x in -vector]}
    return {
        "hidden": int(hidden),
        "num_layers": int(num_layers),
        "max_dirs": MAX_DIRS,
        "model": model_tag,
        "source": "T3 directions.npz（106 词全量，HF hidden_states[20] 源行映射到引擎 layer 19；反向为合成取负）",
        "layer": int(layer),
        "source_direction_layer": int(SOURCE_LAYER),
        "layer_mapping_note": "T4e 2026-12-18: HF hidden_states[20] == engine dump/steer layer 19 (dir cos 0.9986)",
        "calibrated_layers": [int(layer)],
        "layers_present": [int(layer)],
        "engine_loadable": False,
        "engine_loadable_reason": (
            "只注册 engine layer 19（源 HF hidden_states[20]）；引擎整表要求每个 slot 带满 1..num_layers-1，"
            "其余层未标定（uncalibrated）不得注入"
        ),
        "status": status,
        "residual_norm_typical": float(residual_norm_typical),
        "injection_scale": "h_t += c * residual_norm_typical * v_hat（c 为注入强度）",
        "directions": dict(sorted(table.items(), key=lambda kv: int(kv[0]))),
    }


def build_presets_doc(
    *,
    layer: int,
    residual_norm_typical: float,
    calibrated_count: int,
    status: str,
    preset_name: str = PRESET_NAME,
) -> dict[str, Any]:
    """`presets.json`：注入预设 + agent 绑定；附带注入尺度与请求预算。"""
    return {
        "presets": [
            {
                "name": preset_name,
                "version": 1,
                "k_add": 1.0,
                "epsilon": {"GDN": 0.05, "QSA": 0.07},
            }
        ],
        "agents": [
            {"agent_id": 1, "preset": preset_name, "auto_authorize": False},
        ],
        "max_dirs": MAX_DIRS,
        "layer": int(layer),
        "source_direction_layer": int(SOURCE_LAYER),
        "residual_norm_typical": float(residual_norm_typical),
        "calibrated_directions": int(calibrated_count),
        "status": status,
        "request_budget": {
            "max_dirs_per_request": MAX_DIRS_PER_REQUEST,
            "max_units": MAX_UNITS,
            "note": "注册 ≠ 同时注入：单请求按 top-k 裁剪，最多 16 方向 / 64 units",
        },
    }


def evaluate_calibration(
    words: Sequence[str],
    slots: Mapping[str, int],
    *,
    verify: Mapping[str, Any],
    t4_report: Mapping[str, Any] | None,
    layer: int,
    behavior_report: Mapping[str, Any] | None = None,
    behavior_report_ref: str | None = None,
    human_decision: str | None = HUMAN_DECISION,
    deviation_note: str | None = DEVIATION_NOTE,
) -> dict[str, Any]:
    """逐词判定能否升 `calibrated`：复算证据 ∧ 行为层验收通过（0.60 仅记录，不作闸门）。

    TR-3.2 偏差如实记录：`verify_pass` 为整体判定（`pass_ge_0.999=true` 且逐词 cosine ≥ 0.999
    且无缺词），逐词 `verify_pass` 为该词 cosine ≥ 0.999；人类裁决 A 只写入
    `accepted_by_human` / `human_decision` / `deviation_note`，**不会**把 `verify_pass`
    或 `pass_ge_0.999` 改成 true，也不解除标定门槛。
    """
    per_word_cosine = verify.get("per_word_cosine") or {}
    verify_present = bool(per_word_cosine)
    cosines = {word: float(per_word_cosine.get(word) or 0.0) for word in words}
    word_verify_pass = {
        word: bool(verify_present and cosines[word] >= VERIFY_COSINE_GATE) for word in words
    }
    below_words = [word for word in words if not word_verify_pass[word]]
    verify_declared_pass = verify.get("pass_ge_0.999") is True
    verify_ok = bool(
        verify_present
        and verify_declared_pass
        and not below_words
        and min(cosines.values()) >= VERIFY_COSINE_GATE
    )
    observed_min = round(min(cosines.values()), 6) if verify_present else None
    worst_word = (
        min(cosines, key=lambda word: (cosines[word], word)) if verify_present else None
    )
    n_below = len(below_words)

    best_accuracy, best_round = _best_t4_accuracy(t4_report)
    t4_ok = best_accuracy is not None and best_accuracy >= T4_ACCURACY_GATE
    behavior_ok = bool(isinstance(behavior_report, Mapping) and behavior_report.get("pass") is True)
    eligible = bool(verify_ok and behavior_ok)
    status = "calibrated" if eligible else "draft"

    if eligible:
        reason = "verify_cosine_pass + behavior_acceptance_pass"
    elif not verify_ok:
        reason = f"verify_cosine_below_{VERIFY_COSINE_GATE}"
    elif behavior_report is None:
        reason = "behavior_acceptance_pending"
    else:
        reason = "behavior_acceptance_failed"

    rows = []
    for word in words:
        row_verify_pass = bool(word_verify_pass[word])
        if not row_verify_pass:
            row_reason = f"verify_cosine_below_{VERIFY_COSINE_GATE}"
        elif not behavior_ok:
            row_reason = (
                "behavior_acceptance_pending" if behavior_report is None else "behavior_acceptance_failed"
            )
        elif not verify_ok:
            row_reason = "verify_report_not_passed"
        else:
            row_reason = "verify_cosine_pass + behavior_acceptance_pass"
        rows.append(
            {
                "dir_id": word,
                "dir_slot": int(slots[word]),
                "dir_slot_neg": int(slots[f"{word}_neg"]),
                "layer": int(layer),
                "source_direction_layer": int(SOURCE_LAYER),
                "cosine_repeat": round(cosines[word], 8),
                "verify_pass": row_verify_pass,
                "accepted_by_human": bool(human_decision) and not row_verify_pass,
                "t4_best_accuracy": None if best_accuracy is None else round(best_accuracy, 4),
                "t4_best_round": best_round,
                "t4_meets_gate": bool(t4_ok),
                "behavior_meets_gate": bool(behavior_ok),
                "status": "calibrated" if eligible else "draft",
                "injectable": bool(eligible),
                "reason": row_reason,
            }
        )
    return {
        "gate": {
            "verify_cosine_gate": VERIFY_COSINE_GATE,
            "verify_cosine_min": observed_min,
            "verify_worst_word": worst_word,
            "n_words_below_0.999": n_below,
            "verify_report_pass_ge_0.999": bool(verify_declared_pass),
            "verify_pass": bool(verify_ok),
            "human_decision": human_decision,
            "deviation_accepted_by_human": bool(human_decision),
            "deviation_note": deviation_note,
            "t4_accuracy_min": T4_ACCURACY_GATE,
            "t4_best_accuracy": None if best_accuracy is None else round(best_accuracy, 4),
            "t4_best_round": best_round,
            "t4_pass": bool(t4_ok),
            "t4_gate_active": False,
            "behavior_gate_active": True,
            "behavior_pass": bool(behavior_ok),
            "behavior_report": behavior_report_ref,
            "promotion_applied": bool(eligible),
        },
        "status": status,
        "reason": reason,
        "directions": rows,
    }


def _best_t4_accuracy(t4_report: Mapping[str, Any] | None) -> tuple[float | None, str | None]:
    """T4 报告里各轮 `accuracy` 的最大值与轮次名（无报告 → (None, None)）。"""
    if not isinstance(t4_report, Mapping):
        return None, None
    rounds = t4_report.get("rounds")
    if not isinstance(rounds, Mapping):
        return None, None
    best: tuple[float, str] | None = None
    for name, payload in rounds.items():
        if not isinstance(payload, Mapping):
            continue
        acc = payload.get("accuracy")
        if not isinstance(acc, (int, float)):
            continue
        candidate = (float(acc), str(name))
        if best is None or candidate[0] > best[0]:
            best = candidate
    return (None, None) if best is None else best


# --------------------------------------------------------------------------
# 请求裁剪（注册 ≠ 同时注入）
# --------------------------------------------------------------------------
def select_for_request(
    candidates: Iterable[Mapping[str, Any]],
    *,
    max_units: int = MAX_UNITS,
    max_dirs: int = MAX_DIRS_PER_REQUEST,
    units_per_dir: Mapping[str, int] | None = None,
    calibrated_layers: Sequence[int] = CALIBRATED_LAYERS,
) -> dict[str, Any]:
    """单请求裁剪：top-k 方向 + 每方向层数，硬约束 `max_dirs` 与 `max_units`。

    Args:
        candidates: 每项 `{dir_id, weight?, layers?, status?, mode?}`。
            `status` 缺省 `draft`（未标定 → 直接拒，`direction_uncalibrated`）；
            `layers` 缺省 `calibrated_layers`；`mode="independent"` 时每方向每层 2 unit
            （A + derived B），其余（bipolar / 无配对）每层 1 unit。
        max_units: unit 上界（默认 `cx_steer.compiler.MAX_UNITS`=64）。
        max_dirs: 方向数上界（默认 16，= public 契约 `maxItems`；超过 16 一律压到 16）。
        units_per_dir: 显式覆盖 `{dir_id: 每层 unit 数}`（测试与特殊通路用）。
        calibrated_layers: 允许注入的层集合（默认仅 engine layer 19）。

    Returns:
        `{"selected": [...], "rejected": [...], "dir_count", "units", "truncated", ...}`
        — `selected` 按 `(weight 降序, dir_id 升序)` 确定性排序后贪心取。
    """
    if max_units <= 0:
        raise ValueError(f"max_units 必须为正整数，实际 {max_units!r}")
    dir_limit = min(int(max_dirs), MAX_DIRS_PER_REQUEST)
    allowed_layers = {int(layer) for layer in calibrated_layers}

    ranked = sorted(
        (dict(candidate) for candidate in candidates),
        key=lambda item: (-_weight(item), str(item.get("dir_id") or "")),
    )

    selected: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    used_units = 0
    truncated = False

    for candidate in ranked:
        dir_id = str(candidate.get("dir_id") or "")
        if not dir_id:
            rejected.append({"dir_id": "", "reason": "invalid_candidate"})
            continue
        status = str(candidate.get("status") or "draft")
        if status != "calibrated":
            rejected.append({"dir_id": dir_id, "reason": "direction_uncalibrated"})
            continue

        raw_layers = candidate.get("layers")
        layers = sorted(
            {int(layer) for layer in (raw_layers if raw_layers is not None else allowed_layers)}
            & allowed_layers
        )
        if not layers:
            rejected.append({"dir_id": dir_id, "reason": "layer_uncalibrated"})
            continue
        if raw_layers is not None and len(layers) < len(set(int(x) for x in raw_layers)):
            truncated = True

        factor = _units_per_layer(dir_id, candidate, units_per_dir)
        if len(selected) >= dir_limit:
            rejected.append({"dir_id": dir_id, "reason": "max_dirs"})
            truncated = True
            continue
        affordable_layers = (max_units - used_units) // factor
        if affordable_layers <= 0:
            rejected.append({"dir_id": dir_id, "reason": "max_units"})
            truncated = True
            continue
        take = layers[:affordable_layers]
        if len(take) < len(layers):
            truncated = True
        units = len(take) * factor
        selected.append(
            {
                "dir_id": dir_id,
                "dir_slot": candidate.get("dir_slot"),
                "layers": take,
                "units": units,
                "units_per_layer": factor,
                "weight": _weight(candidate),
            }
        )
        used_units += units

    return {
        "selected": selected,
        "rejected": rejected,
        "dir_count": len(selected),
        "units": used_units,
        "max_dirs": dir_limit,
        "max_units": int(max_units),
        "truncated": bool(truncated),
    }


def _weight(candidate: Mapping[str, Any]) -> float:
    raw = candidate.get("weight")
    try:
        return float(raw) if raw is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _units_per_layer(
    dir_id: str,
    candidate: Mapping[str, Any],
    units_per_dir: Mapping[str, int] | None,
) -> int:
    if units_per_dir and dir_id in units_per_dir:
        value = int(units_per_dir[dir_id])
        if value <= 0:
            raise ValueError(f"units_per_dir[{dir_id!r}] 必须为正整数，实际 {value}")
        return value
    return 2 if str(candidate.get("mode") or "") == "independent" else 1


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def register(
    *,
    out_dir: str | Path = EMOTION_DIR,
    catalog_path: str | Path = CATALOG_PATH,
    npz_path: str | Path = NPZ_PATH,
    verify_path: str | Path = VERIFY_REPORT_PATH,
    t4_path: str | Path = T4_REPORT_PATH,
    behavior_report_path: str | Path = BEHAVIOR_REPORT_PATH,
    residual_norm_typical: float | None = None,
    preset_name: str = PRESET_NAME,
    calibration_name: str = DEFAULT_CALIBRATION_NAME,
    promote: bool = False,
) -> dict[str, Any]:
    """构造并落盘全部注册产物，返回注册摘要（供测试与报告复用）。"""
    out = Path(out_dir)
    catalog = load_catalog(catalog_path)
    payload = load_directions(npz_path)
    words = payload["words"]
    directions = payload["directions"]
    source_layer = int(payload["layer"])
    if source_layer != SOURCE_LAYER:
        raise ValueError(f"npz.layer={source_layer} 不是预期的源层 {SOURCE_LAYER}（HF hidden_states[20]）")
    layer = ENGINE_LAYER
    if layer not in CALIBRATED_LAYERS:
        raise ValueError(f"engine layer={layer} 不在已标定层 {CALIBRATED_LAYERS}")

    slots = build_slot_map(words, catalog)
    # 交叉校验：npz 自带 slots 必须与目录 dir_slot 逐词一致（防止词序/槽位漂移）
    npz_slots = list(payload.get("slots") or [])
    if npz_slots and len(npz_slots) == len(words):
        mismatched = [
            (word, int(npz_slots[index]), int(slots[word]))
            for index, word in enumerate(words)
            if int(npz_slots[index]) != int(slots[word])
        ]
        if mismatched:
            raise ValueError(f"npz.slots 与 catalog.dir_slot 不一致：{mismatched[:5]}")

    stats_path = _stats_path_for(npz_path)
    stats = _load_json(stats_path) if stats_path.exists() else {}
    residual = float(
        residual_norm_typical
        if residual_norm_typical is not None
        else stats.get("residual_norm_typical") or DEFAULT_RESIDUAL_NORM_TYPICAL
    )

    verify = _load_json(verify_path) if Path(verify_path).exists() else {}
    t4_report = _load_json(t4_path) if Path(t4_path).exists() else None
    behavior_ref = Path(behavior_report_path)
    behavior_report = _load_json(behavior_ref) if behavior_ref.exists() else None
    calibration = evaluate_calibration(
        words,
        slots,
        verify=verify,
        t4_report=t4_report,
        layer=layer,
        behavior_report=behavior_report,
        behavior_report_ref=str(behavior_ref),
    )
    status = calibration["status"]
    calibrated_count = sum(1 for row in calibration["directions"] if row["injectable"])

    layer_group = _layer_group(layer)
    pairs_doc = build_pairs_doc(words, slots, layer=layer, layer_group=layer_group, status=status)
    vectors_doc = build_steer_vectors_doc(
        words,
        directions,
        slots,
        layer=layer,
        hidden=int(directions.shape[1]),
        num_layers=_num_layers(catalog),
        model_tag="qwen3.6:35a3b",
        residual_norm_typical=residual,
        status=status,
    )
    presets_doc = build_presets_doc(
        layer=layer,
        residual_norm_typical=residual,
        calibrated_count=calibrated_count,
        status=status,
        preset_name=preset_name,
    )

    registry = load_pairs(pairs_doc)
    registry_sha = dir_registry_sha256(registry)

    written = {
        "pairs": _write_json(out / "pairs.json", pairs_doc),
        "steer_vectors": _write_json(out / "steer_vectors.json", vectors_doc, compact=True),
        "presets": _write_json(out / "presets.json", presets_doc),
        "calibration": _write_json(
            out / calibration_name,
            {
                "task": f"T5 方向标定状态（{len(words)} 词全量）",
                "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "layer": layer,
                "source_direction_layer": int(SOURCE_LAYER),
                "layer_mapping_note": "T4e 2026-12-18: HF hidden_states[20] == engine dump/steer layer 19",
                "max_dirs": MAX_DIRS,
                "verify_cosine_min": calibration["gate"]["verify_cosine_min"],
                "verify_worst_word": calibration["gate"]["verify_worst_word"],
                "n_words_below_0.999": calibration["gate"]["n_words_below_0.999"],
                "human_decision": calibration["gate"]["human_decision"],
                "deviation_note": calibration["gate"]["deviation_note"],
                "status": status,
                "reason": calibration["reason"],
                "gate": calibration["gate"],
                "directions": calibration["directions"],
            },
        ),
    }

    catalog_promoted = False
    if promote:
        catalog_promoted = apply_promotion(catalog_path, calibration)
        if not catalog_promoted:
            _log("INFO", f"未满足标定门槛（{calibration['reason']}），catalog 保持 draft")

    registration = {
        "task": f"T5 方向注册（{len(words)} 词全量）",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "script": str(Path(__file__).resolve()),
        "scope": {
            "registered_directions": len(words),
            "catalog_directions": len(catalog.get("directions") or []),
            "catalog_version": catalog.get("catalog_version"),
            "layer": layer,
            "source_direction_layer": int(SOURCE_LAYER),
            "layer_mapping_note": "T4e 2026-12-18: HF hidden_states[20] == engine dump/steer layer 19",
            "layer_group": layer_group,
            "max_dirs": MAX_DIRS,
            "residual_norm_typical": residual,
            "engine_loadable": False,
            "preset_name": preset_name,
            "calibration_file": calibration_name,
        },
        "slots": {
            "positive": {word: int(slots[word]) for word in words},
            "negative": {word: int(slots[f"{word}_neg"]) for word in words},
            "neg_slot_base": NEG_SLOT_BASE,
        },
        "registry": {
            "dir_registry_sha256": registry_sha,
            "pairs": len(registry.pairs),
            "slots": len(registry.slots),
            "max_dirs": int(registry.max_dirs),
        },
        "calibration": calibration["gate"] | {"status": status, "reason": calibration["reason"]},
        "status": status,
        "injectable_directions": calibrated_count,
        "uncalibrated_directions": [
            row["dir_id"] for row in calibration["directions"] if not row["injectable"]
        ],
        "request_budget": {
            "max_dirs_per_request": MAX_DIRS_PER_REQUEST,
            "max_units": MAX_UNITS,
            "rule": (
                "select_for_request: 过滤 status!=calibrated → 按 (weight↓, dir_id↑) 排序 → "
                "逐方向取层（每层 1 unit；independent 2 unit）直到 16 方向 / 64 units 用尽"
            ),
        },
        "outputs": {key: str(path) for key, path in written.items()},
        "todos": [
            "行为层验收（106 词全量意图脑 A/B）通过前，106 方向保持 draft、injectable=false，不得 promote catalog",
            "TR-3.2 偏差：yearning 0.998989 < 0.999（1/106）；2026-12-19 人类裁决 A 仅接受 T3 边缘偏差并如实记录，不解除标定门槛",
            "其余 39 层未标定：引擎整表需 1..39 层方向，当前只有 engine layer 19（源 HF hidden_states[20]），engine_loadable=false",
            "T7 真机注入：需先生成编译单元（steer-json）再跑 A10，本脚本只提供方向表",
        ],
    }
    registration["outputs"]["registration"] = str(out / "registration.json")
    _write_json(out / "registration.json", registration)

    _log("INFO", f"注册完成 status={status} 方向={len(words)} slots={len(registry.slots)} "
                 f"sha={registry_sha[:12]}… residual={residual}")
    return registration


def apply_promotion(catalog_path: str | Path, calibration: Mapping[str, Any]) -> bool:
    """门槛通过时把对应词的 `status` 升为 `calibrated`（否则不动 catalog）。"""
    gate = calibration.get("gate") or {}
    if not gate.get("promotion_applied"):
        return False
    promoted = {
        row["dir_id"] for row in calibration.get("directions") or [] if row.get("injectable")
    }
    if not promoted:
        return False
    catalog = _load_json(catalog_path)
    changed = False
    for row in catalog.get("directions") or []:
        if str(row.get("dir_id")) in promoted and row.get("status") != "calibrated":
            row["status"] = "calibrated"
            row["calibrated_layer"] = int(row.get("layer") or CALIBRATED_LAYERS[0])
            changed = True
    if changed:
        _write_json(catalog_path, catalog)
        _log("INFO", f"catalog 已升级 {len(promoted)} 个方向为 calibrated")
    return changed


def _layer_group(layer: int) -> str:
    """层组（唯一真相源 = `profile.layer_types`）。"""
    from cx_steer.profiles import get_profile

    profile = get_profile("qwen3.6:35a3b")
    return "GDN" if int(profile.group_of(int(layer))) == 0 else "QSA"


def _num_layers(catalog: Mapping[str, Any]) -> int:
    from cx_steer.profiles import get_profile

    declared = catalog.get("num_layers")
    if isinstance(declared, int) and declared > 0:
        return declared
    return int(get_profile("qwen3.6:35a3b").num_layers)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="T5 方向注册（106 词全量，engine layer 19）")
    parser.add_argument("--out-dir", default=str(EMOTION_DIR))
    parser.add_argument("--catalog", default=str(CATALOG_PATH))
    parser.add_argument("--npz", default=str(NPZ_PATH))
    parser.add_argument("--verify", default=str(VERIFY_REPORT_PATH))
    parser.add_argument("--t4-report", default=str(T4_REPORT_PATH))
    parser.add_argument("--behavior-report", default=str(BEHAVIOR_REPORT_PATH))
    parser.add_argument("--residual-norm-typical", type=float, default=None)
    parser.add_argument("--preset-name", default=PRESET_NAME)
    parser.add_argument("--calibration-name", default=DEFAULT_CALIBRATION_NAME)
    parser.add_argument(
        "--promote",
        action="store_true",
        help="标定门槛通过时把 catalog 的 status 升为 calibrated（不通过则保持不变）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started = time.perf_counter()
    try:
        registration = register(
            out_dir=args.out_dir,
            catalog_path=args.catalog,
            npz_path=args.npz,
            verify_path=args.verify,
            t4_path=args.t4_report,
            behavior_report_path=args.behavior_report,
            residual_norm_typical=args.residual_norm_typical,
            preset_name=args.preset_name,
            calibration_name=args.calibration_name,
            promote=args.promote,
        )
    except Exception as exc:  # noqa: BLE001 - CLI 兜底
        _log("ERROR", f"注册失败：{exc}")
        return 2
    _log(
        "INFO",
        f"产物 {len(registration['outputs'])} 份 → {args.out_dir}；"
        f"injectable={registration['injectable_directions']}",
        started=started,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
