"""标定作业管理器：样本校验 → 独立引擎 probe → 离线标定 → 契约校验 → 注册 → 报告。

状态机（`job.json` 的 `state`，单向推进）：:

    queued → probing → calibrating → validating → done
                                       └──→ failed（带 error.code / error.message）

口径（写死）：
- 单作业串行：`max_jobs=1`（单卡 20GB 放不下两个引擎进程），单个 worker 线程 + 信号量双保险；
- 样本校验：正/负各 ≥`MIN_SAMPLES`、两侧去重后不重叠、总 token ≤ `MAX_TOKENS_TOTAL`；
- 作业 id = `<slug(name)>_<yyyymmddHHMMSS>`，产物目录 `<directions_dir>/<job_id>/`；
- 标定**复用** `tools/calibrate_from_residuals.py` 的算量（`load_dumps` / `direction` /
  `pole_direction` / `mean_group` / `separation` / `layer_stats`）与 `cx_steer` 的契约产物
  （`build_calib_json` / `calibrate_tau` / `build_compat` / `load_pairs` / `default_mapping_ga`）；
- τ 口径与 `calibrate_from_residuals.calibrate()` 一致：`τ_g = max(0, p99(|⟨h, â⟩ − p̄|))`，
  GDN / QSA 两桶各自取 p99；某桶无样本 → `contract_error`（不静默造 τ）；
- `validate_calib` / `validate_compat` / `load_pairs` 任一失败 → `failed(contract_error)`；
- KL 对拍失败（引擎子进程问题）不阻断注册，记为 `metrics.kl.error` 并在报告「已知限制」里披露；
- `job.json` 每次状态变更原子写（临时文件 + `os.replace`）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from . import probe_runner, reports
from cx_steer._atomic import replace_with_retry
from .config import CalibConfig
from .registry import Registry

#: 仓库根（`cx_calib/jobs.py` → `cx_calib` → `<root>`）
REPO_ROOT: Path = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:  # pragma: no cover - 正常安装下已存在
    sys.path.insert(0, str(REPO_ROOT))

TOOLS_DIR: Path = REPO_ROOT / "tools"

from cx_steer.calib import build_calib_json, calibrate_tau, validate_calib  # noqa: E402
from cx_steer.canonical import file_sha256  # noqa: E402
from cx_steer.compat import build_compat, validate_compat  # noqa: E402
from cx_steer.compiler import CompileRequest, DirCoeff, LayerDirs, SteerCompiler  # noqa: E402
from cx_steer.errors import ContractError  # noqa: E402
from cx_steer.ids import MAX_DIRS as PROTOCOL_MAX_DIRS
from cx_steer.ids import dir_registry_sha256, load_pairs, resolve_max_dirs  # noqa: E402
from cx_steer.presets import (  # noqa: E402
    default_mapping_ga,
    first_preset,
    load_presets,
    mapping_ga_sha256,
)
from cx_steer.profiles import get_profile  # noqa: E402
from cx_steer.types import GROUP_NAME, CalibData, CalibLayer, ModelProfile  # noqa: E402

#: 正/负样本各侧最小条数
MIN_SAMPLES = 4

#: 单作业总 token 上限
MAX_TOKENS_TOTAL = 8192

#: 方向槽位上界（= `cx_steer.ids.MAX_DIRS` 协议上界 256；旧产物声明 `max_dirs=16` 时只收紧）
MAX_DIRS = PROTOCOL_MAX_DIRS

#: 每条 probe 取尾部 token 数（与 `calibrate_from_residuals.TAIL_TOKENS` 一致）
TAIL_TOKENS = 16

#: 缺省注入系数（与 spec 的请求默认值一致）
DEFAULT_ALPHA_NORM = 0.02
DEFAULT_G_RAW = 1.0
DEFAULT_KAPPA = 0.8

#: KL 对拍的 decode 步数
DECODE_STEPS = 8

#: 8 件契约产物（`manifest.json` 不在内，`calibrate_from_residuals` 同口径）
ARTIFACT_FILES: tuple[str, ...] = (
    "pairs.json",
    "calib.json",
    "axes.json",
    "mapping_GA.json",
    "compat.json",
    "presets.json",
    "steer_vectors.json",
    "report.json",
)

#: 作业状态（单向推进，`failed` 为终态）
JOB_STATES: tuple[str, ...] = ("queued", "probing", "calibrating", "validating", "done", "failed")

#: 作业 id 白名单（防目录穿越）
JOB_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_]*$")

#: 本作业产出的方向预设（`presets.json`；epsilon 取验收档 0.05 / 0.07）
PRESETS_DOC: dict[str, Any] = {
    "presets": [
        {
            "name": "custom_default",
            "version": 12,
            "k_add": 1.0,
            "epsilon": {"GDN": 0.05, "QSA": 0.07},
        }
    ],
    "agents": [{"agent_id": 1, "preset": "custom_default", "auto_authorize": False}],
}

_CALIBRATOR: Any = None


# --------------------------------------------------------------------------
# 异常
# --------------------------------------------------------------------------
class JobRejected(Exception):
    """提交期拒绝（不入队、不启动引擎）。

    Attributes:
        code: 机器码（`insufficient_samples` / `duplicate_samples` / `too_many_tokens` /
            `slot_conflict` / `invalid_request` / `invalid_layers` / `encode_failed`）。
        message: 中文说明（直接给调用方）。
        status: 对应 HTTP 状态码。
    """

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status


class JobError(Exception):
    """作业执行期失败（落进 `job.json.error`）。

    Attributes:
        code: 机器码（`contract_error` / `probe_failed` / `internal_error` / ...）。
        message: 中文说明。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def now_iso() -> str:
    """UTC 时间戳（秒级，带偏移）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(name: str) -> str:
    """人类可读名 → 文件名安全的 slug（纯中文名时退回 `d<md5前6位>`）。"""
    base = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    if base:
        return base
    return "d" + hashlib.md5(name.strip().encode("utf-8")).hexdigest()[:6]


def _rel(path: str | Path, root: str | Path) -> str:
    """把绝对路径转成相对仓库根的 POSIX 路径（不在根下则原样返回）。"""
    target = Path(path).resolve()
    base = Path(root).resolve()
    try:
        return target.relative_to(base).as_posix()
    except ValueError:
        return target.as_posix()


def _write_json(path: str | Path, document: Any) -> Path:
    """普通写 JSON（产物文件；`job.json` 用 `_atomic_write_json`）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def _atomic_write_json(path: str | Path, document: Any) -> Path:
    """同目录临时文件 + `os.replace` 原子写（失败不改目标文件）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace_with_retry(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def _unit(vec: np.ndarray) -> np.ndarray:
    """单位化（范数非法时抛 `ValueError`，由调用方转 `contract_error`）。"""
    norm = float(np.linalg.norm(vec))
    if not math.isfinite(norm) or norm <= 0.0:
        raise ValueError(f"向量范数非法: {norm!r}")
    return vec / norm


def _finite(value: Any, field: str) -> float:
    """校验为有限浮点（非有限一律 `JobRejected`）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JobRejected("invalid_request", f"{field} 必须是数值，实际 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise JobRejected("invalid_request", f"{field} 必须是有限数值，实际 {value!r}")
    return number


def resolve_slot_limit(declared: Any = None) -> int:
    """解析槽位上界：缺省 `MAX_DIRS`（256）；`max_dirs` 声明只收紧上界，永不放大。

    旧产物（`steer_vectors.json` / `pairs.json`）声明 `max_dirs=16` 时，作业仍按 16 分配，
    因此旧 16 作业的槽位口径逐字节不变；只有未声明时才用协议上界 256。

    Args:
        declared: 请求或旧产物里的 `max_dirs` 声明；`None` 表示未声明。

    Returns:
        实际可用的槽位上界（落在 `[1, MAX_DIRS]`）。

    Raises:
        JobRejected: 声明不是整数，或落在 `[1, MAX_DIRS]` 之外（`invalid_request`）。
    """
    if declared is None:
        return MAX_DIRS
    try:
        return min(MAX_DIRS, resolve_max_dirs({"max_dirs": declared}))
    except ContractError as exc:
        raise JobRejected("invalid_request", f"max_dirs 非法：{exc}") from exc


def resolve_layers(profile: ModelProfile, layers: Any) -> list[int]:
    """解析 `layers`：`"all"` = 1..num_layers−1；也可传显式层号数组（递增去重）。"""
    if layers is None or layers == "all":
        return list(range(1, profile.num_layers))
    if isinstance(layers, str) or not isinstance(layers, (list, tuple)):
        raise JobRejected("invalid_layers", f"layers 必须是 'all' 或整数数组，实际 {layers!r}")
    picked: list[int] = []
    for raw in layers:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise JobRejected("invalid_layers", f"层号必须是整数，实际 {raw!r}")
        if not 0 < raw < profile.num_layers:
            raise JobRejected(
                "invalid_layers",
                f"层号 {raw} 越界（允许 1..{profile.num_layers - 1}；layer 0 无方向）",
            )
        if raw not in picked:
            picked.append(raw)
    if not picked:
        raise JobRejected("invalid_layers", "layers 不能是空数组")
    missing = [
        name
        for group, name in ((0, "GDN(linear)"), (1, "QSA(full)"))
        if not any(int(profile.group_of(layer)) == group for layer in picked)
    ]
    if missing:
        raise JobRejected(
            "invalid_layers",
            f"所选层缺少 {('、'.join(missing))} 组样本；τ 标定要求 GDN/QSA 两组均有覆盖"
            "（请使用 layers='all' 或同时选择两组的层号）",
        )
    return sorted(picked)


def _normalize_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """请求体规范化 + 样本校验（拒绝即 `JobRejected`，不产生作业目录）。"""
    if not isinstance(spec, Mapping):
        raise JobRejected("invalid_request", "请求体必须是 JSON 对象")

    name = spec.get("name")
    if not isinstance(name, str) or not name.strip():
        raise JobRejected("invalid_request", "name 必须是非空字符串")

    def _texts(field: str) -> list[str]:
        raw = spec.get(field)
        if not isinstance(raw, (list, tuple)) or not all(isinstance(item, str) for item in raw):
            raise JobRejected("invalid_request", f"{field} 必须是字符串数组")
        values = [item.strip() for item in raw]
        if any(not item for item in values):
            raise JobRejected("invalid_request", f"{field} 含空白样本")
        return values

    pos = _texts("pos")
    neg = _texts("neg")
    if len(pos) < MIN_SAMPLES or len(neg) < MIN_SAMPLES:
        raise JobRejected(
            "insufficient_samples",
            f"正/负样本各需 ≥{MIN_SAMPLES} 条，实得 pos={len(pos)} neg={len(neg)}",
        )
    if len(set(pos)) != len(pos) or len(set(neg)) != len(neg):
        raise JobRejected("duplicate_samples", "同一侧存在重复样本（去重后条数不足）")
    overlap = set(pos) & set(neg)
    if overlap:
        raise JobRejected(
            "duplicate_samples",
            f"正负样本重叠 {len(overlap)} 条：同一文本不能同时作正极与负极",
        )

    slot = spec.get("slot")
    if slot is not None and (isinstance(slot, bool) or not isinstance(slot, int)):
        raise JobRejected("invalid_request", f"slot 必须是整数，实际 {slot!r}")

    #: 槽位上界：请求可声明 `max_dirs` 兼容旧 16 作业，但声明只能收紧（见 `resolve_slot_limit`）
    max_dirs = resolve_slot_limit(spec.get("max_dirs"))

    alpha_norm = _finite(spec.get("alpha_norm", DEFAULT_ALPHA_NORM), "alpha_norm")
    g_raw = _finite(spec.get("g_raw", DEFAULT_G_RAW), "g_raw")
    kappa = _finite(spec.get("kappa", DEFAULT_KAPPA), "kappa")
    if alpha_norm < 0.0:
        raise JobRejected("invalid_request", f"alpha_norm 必须 ≥0，实际 {alpha_norm}")
    if g_raw <= 0.0:
        raise JobRejected("invalid_request", f"g_raw 必须 >0，实际 {g_raw}")
    if not 0.0 <= kappa <= 1.0:
        raise JobRejected("invalid_request", f"kappa 必须在 [0,1]，实际 {kappa}")

    return {
        "name": name.strip(),
        "pos": pos,
        "neg": neg,
        "slot": slot,
        "max_dirs": max_dirs,
        "layers": spec.get("layers", "all"),
        "alpha_norm": alpha_norm,
        "g_raw": g_raw,
        "kappa": kappa,
    }


def _load_calibrator() -> Any:
    """惰性 import `tools/calibrate_from_residuals.py`（复用其算量，不 subprocess）。"""
    global _CALIBRATOR
    if _CALIBRATOR is None:
        tools = str(TOOLS_DIR)
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import calibrate_from_residuals as calibrator  # noqa: PLC0415 - 惰性 import

        _CALIBRATOR = calibrator
    return _CALIBRATOR


def _calib_data(profile: ModelProfile, payload: Mapping[str, Any]) -> CalibData:
    """`calib.json` → `CalibData`（层组一律以 profile 为权威）。"""
    raw_layers = payload.get("layers")
    if not isinstance(raw_layers, Mapping):
        raise JobError("contract_error", "calib.json 缺少 layers 映射")
    layers: dict[int, CalibLayer] = {}
    for key, item in raw_layers.items():
        layer = int(key)
        layers[layer] = CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=float(item["p_bar"]),
            h_norm=float(item["h_norm"]),
            sigma=float(item["sigma"]),
            read_gate_stats=item.get("read_gate_stats"),
            write_gate_stats=item.get("write_gate_stats"),
        )
    return CalibData(
        layers=layers,
        tau_gdn=float(payload.get("tau_gdn", 0.0)),
        tau_qsa=float(payload.get("tau_qsa", 0.0)),
        tau_calib_meta=dict(payload.get("tau_calib_meta") or {}),
        tau_calib_meta_sha256=str(payload.get("tau_calib_meta_sha256") or ""),
    )


