"""离线标量回放器 `steer_replay`（§9.6；A9b ③a/③b 唯一数据源）。

- 只重放【已冻结】的 CPU 侧标量快照：不加载引擎权重、不跑 forward、不读写 GDN/QSA state。
- 复用 `cx_steer.scalar.compose_step()`（内部 `clamp_step()`），与 kernel Step 5/6 同函数。
- 两轮（`control` / `damped`）边界各按【本轮】`g_a` 重算（禁止把单份 `clamp_lo/hi` 复用到两轮）。
- 输出 `replay_p_pre.jsonl` 逐行 17 字段（`types.ReplayRow`）+ 同目录 `<out>.ref.json`。
- A9b ③b：`replay_p_pre_abs_dev > 0.1σ·|g_damped−1|` 通过、`≤` 为 insufficient（严格互补）；
  ③a：双边 KS 用 exact / tie-corrected（有 ties → 确定性蒙特卡洛置换），**禁止渐近 p 值**；
  **③a 非幅度判据**（幅度敏感性全在 ③b，报告字段固定注明）。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .canonical import file_sha256
from .errors import ContractError, FailFast
from .probe import (
    CONTROL_TAG,
    DAMPED_TAG,
    ROUND_TAGS,
    ActivationRow,
    ActivationSet,
    ProbeSet,
    clamp_plan_for_inv_sigma,
    clamp_plan_for_g,
    gain_from_raw,
    load_activations,
    load_probe_set,
    sigma_from_inv_sigma,
    validate_probe_set,
)
from .scalar import compose_step, f32_bits
from .types import ModelProfile, ReplayRow

F32 = np.float32

MIN_ALIGNED_SAMPLES = 10          # 两轮对齐样本 <10 → insufficient，不进 KS
DEV_COEF = 0.1                    # ③b：dev > 0.1σ·|g−1|
KS_ALPHA = 0.01                   # ③a：p<0.01
MC_SEED = 20261205                # 确定性置换种子（口径固定，禁随机漂移）
MC_PERMUTATIONS = 10000           # ≥10000 次重排
POINT_MASS_TOL = 1e-6             # 对照轮点质量判据（|p_pre − c_j| ≤ 1e-6）
A9B_NOTE = "③a 非幅度判据（对照轮为点质量，KS 下限约 0.5；幅度敏感性全在 ③b）"

_ROW_FIELDS = ReplayRow.FIELDS


def _f32(x: float) -> float:
    return float(F32(x))


# --------------------------------------------------------------------------
# 行构造（两轮边界各按本轮 g_a 重算）
# --------------------------------------------------------------------------
def build_rows(ps: ProbeSet, act_rows: Sequence[ActivationRow]) -> list[ReplayRow]:
    """对单 unit 的全部 token、两轮各调一次 `compose_step()`，产出 17 字段行。"""
    sigma = sigma_from_inv_sigma(ps.inv_sigma)
    rows: list[ReplayRow] = []
    for g_tag in ROUND_TAGS:
        g_a = gain_from_raw(ps.rounds[g_tag].g_raw, ps.kappa)
        clamp_lo, clamp_hi = clamp_plan_for_inv_sigma(g_a, ps.p_bar, ps.inv_sigma)
        for act in act_rows:
            if abs(act.p_bar - ps.p_bar) > POINT_MASS_TOL:
                raise FailFast(
                    f"probe_activations[{ps.unit_key}] token {act.token_idx}: "
                    f"p_bar={act.p_bar!r} 与 probe_set.p_bar={ps.p_bar!r} 不一致（快照与标定不同源）"
                )
            if abs(act.inv_sigma - ps.inv_sigma) > POINT_MASS_TOL * max(1.0, abs(ps.inv_sigma)):
                raise FailFast(
                    f"probe_activations[{ps.unit_key}] token {act.token_idx}: "
                    f"inv_sigma={act.inv_sigma!r} 与 probe_set.inv_sigma={ps.inv_sigma!r} 不一致"
                )
            res = compose_step(
                act.p_dev, ps.p_bar, ps.inv_sigma, ps.alpha_abs, g_a, clamp_lo, clamp_hi
            )
            row = ReplayRow(
                unit_key=ps.unit_key,
                layer=int(ps.layer),
                dir_slot=int(ps.dir_slot),
                unit_role=int(ps.unit_role),
                token_idx=int(act.token_idx),
                g_tag=g_tag,
                g=_f32(g_a),
                g_a=_f32(g_a),
                alpha_abs=_f32(ps.alpha_abs),
                p_dev=_f32(act.p_dev),
                p_bar=_f32(ps.p_bar),
                clamp_lo=_f32(clamp_lo),
                clamp_hi=_f32(clamp_hi),
                p_pre=_f32(res.p_pre),
                p_tgt=_f32(res.p_tgt),
                hit_lo=bool(res.hit_lo),
                hit_hi=bool(res.hit_hi),
            )
            # A19：g 与 g_a 逐 bit 相等（仅 primary 单元成立）
            if f32_bits(row.g) != f32_bits(row.g_a):
                raise FailFast(
                    f"replay[{ps.unit_key}] {g_tag} token {act.token_idx}: "
                    f"g={row.g!r} 与 g_a={row.g_a!r} 未逐 bit 相等"
                )
            rows.append(row)
    return rows


# --------------------------------------------------------------------------
# A9b ③a：双边 KS（exact / tie-corrected，禁渐近）
# --------------------------------------------------------------------------
def _ks_stat(a: np.ndarray, b: np.ndarray) -> float:
    """双边 KS 统计量 `max|F1−F2|`（在合并样本点上取右连续 CDF）。"""
    if a.size == 0 or b.size == 0:
        raise FailFast("KS 统计量要求两轮样本都非空")
    pool = np.concatenate([a, b])
    uniq, pos = np.unique(pool, return_inverse=True)
    cnt_all = np.bincount(pos, minlength=uniq.size)
    cnt_a = np.bincount(pos[: a.size], minlength=uniq.size)
    cdf_a = np.cumsum(cnt_a) / a.size
    cdf_b = np.cumsum(cnt_all - cnt_a) / b.size
    return float(np.max(np.abs(cdf_a - cdf_b)))


def _mc_permutation_p(
    a: np.ndarray, b: np.ndarray, obs: float, *, seed: int, n_perm: int
) -> tuple[float, float]:
    """确定性蒙特卡洛置换检验：p = (#{perm ≥ obs} + 1)/(N+1)。"""
    pool = np.concatenate([a, b])
    uniq, pos = np.unique(pool, return_inverse=True)
    cnt_all = np.bincount(pos, minlength=uniq.size)
    n1, n2 = a.size, b.size
    rng = np.random.default_rng(seed)
    ge = 0
    for _ in range(n_perm):
        sel = rng.permutation(pool.size)[:n1]
        cnt = np.bincount(pos[sel], minlength=uniq.size)
        cdf1 = np.cumsum(cnt) / n1
        cdf2 = np.cumsum(cnt_all - cnt) / n2
        if float(np.max(np.abs(cdf1 - cdf2))) >= obs:
            ge += 1
    return obs, (ge + 1) / (n_perm + 1)


def two_sample_ks(
    x: Sequence[float],
    y: Sequence[float],
    *,
    seed: int = MC_SEED,
    n_perm: int = MC_PERMUTATIONS,
) -> dict[str, Any]:
    """两轮 `p_pre` 序列的双边 KS。

    有 ties（对照轮是点质量，必然有大量 ties）时 exact p 不可用 → 确定性 MC 置换检验；
    无 ties 时用 `scipy.stats.ks_2samp(method="exact")`。**渐近 p 值禁止使用**。
    """
    a = np.asarray(list(x), dtype=np.float64)
    b = np.asarray(list(y), dtype=np.float64)
    obs = _ks_stat(a, b)
    pooled = np.concatenate([a, b])
    has_ties = np.unique(pooled).size < pooled.size

    if not has_ties:
        try:
            from scipy.stats import ks_2samp

            res = ks_2samp(a, b, method="exact")
            stat = float(res.statistic)
            return {
                "ks_stat": stat,
                "p_value": float(res.pvalue),
                "method": "exact",
                "significant": bool(float(res.pvalue) < KS_ALPHA),
            }
        except Exception:
            pass

    stat, p_value = _mc_permutation_p(a, b, obs, seed=seed, n_perm=n_perm)
    return {
        "ks_stat": stat,
        "p_value": p_value,
        "method": "mc_permutation",
        "significant": bool(p_value < KS_ALPHA),
    }


# --------------------------------------------------------------------------
# A9b ③b：绝对偏离与 insufficient 互补判定
# --------------------------------------------------------------------------
def a9b_verdict(
    dev: float, threshold: float, aligned_samples: int, *, min_samples: int = MIN_ALIGNED_SAMPLES
) -> str:
    """`"passed"` / `"insufficient"`（`dev ≤ 阈值` 或对齐样本 <min 归 insufficient）。"""
    if aligned_samples < min_samples or dev <= threshold:
        return "insufficient"
    return "passed"


def _row_get(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row[name]
    return getattr(row, name)


def _uniform_gain(rows: Sequence[Any], unit_key: str, g_tag: str) -> float:
    gains = {float(_f32(_row_get(r, "g_a"))) for r in rows}
    if len(gains) != 1:
        raise FailFast(f"a9b_stats[{unit_key}]: {g_tag} 轮 g_a 不一致 {sorted(gains)}")
    return gains.pop()


def _resolve_sigma(
    unit_key: str,
    damped: Sequence[Any],
    p_bar: float,
    probe_units: Mapping[str, ProbeSet] | None,
) -> tuple[float, str]:
    """σ 取 `1/inv_sigma` 的 float32 值；无 probe_set 时从 damped 轮 `clamp_hi=p̄+3σ` 反推。"""
    if probe_units is not None:
        ps = probe_units.get(unit_key)
        if ps is None:
            raise FailFast(f"a9b_stats[{unit_key}]: probe_units 缺少该 unit_key")
        return ps.sigma, "probe_set"
    his = {float(_f32(_row_get(r, "clamp_hi"))) for r in damped}
    if len(his) != 1:
        raise FailFast(f"a9b_stats[{unit_key}]: damped 轮 clamp_hi 不一致 {sorted(his)}")
    hi = his.pop()
    if not math.isfinite(hi):
        raise FailFast(f"a9b_stats[{unit_key}]: damped 轮 clamp_hi 必须有限（pos_finite）")
    return (hi - p_bar) / 3.0, "clamp_hi"


def _unit_stats(
    unit_key: str, rows: Sequence[Any], probe_units: Mapping[str, ProbeSet] | None
) -> dict[str, Any]:
    control = [r for r in rows if _row_get(r, "g_tag") == CONTROL_TAG]
    damped = [r for r in rows if _row_get(r, "g_tag") == DAMPED_TAG]
    if not control or not damped:
        raise FailFast(f"a9b_stats[{unit_key}]: 缺少 control/damped 轮的行（两轮必须都落盘）")

    p_bar = float(_f32(_row_get(control[0], "p_bar")))
    alpha_abs = float(_f32(_row_get(control[0], "alpha_abs")))
    for r in list(control) + list(damped):
        if float(_f32(_row_get(r, "p_bar"))) != p_bar:
            raise FailFast(f"a9b_stats[{unit_key}]: 同一 unit 内 p_bar 不一致")
        if float(_f32(_row_get(r, "alpha_abs"))) != alpha_abs:
            raise FailFast(f"a9b_stats[{unit_key}]: 同一 unit 内 alpha_abs 不一致")

    # 该 unit 自己的对照基线（g=1 时 p_pre ≡ c_j = p̄ + α_abs）
    c_j = float(F32(F32(p_bar) + F32(alpha_abs)))

    warnings: list[dict[str, Any]] = []
    control_dev = max(abs(float(_row_get(r, "p_pre")) - c_j) for r in control)
    point_mass = control_dev <= POINT_MASS_TOL
    if not point_mass:
        warnings.append(
            {"code": "control_not_point_mass", "max_abs_dev": control_dev, "c_j": c_j}
        )

    c_by_tok = {int(_row_get(r, "token_idx")): float(_row_get(r, "p_pre")) for r in control}
    d_by_tok = {int(_row_get(r, "token_idx")): float(_row_get(r, "p_pre")) for r in damped}
    aligned = sorted(set(c_by_tok) & set(d_by_tok))
    n_aligned = len(aligned)

    g_control = _uniform_gain(control, unit_key, CONTROL_TAG)
    g_damped = _uniform_gain(damped, unit_key, DAMPED_TAG)
    sigma, sigma_source = _resolve_sigma(unit_key, damped, p_bar, probe_units)

    dev = (
        math.fsum(abs(d_by_tok[t] - c_j) for t in aligned) / n_aligned
        if n_aligned
        else math.nan
    )
    threshold = DEV_COEF * sigma * abs(g_damped - 1.0)
    verdict = a9b_verdict(dev, threshold, n_aligned)
    if n_aligned == 0:
        warnings.append({"code": "no_aligned_samples"})

    ks_stat: float | None = None
    p_value: float | None = None
    ks_method: str = "skipped"
    significant: bool | None = None
    if n_aligned >= MIN_ALIGNED_SAMPLES and all(
        math.isfinite(d_by_tok[t]) for t in aligned
    ):
        ks = two_sample_ks([c_by_tok[t] for t in aligned], [d_by_tok[t] for t in aligned])
        ks_stat = ks["ks_stat"]
        p_value = ks["p_value"]
        ks_method = ks["method"]
        significant = ks["significant"]

    return {
        "unit_key": unit_key,
        "dev": dev,
        "threshold": threshold,
        "verdict": verdict,
        "passed": verdict == "passed",
        "insufficient": verdict == "insufficient",
        "aligned_samples": n_aligned,
        "c_j": c_j,
        "p_bar": p_bar,
        "alpha_abs": alpha_abs,
        "sigma": sigma,
        "sigma_source": sigma_source,
        "g_control": g_control,
        "g_damped": g_damped,
        "control_point_mass": point_mass,
        "ks_stat": ks_stat,
        "p_value": p_value,
        "ks_method": ks_method,
        "significant": significant,
        "warnings": warnings,
        "note": A9B_NOTE,
    }


def _overall(groups: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    devs = [g["dev"] for g in groups.values() if math.isfinite(g["dev"])]
    passed = bool(groups) and all(g["passed"] for g in groups.values())
    insufficient = any(g["insufficient"] for g in groups.values())
    ks_all = bool(groups) and all(g["significant"] is True for g in groups.values())
    return {
        "n_units": len(groups),
        "dev": (math.fsum(devs) / len(devs)) if devs else math.nan,
        "passed": passed,
        "insufficient": insufficient,
        "ks_all_significant": ks_all,
        "units_passed": [k for k, g in groups.items() if g["passed"]],
        "units_insufficient": [k for k, g in groups.items() if g["insufficient"]],
        "warnings": [w for g in groups.values() for w in g["warnings"]],
        "note": A9B_NOTE,
    }


def a9b_stats(
    rows: Sequence[Any], probe_units: Mapping[str, ProbeSet] | None = None
) -> dict[str, Any]:
    """按 `unit_key` 分组的 A9b ③a/③b 统计。

    `probe_units` 提供时 σ 取 `1/inv_sigma` 的 float32 值（权威口径）；否则从 damped 轮
    `clamp_hi = p̄+3σ` 反推（17 字段契约本身不含 `inv_sigma`）。
    """
    grouped: dict[str, list[Any]] = {}
    for row in rows:
        grouped.setdefault(str(_row_get(row, "unit_key")), []).append(row)
    if not grouped:
        raise FailFast("a9b_stats: 无任何回放行")

    groups = {k: _unit_stats(k, v, probe_units) for k, v in grouped.items()}
    return {"units": groups, "overall": _overall(groups)}


# --------------------------------------------------------------------------
# 回放主流程
# --------------------------------------------------------------------------
def _normalize_units(ps: ProbeSet | Sequence[ProbeSet]) -> list[ProbeSet]:
    if isinstance(ps, ProbeSet):
        return [ps]
    units = list(ps)
    if not units:
        raise FailFast("run_replay: probe_set 为空")
    return units


def run_replay(
    ps: ProbeSet | Sequence[ProbeSet],
    activations: ActivationSet,
    out_path: str | Path,
    *,
    kappa_min: float = 0.2,
    g_scan_max: float = 0.8,
    profile: ModelProfile | None = None,
) -> dict[str, Any]:
    """两轮回放 → 17 字段 jsonl + `<out>.ref.json`，返回 A9b stats。"""
    units = _normalize_units(ps)
    if not isinstance(activations, ActivationSet):
        raise FailFast("run_replay: activations 必须是 load_activations() 的返回（含来源路径）")

    sources = {u.source_path for u in units}
    if len(sources) != 1 or not next(iter(sources)):
        raise FailFast("run_replay: 缺少 probe_set 来源路径，无法生成 replay_ref 溯源哈希")
    if not activations.path:
        raise FailFast("run_replay: 缺少 probe_activations 来源路径，无法生成 replay_ref")

    rows: list[Any] = []
    for unit in units:
        validate_probe_set(
            unit,
            a9b_kappa_min=kappa_min,
            g_scan_max=g_scan_max,
            profile=profile,
        )
        act_rows = activations.get(unit.unit_key)
        if not act_rows:
            raise FailFast(
                f"run_replay[{unit.unit_key}]: probe_activations 缺少该 unit 的样本（样本不足）"
            )
        rows.extend(build_rows(unit, act_rows))

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n")

    ref = {
        "path": str(out),
        "sha256": file_sha256(str(out)),
        "probe_set_sha256": file_sha256(next(iter(sources))),
        "activations_sha256": file_sha256(activations.path),
    }
    ref_path = out.with_name(out.name + ".ref.json")
    ref_path.write_text(
        json.dumps(ref, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    stats = a9b_stats(rows, probe_units={u.unit_key: u for u in units})
    return {
        "n_rows": len(rows),
        "n_units": len(units),
        "row_fields": list(_ROW_FIELDS),
        "a9b": stats,
        "replay_ref": ref,
        "replay_ref_path": str(ref_path),
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="steer_replay",
        description="CX-S 离线标量回放器（§9.6；A9b ③a/③b 唯一数据源）",
    )
    parser.add_argument("--probe-set", required=True, help="probe_set.json 路径")
    parser.add_argument("--activations", required=True, help="probe_activations.jsonl 路径")
    parser.add_argument("--out", required=True, help="replay_p_pre.jsonl 输出路径")
    parser.add_argument(
        "--model",
        default=None,
        help="模型档案（qwen3.6:35a3b | qwen4:35a3b），用于 layer 可注入性校验",
    )
    parser.add_argument(
        "--kappa-min",
        type=float,
        default=0.2,
        help="a9b_kappa_min（严格大于；negative_gain=true 时下界改 0）",
    )
    parser.add_argument(
        "--g-scan-max",
        type=float,
        default=0.8,
        help="a9b_g_scan_max（扫描集实际 g_a 上限）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        profile = None
        if args.model:
            from .profiles import get_profile

            profile = get_profile(args.model)
        units = load_probe_set(args.probe_set)
        activations = load_activations(args.activations)
        result = run_replay(
            units,
            activations,
            args.out,
            kappa_min=args.kappa_min,
            g_scan_max=args.g_scan_max,
            profile=profile,
        )
    except ContractError as exc:
        print(f"steer_replay fail-fast: {exc.message}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"steer_replay fail-fast: 未知模型档案 {exc}", file=sys.stderr)
        return 2

    overall = result["a9b"]["overall"]
    summary = {
        "n_rows": result["n_rows"],
        "n_units": result["n_units"],
        "passed": overall["passed"],
        "insufficient": overall["insufficient"],
        "ks_all_significant": overall["ks_all_significant"],
        "dev": overall["dev"],
        "sha256": result["replay_ref"]["sha256"],
        "out": result["replay_ref"]["path"],
    }
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