# --------------------------------------------------------------------------
# 标定装配（8 件产物）
# --------------------------------------------------------------------------
def calibrate_direction(
    *,
    dump_dir: str | Path,
    out_dir: str | Path,
    profile: ModelProfile,
    pos_id: str,
    neg_id: str,
    slot_pos: int,
    slot_neg: int,
    pair_id: str,
    layers: Sequence[int],
    slug: str,
    manifest: Mapping[str, Any],
    seed: int = 20261205,
    max_dirs: int = MAX_DIRS,
) -> dict[str, Any]:
    """残差 dump → 方向产物目录（8 件 + `manifest.json`），并做契约自检。

    Args:
        dump_dir: `run_probe` 产出的残差目录（`<job>/.dump`）。
        out_dir: 产物目录（`<directions_dir>/<job_id>`）。
        profile: 模型档案（架构唯一真相源）。
        pos_id / neg_id: 方向 id（`custom_<slug>_pos` / `custom_<slug>_neg`）。
        slot_pos / slot_neg: 两个方向的注入槽位（互不相同、< `MAX_DIRS`）。
        pair_id: `pairs.json` 的配对名（`custom_<slug>`）。
        layers: 参与标定的层号（递增）。
        slug: 作业 slug（产物文件命名与溯源）。
        manifest: `probe_manifest.json`（需含 `chat_template_sha256`）。
        seed: 引擎方向表的 `seed` 字段（仅溯源）。
        max_dirs: 产物声明的槽位上界（缺省 `MAX_DIRS`；旧 16 作业传 16，只收紧不放大）。

    Returns:
        `{"files", "manifest_sha256", "layers", "quality", "tau", "target_layer",
        "contract_hashes", "compat_sha256"}`。

    Raises:
        JobError: dump 缺失/形状不符，或契约自检失败（`contract_error`）。
    """
    cal = _load_calibrator()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    picked = sorted({int(layer) for layer in layers})
    if not picked:
        raise JobError("contract_error", "标定层集合为空")
    target_layer = 31 if 31 in picked else picked[-1]

    try:
        dumps = cal.load_dumps(str(dump_dir))
        pos_names = sorted(name for name in dumps if name.startswith("pos_"))
        neg_names = sorted(name for name in dumps if name.startswith("neg_"))
        if not pos_names or not neg_names:
            raise JobError(
                "contract_error",
                f"dump 分组为空（pos={len(pos_names)} neg={len(neg_names)}），请检查 probe TSV",
            )
        if len(dumps) != len(pos_names) + len(neg_names):
            raise JobError("contract_error", f"dump 出现无法归组的名目：{sorted(dumps)}")

        # 对照轴 = unit(mean(pos) − mean(neg))：只用于可分性统计与 τ 投影（不注入）
        axis = cal.direction(dumps, pos_names, neg_names, TAIL_TOKENS)
        center = cal.mean_group(dumps, list(dumps), TAIL_TOKENS)
        pos_mean = cal.mean_group(dumps, pos_names, TAIL_TOKENS)
        neg_mean = cal.mean_group(dumps, neg_names, TAIL_TOKENS)
        # 每极各自相对语料质心（mode=independent 的口径）：均衡语料下两极天然反向（cos≈−1），
        # 非均衡时才会出现明显夹角；`a−b` 单轴口径不在此列
        vector_pos = cal.pole_direction(center, pos_mean)
        vector_neg = cal.pole_direction(center, neg_mean)

        separability = cal.separation(
            dumps, pos_names, neg_names, axis, TAIL_TOKENS, picked
        )
        stats, projections = cal.layer_stats(dumps, axis, picked, TAIL_TOKENS)

        q_by_group: dict[int, list[float]] = {0: [], 1: []}
        for layer in picked:
            group = int(profile.group_of(layer))
            q_by_group[group].extend(
                np.abs(projections[layer] - stats[layer].p_bar).tolist()
            )
        tau_gdn, tau_qsa, tau_meta, tau_sha = calibrate_tau(
            profile, q_by_group, model_key=profile.key
        )

        calib_layers = {
            layer: CalibLayer(
                layer=layer,
                group=int(profile.group_of(layer)),
                p_bar=stats[layer].p_bar,
                h_norm=stats[layer].h_norm,
                sigma=stats[layer].sigma,
            )
            for layer in picked
        }
        calib = build_calib_json(profile, calib_layers, tau_gdn, tau_qsa, tau_meta, tau_sha)
        validate_calib(profile, calib)

        hidden = int(profile.hidden_size)
        axis_rows: dict[str, list[float]] = {"0": [0.0] * hidden}
        axis_tensors: list[list[float]] = []
        for layer in range(1, profile.num_layers):
            row = [float(value) for value in np.asarray(axis[layer], dtype=np.float32)]
            axis_rows[str(layer)] = row
            axis_tensors.append(row)

        axes_doc = {
            "schema_version": 1,
            "model_key": profile.key,
            "num_layers": profile.num_layers,
            "hidden_size": hidden,
            "source": "candidate residual dumps（cx_calib 自定义方向标定）",
            "definition": (
                "custom_axis[ℓ] = unit(mean(h | 正极样本) − mean(h | 负极样本))，"
                "逐层单位化；layer 0 无方向、零行不进哈希"
            ),
            "layer0": "zero_row（不参与哈希，仅 compat 表语义）",
            "layers": axis_rows,
        }

        def _slot_rows(vector: np.ndarray) -> dict[str, list[float]]:
            rows: dict[str, list[float]] = {"0": [0.0] * hidden}
            for layer in range(1, profile.num_layers):
                rows[str(layer)] = [
                    float(value) for value in np.asarray(vector[layer], dtype=np.float32)
                ]
            return rows

        vectors_doc = {
            "hidden": hidden,
            "num_layers": profile.num_layers,
            "max_dirs": int(max_dirs),
            "model": profile.model_tag,
            "seed": int(seed),
            "source": "candidate residual dumps（cx_calib 自定义方向标定）",
            "directions": {
                str(int(slot_pos)): _slot_rows(vector_pos),
                str(int(slot_neg)): _slot_rows(vector_neg),
            },
            "assistant_axis": axis_rows,
        }

        cos_values = [
            float(
                np.dot(
                    _unit(pos_mean[layer] - center[layer]),
                    _unit(neg_mean[layer] - center[layer]),
                )
            )
            for layer in picked
        ]
        cos_pos_neg = float(np.mean(cos_values))

        pairs_doc: dict[str, Any] = {
            "version": 1,
            # 声明上界让旧 16 作业保持 16（加载侧只收紧），新作业为 256
            "max_dirs": int(max_dirs),
            "slots": {pos_id: int(slot_pos), neg_id: int(slot_neg)},
            pair_id: {
                "a": pos_id,
                "b": neg_id,
                "cos": cos_pos_neg,
                "mode": "independent",
                "layer_group": GROUP_NAME[int(profile.group_of(target_layer))],
            },
        }

        axes_path = _write_json(out / "axes.json", axes_doc)
        calib_path = _write_json(out / "calib.json", calib)
        pairs_path = _write_json(out / "pairs.json", pairs_doc)
        registry_ids = load_pairs(json.loads(pairs_path.read_text(encoding="utf-8")))
        dir_sha = dir_registry_sha256(registry_ids)

        mapping = default_mapping_ga()
        _write_json(out / "mapping_GA.json", mapping)
        mapping_sha = mapping_ga_sha256(mapping)

        chat_template_sha = str(manifest.get("chat_template_sha256") or "")
        if len(chat_template_sha) != 64:
            raise JobError(
                "contract_error",
                f"probe_manifest.chat_template_sha256 非法：{chat_template_sha!r}（不允许占位零串）",
            )
        compat = build_compat(
            profile,
            projection_path="B_uniform",
            chat_template_sha256=chat_template_sha,
            dir_registry_sha256=dir_sha,
            mapping_GA_sha256=mapping_sha,
            axis_tensors=axis_tensors,
            tau_gdn=float(tau_gdn),
            tau_qsa=float(tau_qsa),
            tau_calib_meta_sha256=str(tau_sha),
        )
        validate_compat(
            compat,
            profile,
            dir_registry_sha256=dir_sha,
            mapping_GA_sha256=mapping_sha,
            axis_tensors=axis_tensors,
            tau_gdn=float(tau_gdn),
            tau_qsa=float(tau_qsa),
            tau_calib_meta_sha256=str(tau_sha),
        )
        _write_json(out / "compat.json", compat)
        _write_json(out / "presets.json", PRESETS_DOC)
        _write_json(out / "steer_vectors.json", vectors_doc)

        layer_rows = {
            str(layer): {
                "group": GROUP_NAME[int(profile.group_of(layer))],
                "p_bar": float(stats[layer].p_bar),
                "sigma": float(stats[layer].sigma),
                "h_norm": float(stats[layer].h_norm),
                "tau": float(tau_gdn if int(profile.group_of(layer)) == 0 else tau_qsa),
            }
            for layer in picked
        }
        report_doc = {
            "schema_version": 1,
            "generated_at": now_iso(),
            "model_key": profile.key,
            "model_tag": profile.model_tag,
            "job_slug": slug,
            "dump_dir": str(dump_dir),
            "probe_count": len(dumps),
            "tail_tokens": TAIL_TOKENS,
            "layers": layer_rows,
            "tau_definition": "tau_g = max(0, p99(|⟨h, â⟩ − p̄|))，组内合并；与 kernel δ=max(q−τ,0) 同量纲",
            "tau_gdn": float(tau_gdn),
            "tau_qsa": float(tau_qsa),
            "tau_calib_meta_sha256": str(tau_sha),
            "directions": {
                "pos": {"id": pos_id, "slot": int(slot_pos)},
                "neg": {"id": neg_id, "slot": int(slot_neg)},
                "pair_id": pair_id,
                "cos_pos_neg": cos_pos_neg,
                "d_prime": float(separability["d_prime"]),
                "auc": float(separability["auc"]),
                "target_layer": int(target_layer),
                "definition": "v_pos/neg = unit(mean(该极) − 语料质心)；cos 与 d'/auc 沿对照轴 (pos−neg) 统计",
            },
            "contract_hashes": {
                "dir_registry_sha256": dir_sha,
                "mapping_GA_sha256": mapping_sha,
                "assistant_axis_sha256": str(compat["assistant_axis_sha256"]),
                "compat_sha256": str(compat["sha256"]),
                "tau_calib_meta_sha256": str(tau_sha),
            },
        }
        _write_json(out / "report.json", report_doc)

        for rel in ARTIFACT_FILES:
            if not (out / rel).is_file():
                raise JobError("contract_error", f"产物缺失：{rel}")
        files = [
            {
                "path": rel,
                "sha256": file_sha256(str(out / rel)),
                "bytes": (out / rel).stat().st_size,
            }
            for rel in ARTIFACT_FILES
        ]
        manifest_doc = {
            "schema_version": 1,
            "model_key": profile.key,
            "model_tag": profile.model_tag,
            "seed": int(seed),
            "generated_at": report_doc["generated_at"],
            "source": "candidate residual dumps",
            "probe_manifest": {
                "path": str(out / "probe_manifest.json"),
                "sha256": (
                    file_sha256(str(out / "probe_manifest.json"))
                    if (out / "probe_manifest.json").is_file()
                    else ""
                ),
            },
            "file_count": len(ARTIFACT_FILES),
            "excludes": ["manifest.json"],
            "contract_hashes": report_doc["contract_hashes"],
            "files": files,
        }
        manifest_path = _write_json(out / "manifest.json", manifest_doc)
    except JobError:
        raise
    except (ContractError, ValueError, KeyError, TypeError, OSError) as exc:
        raise JobError("contract_error", f"标定失败：{type(exc).__name__}: {exc}") from exc

    return {
        "files": list(ARTIFACT_FILES),
        "manifest_sha256": file_sha256(str(manifest_path)),
        "layers": layer_rows,
        "quality": {
            "cos_pos_neg": cos_pos_neg,
            "d_prime": float(separability["d_prime"]),
            "auc": float(separability["auc"]),
        },
        "tau": {
            "gdn": float(tau_gdn),
            "qsa": float(tau_qsa),
            "meta_sha256": str(tau_sha),
        },
        "target_layer": int(target_layer),
        "contract_hashes": report_doc["contract_hashes"],
        "compat_sha256": str(compat["sha256"]),
        "probe_count": len(dumps),
    }


# --------------------------------------------------------------------------
# KL 对拍
# --------------------------------------------------------------------------
def _logits_matrix(payload: bytes, vocab: int) -> np.ndarray:
    """logits dump（f32 `[steps][vocab]`）→ float64 二维矩阵。"""
    if vocab <= 0:
        raise ValueError(f"vocab 必须为正，实际 {vocab}")
    flat = np.frombuffer(payload, dtype=np.float32)
    if flat.size == 0 or flat.size % vocab != 0:
        raise ValueError(f"logits dump 字节数 {len(payload)} 不是 vocab={vocab} 的整数倍")
    return flat.reshape(-1, vocab).astype(np.float64)


def _log_softmax(row: np.ndarray) -> np.ndarray:
    shifted = row - row.max()
    return shifted - math.log(float(np.exp(shifted).sum()))


def diff_logits(
    identity: bytes, steered: bytes, *, vocab: int, steps: int
) -> dict[str, Any]:
    """恒等 vs 注入两份 logits dump → KL / JS / max|Δlogit| / top-1 翻转。

    Args:
        identity: 恒等基线 dump 字节（`run_logits(..., steer_line=None)`）。
        steered: 注入后 dump 字节。
        vocab: 词表大小（profile.vocab_size）。
        steps: 期望的 decode 步数。

    Returns:
        `{"vocab","steps","rows":[{"pos","phase","kl","kl_reverse","js",
        "max_abs_dlogit","top1_identity","top1_steer","bitwise_identical"}],
        "summary": {"max_kl_decode","max_js_decode","max_abs_dlogit_decode","top1_flips",
        "pos0_bitwise_identical"}}`。
    """
    before = _logits_matrix(identity, vocab)
    after = _logits_matrix(steered, vocab)
    count = min(len(before), len(after), int(steps) if steps > 0 else len(before))
    if count <= 0:
        raise ValueError("logits dump 步数为 0")
    rows: list[dict[str, Any]] = []
    flips = 0
    for pos in range(count):
        log_a = _log_softmax(before[pos])
        log_b = _log_softmax(after[pos])
        prob_a = np.exp(log_a)
        prob_b = np.exp(log_b)
        mixed = 0.5 * (prob_a + prob_b)
        log_mixed = np.log(mixed)
        kl_ab = float(np.sum(prob_a * (log_a - log_b)))
        kl_ba = float(np.sum(prob_b * (log_b - log_a)))
        js = 0.5 * float(np.sum(prob_a * (log_a - log_mixed))) + 0.5 * float(
            np.sum(prob_b * (log_b - log_mixed))
        )
        top_a = int(before[pos].argmax())
        top_b = int(after[pos].argmax())
        if top_a != top_b:
            flips += 1
        rows.append(
            {
                "pos": pos,
                "phase": "prompt" if pos == 0 else "decode",
                "kl": kl_ab,
                "kl_reverse": kl_ba,
                "js": js,
                "max_abs_dlogit": float(np.abs(before[pos] - after[pos]).max()),
                "top1_identity": top_a,
                "top1_steer": top_b,
                "bitwise_identical": bool(
                    before[pos].tobytes() == after[pos].tobytes()
                ),
            }
        )
    decode_rows = [row for row in rows if row["phase"] == "decode"] or rows
    return {
        "vocab": int(vocab),
        "steps": count,
        "rows": rows,
        "summary": {
            "max_kl_decode": max(row["kl"] for row in decode_rows),
            "max_js_decode": max(row["js"] for row in decode_rows),
            "max_abs_dlogit_decode": max(row["max_abs_dlogit"] for row in decode_rows),
            "top1_flips": flips,
            "pos0_bitwise_identical": bool(rows[0]["bitwise_identical"]),
        },
    }


def _steer_line_doc(profile: ModelProfile, compiled: Any) -> dict[str, Any]:
    """把 `CompiledSteer` 序列化成引擎 `STEER {...}` 的 JSON 负载（15 字段 unit）。"""
    units: list[dict[str, Any]] = []
    for unit in compiled.units:
        values = {
            "layer": int(unit.layer),
            "dir_slot": int(unit.dir_slot),
            "layer_group": int(unit.layer_group),
            "alpha_abs": float(unit.alpha_abs),
            "g": float(unit.g),
            "g_raw": None if math.isnan(float(unit.g_raw)) else float(unit.g_raw),
            "p_bar": float(unit.p_bar),
            "inv_sigma": float(unit.inv_sigma),
            "clamp_lo": float(unit.clamp_lo),
            "clamp_hi": float(unit.clamp_hi),
            "write_weight": [float(value) for value in unit.write_weight],
            "unit_role": int(unit.unit_role),
            "flags": int(unit.flags),
            "pair_mode": int(unit.pair_mode),
            "opp_unit_index": int(unit.opp_unit_index),
        }
        for key in ("alpha_abs", "g", "p_bar", "inv_sigma", "clamp_lo", "clamp_hi"):
            if not math.isfinite(values[key]):
                raise JobError(
                    "contract_error", f"unit 字段 {key} 非有限（{values[key]!r}），无法写 STEER 行"
                )
        units.append(values)
    return {
        "v": 1,
        "request_id": int(compiled.spec.request_id),
        "enabled": bool(compiled.spec.enabled),
        "n_streams": int(profile.n_streams),
        "hidden": int(profile.hidden_size),
        "epsilon": [float(value) for value in compiled.spec.epsilon],
        "units": units,
        "omega_tilde_layer": [
            [float(value) for value in row] for row in compiled.omega_tilde_layer
        ],
        "tau_layer": [float(value) for value in compiled.tau_layer],
        "audit": {"enabled": True, "max_units": 64, "max_tokens": 4096},
    }


# --------------------------------------------------------------------------
# 作业管理器
# --------------------------------------------------------------------------
class JobManager:
    """标定作业管理器（单作业串行，状态落 `<directions_dir>/<job_id>/job.json`）。

    Args:
        config: 服务配置（路径字段会被 `resolve()`）。
        registry: 方向注册表。
        profile: 模型档案；`None` 时取生产档案 `qwen3.6-35b-a3b`（测试可注入小档案）。
        encoder: 编码函数 `(pos, neg) -> [(name, ids)]`；`None` 用 `probe_runner.encode_samples`。
        max_jobs: 并发上限；`None` 取 `config.max_jobs`（单卡环境固定 1）。
    """

    def __init__(
        self,
        config: CalibConfig,
        registry: Registry,
        *,
        profile: ModelProfile | None = None,
        encoder: Callable[[list[str], list[str]], list[tuple[str, list[int]]]] | None = None,
        max_jobs: int | None = None,
    ) -> None:
        self.config = config.resolve()
        self.registry = registry
        self.profile = profile if profile is not None else get_profile("qwen3.6:35a3b")
        self.max_jobs = int(max_jobs if max_jobs is not None else self.config.max_jobs)
        if self.max_jobs < 1:
            raise ValueError(f"max_jobs 必须 ≥1，实际 {self.max_jobs}")
        self._encoder = encoder
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        #: 已提交但尚未注册终态的作业所占用的槽位（防止 queued/running 并发分配重叠）
        self._reserved_slots: set[int] = set()
        self._sem = threading.Semaphore(self.max_jobs)
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._workers: list[threading.Thread] = []
        self._workers_lock = threading.Lock()

    # ------------------------------------------------------------ 路径与日志
    def _job_dir(self, job_id: str) -> Path:
        return self.config.directions_dir / job_id

    def _log_path(self, job: Mapping[str, Any]) -> Path:
        return self.config.reports_dir / f"calib_job_{job['id']}.log"

    # ---------------------------------------------------------------- 提交
    def submit(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        """提交入口：整个校验/分配/登记过程串行化，避免并发请求拿到同一 job id 或槽位。

        `self._lock` 是 RLock，内部 `_jobs`/`_reserved_slots` 的加锁可重入；
        若提交在预留槽位后抛错，回滚本次新增预留，防止泄漏。
        """
        with self._lock:
            before_slots = set(self._reserved_slots)
            before_jobs = set(self._jobs)
            try:
                return self._submit_locked(spec)
            except BaseException:
                self._reserved_slots.difference_update(self._reserved_slots - before_slots)
                for new_id in set(self._jobs) - before_jobs:
                    self._jobs.pop(new_id, None)
                raise

    def _submit_locked(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        """校验并提交一个标定作业（调用方必须持有 `self._lock`），返回作业文档。

        Raises:
            JobRejected: 样本不足/重复/超长、slot 冲突、请求体非法（`code` 见类说明）。
        """
        payload = _normalize_spec(spec)
        layers = resolve_layers(self.profile, payload["layers"])
        samples = self._encode(payload["pos"], payload["neg"])
        tokens = [len(ids) for _, ids in samples]
        tokens_total = int(sum(tokens))
        if tokens_total > MAX_TOKENS_TOTAL:
            raise JobRejected(
                "too_many_tokens",
                f"总 token {tokens_total} 超过上限 {MAX_TOKENS_TOTAL}（请裁剪样本或减少条数）",
            )
        slot_pos, slot_neg = self._allocate_slots(payload["slot"], payload["max_dirs"])
        job_id, slug = self._new_job_id(payload["name"])
        job_dir = self._job_dir(job_id)

        created = now_iso()
        job: dict[str, Any] = {
            "id": job_id,
            "name": payload["name"],
            "slug": slug,
            "model": self.profile.key,
            "state": "queued",
            "created_at": created,
            "updated_at": created,
            "started_at": None,
            "finished_at": None,
            "request": {
                "name": payload["name"],
                "slot": payload["slot"],
                "max_dirs": int(payload["max_dirs"]),
                "layers": payload["layers"],
                "alpha_norm": payload["alpha_norm"],
                "g_raw": payload["g_raw"],
                "kappa": payload["kappa"],
            },
            "samples": {
                "pos_count": len(payload["pos"]),
                "neg_count": len(payload["neg"]),
                "tokens_total": tokens_total,
                "tokens_max": int(max(tokens)) if tokens else 0,
                "rows": [
                    {"name": name, "tokens": int(count)}
                    for (name, _), count in zip(samples, tokens)
                ],
                "pos_sha256": hashlib.sha256(
                    "\n".join(payload["pos"]).encode("utf-8")
                ).hexdigest(),
                "neg_sha256": hashlib.sha256(
                    "\n".join(payload["neg"]).encode("utf-8")
                ).hexdigest(),
            },
            "direction_ids": {"pos": f"custom_{slug}_pos", "neg": f"custom_{slug}_neg"},
            "slot": int(slot_pos),
            "slot_neg": int(slot_neg),
            "layers": list(layers),
            "stage": None,
            "stage_detail": None,
            "stages": [],
            "error": None,
            "artifacts": {
                "dir": _rel(job_dir, self.config.root),
                "files": [],
                "manifest_sha256": None,
            },
            "dump_dir": _rel(job_dir / ".dump", self.config.root),
            "metrics": {},
            "report": {},
            "_samples": samples,
            "_steer_ids": list(samples[0][1]) if samples else [],
        }
        with self._lock:
            self._jobs[job_id] = job
            self._reserved_slots.update((int(slot_pos), int(slot_neg)))
        _atomic_write_json(job_dir / "job.json", self._public(job))
        probe_runner.log_line(
            self._log_path(job),
            "INFO",
            f"作业 {job_id} 入队：pos={len(payload['pos'])} neg={len(payload['neg'])} "
            f"tokens={tokens_total} slot=({slot_pos},{slot_neg})",
        )
        self._enqueue(job_id)
        return self._public(job)

    def get(self, job_id: str) -> dict[str, Any] | None:
        """按 id 读作业文档；不存在或 id 非法返回 `None`。"""
        if not JOB_ID_PATTERN.match(job_id or ""):
            return None
        path = self._job_dir(job_id) / "job.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def list(self) -> list[dict[str, Any]]:
        """全部作业（按创建时间升序；无作业时为空列表）。"""
        root = self.config.directions_dir
        rows: list[dict[str, Any]] = []
        if root.is_dir():
            for child in sorted(root.iterdir()):
                if child.is_dir() and (child / "job.json").is_file():
                    document = self.get(child.name)
                    if document is not None:
                        rows.append(document)
        return sorted(rows, key=lambda row: (row.get("created_at") or "", row.get("id") or ""))

    def wait(self, job_id: str, timeout: float = 60.0, interval: float = 0.05) -> dict[str, Any]:
        """轮询直到作业进入 `done` / `failed`（超时后返回最后一次快照）。"""
        deadline = time.monotonic() + float(timeout)
        snapshot: dict[str, Any] = {}
        while time.monotonic() < deadline:
            document = self.get(job_id)
            if document is None:
                raise KeyError(job_id)
            snapshot = document
            if document.get("state") in ("done", "failed"):
                return document
            time.sleep(interval)
        return snapshot

    # ---------------------------------------------------------------- 校验
    def _encode(self, pos: list[str], neg: list[str]) -> list[tuple[str, list[int]]]:
        """编码样本；tokenizer 不可用时转 `JobRejected(encode_failed)`。"""
        try:
            if self._encoder is not None:
                return list(self._encoder(pos, neg))
            return probe_runner.encode_samples(pos, neg, self.config.tokenizer)
        except JobRejected:
            raise
        except probe_runner.ProbeError as exc:
            raise JobRejected("encode_failed", str(exc), 503) from exc
        except Exception as exc:  # noqa: BLE001 - 编码异常统一转拒绝
            raise JobRejected(
                "encode_failed", f"样本编码失败：{type(exc).__name__}: {exc}", 500
            ) from exc

    def _allocate_slots(self, requested: int | None, limit: int = MAX_DIRS) -> tuple[int, int]:
        """分配正/负两个槽位（请求值优先，冲突 → `slot_conflict`/409）。

        Args:
            requested: 请求指定的正极槽位（`None` = 取最小两个空闲槽）。
            limit: 槽位上界（缺省 `MAX_DIRS`=256；旧作业声明 `max_dirs=16` 时为 16）。
        """
        used: set[int] = set(self._reserved_slots)
        for row in self.registry.list():
            for key in ("slot", "slot_neg"):
                value = row.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    used.add(value)
        if requested is not None:
            if not 0 <= requested < limit or requested in used:
                raise JobRejected(
                    "slot_conflict",
                    f"slot={requested} 已被占用（含已有方向的正/负槽位）或越界"
                    f"（允许 0..{limit - 1} 且未占用；已用 {sorted(used)}）",
                    409,
                )
            free = [slot for slot in range(limit) if slot not in used and slot != requested]
            if not free:
                raise JobRejected("slot_conflict", f"没有第二个空闲 slot（上限 {limit}）", 409)
            return int(requested), int(free[0])
        free = [slot for slot in range(limit) if slot not in used]
        if len(free) < 2:
            raise JobRejected(
                "slot_conflict",
                f"空闲 slot 不足 2 个（剩余 {free}，上限 {limit}）；请先清理旧方向",
                409,
            )
        return int(free[0]), int(free[1])

    def _new_job_id(self, name: str) -> tuple[str, str]:
        """生成 `<slug>_<yyyymmddHHMMSS>` 作业 id（同秒重复时追加 `_N`）。"""
        slug = slugify(name)
        base = f"{slug}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        candidate = base
        index = 1
        while (self.config.directions_dir / candidate).exists():
            candidate = f"{base}_{index}"
            index += 1
        return candidate, slug

    # ---------------------------------------------------------------- 调度
    def _enqueue(self, job_id: str) -> None:
        self._queue.put(job_id)
        with self._workers_lock:
            alive = [worker for worker in self._workers if worker.is_alive()]
            self._workers = alive
            if not alive:
                worker = threading.Thread(
                    target=self._worker_loop, name="cx-calib-worker", daemon=True
                )
                self._workers.append(worker)
                worker.start()

    def _worker_loop(self) -> None:
        """单 worker：逐条取作业 → 起事件循环跑一次（保证串行）。"""
        while True:
            job_id = self._queue.get()
            try:
                if job_id is None:
                    return
                asyncio.run(self._run_job(job_id))
            except BaseException as exc:  # noqa: BLE001 - worker 不因单作业异常退出
                if isinstance(exc, KeyboardInterrupt):
                    raise
                self._mark_failed_by_id(
                    job_id, "internal_error", f"{type(exc).__name__}: {exc}"
                )
            finally:
                self._queue.task_done()

    # ------------------------------------------------------------ 状态机
    def _public(self, job: Mapping[str, Any]) -> dict[str, Any]:
        """去掉内存专用字段（`_` 前缀）后的可落盘文档。"""
        return {key: value for key, value in job.items() if not key.startswith("_")}

    def _write_job(self, job: Mapping[str, Any]) -> None:
        _atomic_write_json(self._job_dir(job["id"]) / "job.json", self._public(job))

    def _set_state(self, job: dict[str, Any], state: str) -> None:
        job["state"] = state
        job["updated_at"] = now_iso()
        self._write_job(job)
        if state in ("done", "failed"):
            self._release_slots(job)

    def _release_slots(self, job: Mapping[str, Any]) -> None:
        """终态后释放内存预留；done 作业已由注册表接管，failed 作业可复用槽位。"""
        with self._lock:
            for key in ("slot", "slot_neg"):
                value = job.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    self._reserved_slots.discard(value)

    def _enter(self, job: dict[str, Any], stage: str) -> None:
        job["stage"] = stage
        job["stage_detail"] = None
        job["stages"].append(
            {"stage": stage, "started_at": now_iso(), "finished_at": None, "detail": None}
        )
        probe_runner.log_line(self._log_path(job), "INFO", f"作业 {job['id']} 进入 {stage}")
        self._set_state(job, stage)

    def _finish_stage(self, job: dict[str, Any], detail: str) -> None:
        if job["stages"]:
            job["stages"][-1]["finished_at"] = now_iso()
            job["stages"][-1]["detail"] = detail
        job["stage_detail"] = detail
        probe_runner.log_line(
            self._log_path(job), "INFO", f"作业 {job['id']} {job['stage']} 完成：{detail}"
        )
        self._write_job(job)

    def _mark_failed(self, job: dict[str, Any], code: str, message: str) -> None:
        job["error"] = {"code": code, "message": message}
        job["finished_at"] = now_iso()
        probe_runner.log_line(
            self._log_path(job), "ERROR", f"作业 {job['id']} 失败：{code} {message}"
        )
        self._set_state(job, "failed")

    def _mark_failed_by_id(self, job_id: str, code: str, message: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            document = self.get(job_id)
            if document is None:
                return
            document["error"] = {"code": code, "message": message}
            document["finished_at"] = now_iso()
            document["state"] = "failed"
            document["updated_at"] = document["finished_at"]
            _atomic_write_json(self._job_dir(job_id) / "job.json", document)
            self._release_slots(document)
            return
        self._mark_failed(job, code, message)

    # -------------------------------------------------------------- 执行体
    async def _run_job(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        with self._sem:
            job["started_at"] = now_iso()
            try:
                await self._stage_probing(job)
                await self._stage_calibrating(job)
                await self._stage_validating(job)
            except JobRejected as exc:
                self._mark_failed(job, exc.code, exc.message)
                return
            except JobError as exc:
                self._mark_failed(job, exc.code, exc.message)
                return
            except probe_runner.ProbeError as exc:
                self._mark_failed(job, "probe_failed", str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - 兜底，作业必须收敛到终态
                self._mark_failed(job, "internal_error", f"{type(exc).__name__}: {exc}")
                return
            job["finished_at"] = now_iso()
            job["stage"] = "done"
            job["stage_detail"] = "全部阶段完成"
            self._set_state(job, "done")

    async def _stage_probing(self, job: dict[str, Any]) -> None:
        """probing：编码结果落 TSV → 独立引擎进程 dump 逐层残差 → 校验 dump 数量。

        dump 目录 `<job>/.dump` 保留到 validating 收尾（标定 + KL 对拍 + A10 复算都要读它），
        报告写完后由 `_stage_validating` 删除以省空间。
        """
        self._enter(job, "probing")
        job_dir = self._job_dir(job["id"])
        samples = job["_samples"]
        tsv = probe_runner.write_probe_tsv(job_dir / "probes.tsv", samples)
        manifest = probe_runner.build_probe_manifest(
            samples,
            tokenizer_dir=self.config.tokenizer,
            model_key=self.profile.key,
            extra={
                "deterministic_experts": True,
                "deterministic_experts_flag": probe_runner.DETERMINISTIC_EXPERTS_FLAG,
            },
        )
        _write_json(job_dir / "probe_manifest.json", manifest)
        dump_dir = job_dir / ".dump"
        result = await probe_runner.run_probe(
            self.config.engine_exe,
            list(self.config.engine_args),
            str(tsv),
            str(dump_dir),
            float(self.config.probe_timeout_s),
            log_path=self._log_path(job),
        )
        # dump 目录也放一份 manifest（`load_dumps` 会按文件名跳过它）
        _write_json(dump_dir / "probe_manifest.json", manifest)
        job["dump_dir"] = _rel(dump_dir, self.config.root)
        job["artifacts"]["dir"] = _rel(job_dir, self.config.root)
        self._finish_stage(
            job, f"dump {result['ok']} 条成功，{result['elapsed_s']}s"
        )

    async def _stage_calibrating(self, job: dict[str, Any]) -> None:
        """calibrating：复用 `calibrate_from_residuals` 的算量，产出 8 件契约产物。"""
        self._enter(job, "calibrating")
        job_dir = self._job_dir(job["id"])
        manifest_path = job_dir / "probe_manifest.json"
        if not manifest_path.is_file():
            raise JobError("contract_error", f"缺少 probe_manifest.json: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        summary = calibrate_direction(
            dump_dir=job_dir / ".dump",
            out_dir=job_dir,
            profile=self.profile,
            pos_id=str(job["direction_ids"]["pos"]),
            neg_id=str(job["direction_ids"]["neg"]),
            slot_pos=int(job["slot"]),
            slot_neg=int(job["slot_neg"]),
            pair_id=f"custom_{job['slug']}",
            layers=list(job["layers"]),
            slug=str(job["slug"]),
            manifest=manifest,
            max_dirs=int(job["request"].get("max_dirs") or MAX_DIRS),
        )
        job["artifacts"]["files"] = list(summary["files"])
        job["artifacts"]["manifest_sha256"] = summary["manifest_sha256"]
        job["target_layer"] = int(summary["target_layer"])
        job["metrics"] = {
            "samples": job["samples"],
            "layers": summary["layers"],
            "quality": summary["quality"],
            "tau": summary["tau"],
            "probe_count": summary["probe_count"],
            "compat_sha256": summary["compat_sha256"],
            "contract_hashes": summary["contract_hashes"],
        }
        self._finish_stage(job, f"{len(summary['files'])} 件产物 + manifest")

    async def _stage_validating(self, job: dict[str, Any]) -> None:
        """validating：KL 对拍 → 注册方向 → 出报告 → 清理 dump。"""
        self._enter(job, "validating")
        job_dir = self._job_dir(job["id"])
        kl_metrics = await self._kl_compare(job)
        job["metrics"]["kl"] = kl_metrics

        entry = self._registry_entry(job, kl_metrics)
        self.registry.register(entry)
        job["registered"] = True

        artifacts = self._report_artifacts(job)
        # 报告要写"最终状态"：先把内存态标成 done 再渲染（磁盘状态随后由 _set_state 落一次）
        report_view = dict(self._public(job))
        report_view["state"] = "done"
        report_view["stage"] = "done"
        report_view["finished_at"] = report_view.get("finished_at") or now_iso()
        md_path, json_path = reports.write_job_report(
            self.config, report_view, artifacts, job["metrics"]
        )
        reports.append_experiment_row(self.config, report_view, job["metrics"])
        job["report"] = {
            "md": _rel(md_path, self.config.root),
            "json": _rel(json_path, self.config.root),
        }
        # dump 只在标定/对拍/复算期间需要，收尾删除以省空间（报告里已写 A10 结果）
        shutil.rmtree(job_dir / ".dump", ignore_errors=True)
        job["dump_removed"] = True
        self._finish_stage(
            job,
            f"KL 对拍 {'完成' if 'summary' in kl_metrics else '跳过'}；方向已注册；报告已生成",
        )

    # ------------------------------------------------------------ KL 对拍
    async def _kl_compare(self, job: dict[str, Any]) -> dict[str, Any]:
        """编出目标层的 `STEER` 单元 → 恒等/注入各跑一次 logits → KL/JS/top-1。

        契约层错误（编译/哈希）→ `contract_error`；引擎子进程失败只记 `error`、不阻断注册。
        """
        job_dir = self._job_dir(job["id"])
        target_layer = int(job.get("target_layer") or list(job["layers"])[-1])
        pos_id = str(job["direction_ids"]["pos"])
        neg_id = str(job["direction_ids"]["neg"])
        try:
            calib_doc = json.loads((job_dir / "calib.json").read_text(encoding="utf-8"))
            pairs_doc = json.loads((job_dir / "pairs.json").read_text(encoding="utf-8"))
            presets_doc = json.loads((job_dir / "presets.json").read_text(encoding="utf-8"))
            compat_doc = json.loads((job_dir / "compat.json").read_text(encoding="utf-8"))
            calib = _calib_data(self.profile, calib_doc)
            registry_ids = load_pairs(pairs_doc)
            preset = first_preset(load_presets(presets_doc))
            compiler = SteerCompiler(
                self.profile, registry_ids, calib, preset, compat_doc
            )
            request = CompileRequest(
                layers=[LayerDirs(layer=target_layer, dirs=(pos_id, neg_id))],
                coeffs={
                    pos_id: DirCoeff(
                        alpha_norm=float(job["request"]["alpha_norm"]),
                        g_raw=float(job["request"]["g_raw"]),
                    ),
                    neg_id: DirCoeff(
                        alpha_norm=float(job["request"]["alpha_norm"]),
                        g_raw=float(job["request"]["g_raw"]),
                    ),
                },
                kappa=float(job["request"]["kappa"]),
            )
            compiled = compiler.compile(request, request_id=1, agent_id=1, rules_version=1)
            steer_doc = _steer_line_doc(self.profile, compiled)
        except JobError:
            raise
        except (ContractError, ValueError, KeyError, TypeError) as exc:
            raise JobError(
                "contract_error", f"编译 STEER 单元失败：{type(exc).__name__}: {exc}"
            ) from exc

        line_path = job_dir / f"steer_line_layer{target_layer}_{job['slug']}.txt"
        replay_path = job_dir / f"steer_replay_layer{target_layer}_{job['slug']}.json"
        line_path.write_text(
            "STEER " + json.dumps(steer_doc, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        _write_json(replay_path, steer_doc)
        job["steer_json"] = _rel(replay_path, self.config.root)
        job["steer_line"] = _rel(line_path, self.config.root)

        ids = job.get("_steer_ids") or []
        if not ids:
            return {"status": "skipped", "error": {"code": "no_prompt", "message": "缺少对拍 prompt"}}
        try:
            identity = await probe_runner.run_logits(
                self.config.engine_exe,
                list(self.config.engine_args),
                ids,
                DECODE_STEPS,
                job_dir / "logits_identity.bin",
                None,
                timeout_s=float(self.config.probe_timeout_s),
                log_path=self._log_path(job),
            )
            steered = await probe_runner.run_logits(
                self.config.engine_exe,
                list(self.config.engine_args),
                ids,
                DECODE_STEPS,
                job_dir / "logits_steered.bin",
                str(line_path),
                timeout_s=float(self.config.probe_timeout_s),
                log_path=self._log_path(job),
            )
            diff = diff_logits(
                identity, steered, vocab=int(self.profile.vocab_size), steps=DECODE_STEPS
            )
        except probe_runner.ProbeError as exc:
            return {
                "status": "skipped",
                "error": {"code": "logits_failed", "message": str(exc)},
            }
        except (ValueError, OSError) as exc:
            return {
                "status": "skipped",
                "error": {"code": "logits_diff_failed", "message": f"{type(exc).__name__}: {exc}"},
            }
        diff["status"] = "ok"
        diff["steer_line"] = _rel(line_path, self.config.root)
        diff["steer_json"] = _rel(replay_path, self.config.root)
        diff["target_layer"] = target_layer
        return diff

    # -------------------------------------------------------------- 注册
    def _registry_entry(self, job: dict[str, Any], kl_metrics: Mapping[str, Any]) -> dict[str, Any]:
        """构造注册表条目（`registry.register` 的输入，字段与 `GET /v1/directions` 对齐）。"""
        quality = job["metrics"].get("quality", {})
        tau = job["metrics"].get("tau", {})
        summary = kl_metrics.get("summary") if isinstance(kl_metrics, Mapping) else None
        metrics: dict[str, Any] = {
            "d_prime": float(quality.get("d_prime", 0.0)),
            "auc": float(quality.get("auc", 0.0)),
            "cos_pos_neg": float(quality.get("cos_pos_neg", 0.0)),
            "tau_gdn": float(tau.get("gdn", 0.0)),
            "tau_qsa": float(tau.get("qsa", 0.0)),
        }
        if isinstance(summary, Mapping):
            metrics["kl_max"] = float(summary.get("max_kl_decode", 0.0))
            metrics["top1_flips"] = int(summary.get("top1_flips", 0))
        job_dir = self._job_dir(job["id"])
        return {
            "id": job["id"],
            "name": job["name"],
            "created_at": job["created_at"],
            "pos_count": int(job["samples"]["pos_count"]),
            "neg_count": int(job["samples"]["neg_count"]),
            "slot": int(job["slot"]),
            "slot_neg": int(job["slot_neg"]),
            "layers": list(job["layers"]),
            "metrics": metrics,
            "dir": _rel(job_dir, self.config.root),
            "compat_sha256": str(job["metrics"].get("compat_sha256") or ""),
            "direction_ids": dict(job["direction_ids"]),
            "job_id": job["id"],
            "report": f"data/reports/custom_direction_{job['id']}.md",
        }

    def _report_artifacts(self, job: dict[str, Any]) -> dict[str, Any]:
        """报告生成所需的实体路径（A10 复算用 dump + `steer-json`）。"""
        job_dir = self._job_dir(job["id"])
        return {
            "dir": str(job_dir),
            "dump_dir": str(job_dir / ".dump"),
            "steer_json": job.get("steer_json"),
            "steer_line": job.get("steer_line"),
            "files": list(job["artifacts"].get("files") or []),
            "manifest_sha256": job["artifacts"].get("manifest_sha256"),
            "model": job["model"],
            "target_layer": job.get("target_layer"),
        }


__all__ = [
    "ARTIFACT_FILES",
    "DECODE_STEPS",
    "JOB_ID_PATTERN",
    "JOB_STATES",
    "MAX_DIRS",
    "MAX_TOKENS_TOTAL",
    "MIN_SAMPLES",
    "JobError",
    "JobManager",
    "JobRejected",
    "calibrate_direction",
    "diff_logits",
    "now_iso",
    "resolve_layers",
    "resolve_slot_limit",
    "slugify",
]
