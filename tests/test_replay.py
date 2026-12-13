"""离线标量回放器 / A9b 统计测试（§9.6 / §12 A9b / A19）。"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from cx_steer.canonical import file_sha256
from cx_steer.errors import FailFast
from cx_steer.probe import CONTROL_TAG, DAMPED_TAG, load_activations, load_probe_set
from cx_steer.replay import (
    MC_SEED,
    MIN_ALIGNED_SAMPLES,
    a9b_stats,
    a9b_verdict,
    main,
    run_replay,
)
from cx_steer.scalar import f32_bits
from cx_steer.types import ReplayRow

UNIT_KEY = "L24#3#0"
P_BAR = 2.0
ALPHA = 0.3
INV_SIGMA = 2.0          # σ = 0.5
KAPPA = 0.8
G_DAMPED = 0.8           # = 1 + 0.8·(0.75−1)
C_J = float(np.float32(np.float32(P_BAR) + np.float32(ALPHA)))  # 对照轮点质量


def probe_doc(**over):
    doc = {
        "unit_key": UNIT_KEY,
        "layer": 24,
        "dir_slot": 3,
        "unit_role": 0,
        "alpha_abs": ALPHA,
        "kappa": KAPPA,
        "p_bar": P_BAR,
        "inv_sigma": INV_SIGMA,
        "rounds": {"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.75}},
    }
    doc.update(over)
    return doc


def write_probe(tmp_path, doc, name="probe_set.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def write_activations(tmp_path, p_devs, unit_key=UNIT_KEY, name="probe_activations.jsonl"):
    path = tmp_path / name
    lines = [
        json.dumps(
            {
                "unit_key": unit_key,
                "token_idx": i,
                "p_dev": v,
                "p_bar": P_BAR,
                "inv_sigma": INV_SIGMA,
            },
            ensure_ascii=False,
        )
        for i, v in enumerate(p_devs)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def spread_p_devs(n=40, base=P_BAR - 1.0, step=0.001):
    """阻尼轮散布：g<1 时 p_pre 上移到 c_j 之上 → KS=1、dev 远大于阈值。"""
    return [base + step * i for i in range(n)]


def run_ok(tmp_path, p_devs=None, probe=None, out_name="replay_p_pre.jsonl"):
    probe_path = write_probe(tmp_path, probe or probe_doc())
    act_path = write_activations(tmp_path, p_devs if p_devs is not None else spread_p_devs())
    out = tmp_path / out_name
    rc = main(
        [
            "--probe-set",
            str(probe_path),
            "--activations",
            str(act_path),
            "--out",
            str(out),
        ]
    )
    return rc, out, act_path, probe_path


def read_rows(out):
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line]


# --------------------------------------------------------------------------
# 17 字段契约 / g≡g_a / 两轮边界
# --------------------------------------------------------------------------
def test_cli_writes_17_fields_with_g_equal_ga(tmp_path):
    rc, out, _, _ = run_ok(tmp_path)
    assert rc == 0
    rows = read_rows(out)
    assert len(rows) == 40 * 2  # tokens × 两轮
    for row in rows:
        assert list(row.keys()) == list(ReplayRow.FIELDS)
        assert len(row) == 17
        # g 与 g_a 逐 bit 相等（仅 primary 单元）
        assert f32_bits(row["g"]) == f32_bits(row["g_a"])
        assert row["unit_role"] == 0
    assert [r["g_tag"] for r in rows[:40]] == [CONTROL_TAG] * 40
    assert [r["g_tag"] for r in rows[40:]] == [DAMPED_TAG] * 40
    assert {r["g"] for r in rows[:40]} == {1.0}
    assert {r["g"] for r in rows[40:]} == {float(np.float32(G_DAMPED))}


def test_two_rounds_recompute_clamp_by_own_ga(tmp_path):
    rc, out, _, _ = run_ok(tmp_path)
    assert rc == 0
    rows = read_rows(out)
    control = [r for r in rows if r["g_tag"] == CONTROL_TAG]
    damped = [r for r in rows if r["g_tag"] == DAMPED_TAG]

    # control(g_a=1) → both：双侧有限 p̄∓3σ
    assert all(math.isfinite(r["clamp_lo"]) and math.isfinite(r["clamp_hi"]) for r in control)
    assert all(r["clamp_lo"] == pytest.approx(0.5) for r in control)
    assert all(r["clamp_hi"] == pytest.approx(3.5) for r in control)

    # damped(g_a<1) → pos_finite：clamp_lo=−INF、clamp_hi=p̄+3σ 有限
    assert all(r["clamp_lo"] == -math.inf for r in damped)
    assert all(r["clamp_hi"] == pytest.approx(3.5) for r in damped)


def test_control_round_is_point_mass(tmp_path):
    rc, out, _, _ = run_ok(tmp_path)
    assert rc == 0
    control = [r for r in read_rows(out) if r["g_tag"] == CONTROL_TAG]
    assert control
    for row in control:
        assert abs(row["p_pre"] - C_J) <= 1e-6
        assert f32_bits(row["p_pre"]) == f32_bits(C_J)
        assert row["hit_lo"] is False and row["hit_hi"] is False


def test_replay_ref_contains_sha256(tmp_path):
    rc, out, act_path, probe_path = run_ok(tmp_path)
    assert rc == 0
    ref = json.loads((tmp_path / (out.name + ".ref.json")).read_text(encoding="utf-8"))
    assert ref["path"] == str(out)
    assert ref["sha256"] == file_sha256(str(out))
    assert ref["probe_set_sha256"] == file_sha256(str(probe_path))
    assert ref["activations_sha256"] == file_sha256(str(act_path))
    assert len(ref["sha256"]) == 64


# --------------------------------------------------------------------------
# A9b ③b：dev / 阈值 / insufficient 互补
# --------------------------------------------------------------------------
def test_a9b_passed_and_ks_significant(tmp_path):
    rc, out, _, probe_path = run_ok(tmp_path)
    assert rc == 0
    stats = a9b_stats(
        read_rows(out),
        probe_units={UNIT_KEY: load_probe_set(probe_path)[0]},
    )
    group = stats["units"][UNIT_KEY]
    assert group["aligned_samples"] == 40
    assert group["sigma"] == pytest.approx(0.5, abs=1e-12)
    assert group["threshold"] == pytest.approx(0.1 * 0.5 * abs(G_DAMPED - 1.0), rel=1e-6)
    assert group["dev"] > group["threshold"]
    assert group["passed"] is True and group["insufficient"] is False
    assert group["control_point_mass"] is True
    # ③a：damped 非退化 → p<0.01，方法为 tie-corrected 置换（禁渐近）
    assert group["ks_method"] == "mc_permutation"
    assert group["p_value"] < 0.01 and group["significant"] is True
    assert group["note"].startswith("③a 非幅度判据")
    assert stats["overall"]["passed"] is True
    assert stats["overall"]["insufficient"] is False


def test_a9b_insufficient_when_dev_below_threshold(tmp_path):
    # 阻尼轮几乎不动 → dev ≤ 0.1σ|g−1|
    flat = [P_BAR + 0.001 * (i % 2) for i in range(40)]
    rc, out, _, probe_path = run_ok(tmp_path, p_devs=flat)
    assert rc == 0
    stats = a9b_stats(read_rows(out), probe_units={UNIT_KEY: load_probe_set(probe_path)[0]})
    group = stats["units"][UNIT_KEY]
    assert group["dev"] <= group["threshold"]
    assert group["insufficient"] is True and group["passed"] is False
    assert stats["overall"]["insufficient"] is True


def test_a9b_insufficient_when_samples_below_min(tmp_path):
    rc, out, _, probe_path = run_ok(tmp_path, p_devs=spread_p_devs(n=MIN_ALIGNED_SAMPLES - 1))
    assert rc == 0
    stats = a9b_stats(read_rows(out), probe_units={UNIT_KEY: load_probe_set(probe_path)[0]})
    group = stats["units"][UNIT_KEY]
    assert group["aligned_samples"] < MIN_ALIGNED_SAMPLES
    assert group["insufficient"] is True and group["passed"] is False
    assert group["ks_method"] == "skipped"


def test_passed_and_insufficient_are_strictly_complementary(tmp_path):
    sigma = 0.5
    threshold = 0.1 * sigma * abs(G_DAMPED - 1.0)
    # 边界口径：等号归 insufficient（③b 的 > 与 insufficient 的 ≤ 恰好互补）
    assert a9b_verdict(threshold, threshold, 40) == "insufficient"
    assert a9b_verdict(float(np.nextafter(threshold, 1.0)), threshold, 40) == "passed"
    assert a9b_verdict(1.0, threshold, MIN_ALIGNED_SAMPLES - 1) == "insufficient"
    assert a9b_verdict(1.0, threshold, MIN_ALIGNED_SAMPLES) == "passed"

    for p_devs in (spread_p_devs(), [P_BAR] * 40, [P_BAR + 1e-4 * i for i in range(40)]):
        run_dir = tmp_path / f"case{abs(hash(tuple(p_devs))) % 10**8}"
        run_dir.mkdir()
        rc, out, _, probe_path = run_ok(run_dir, p_devs=p_devs)
        assert rc == 0
        group = a9b_stats(
            read_rows(out), probe_units={UNIT_KEY: load_probe_set(probe_path)[0]}
        )["units"][UNIT_KEY]
        assert group["passed"] is (not group["insufficient"])
        assert group["insufficient"] is (
            group["dev"] <= group["threshold"]
            or group["aligned_samples"] < MIN_ALIGNED_SAMPLES
        )


# --------------------------------------------------------------------------
# A9b ③a：KS 显著性
# --------------------------------------------------------------------------
def test_ks_not_significant_when_damped_is_degenerate_constant(tmp_path):
    # 丢 gain 项（p_dev 退化常数 = p̄）→ 阻尼轮也成点质量、与对照轮同值 → KS=0
    rc, out, _, probe_path = run_ok(tmp_path, p_devs=[P_BAR] * 40)
    assert rc == 0
    rows = read_rows(out)
    group = a9b_stats(rows, probe_units={UNIT_KEY: load_probe_set(probe_path)[0]})["units"][UNIT_KEY]
    assert group["ks_stat"] == pytest.approx(0.0, abs=1e-12)
    assert group["p_value"] > 0.01
    assert group["significant"] is False
    assert group["ks_method"] == "mc_permutation"
    assert group["dev"] == pytest.approx(0.0, abs=1e-12)
    assert group["insufficient"] is True


def test_ks_significant_when_damped_spreads(tmp_path):
    rc, out, _, probe_path = run_ok(tmp_path)
    assert rc == 0
    group = a9b_stats(
        read_rows(out), probe_units={UNIT_KEY: load_probe_set(probe_path)[0]}
    )["units"][UNIT_KEY]
    # 对照轮点质量（2.3）+ damped 全在 (2.3, 2.5] → 完全分离、KS=1
    assert group["ks_stat"] == pytest.approx(1.0, abs=1e-12)
    assert group["p_value"] < 0.01
    assert group["p_value"] == pytest.approx(1.0 / (10000 + 1), abs=1e-9)


def test_mc_permutation_is_deterministic(tmp_path):
    rc, out, _, probe_path = run_ok(tmp_path)
    assert rc == 0
    rows = read_rows(out)
    units = {UNIT_KEY: load_probe_set(probe_path)[0]}
    first = a9b_stats(rows, probe_units=units)["units"][UNIT_KEY]
    second = a9b_stats(rows, probe_units=units)["units"][UNIT_KEY]
    assert first["p_value"] == second["p_value"] == first["p_value"]
    assert MC_SEED == 20261205


# --------------------------------------------------------------------------
# 多 unit 独立回放 / fail-fast
# --------------------------------------------------------------------------
def test_multi_unit_replay(tmp_path):
    doc = {
        "units": [
            probe_doc(),
            probe_doc(unit_key="L31#5#0", layer=31, dir_slot=5, p_bar=1.5),
        ]
    }
    probe_path = write_probe(tmp_path, doc)
    act_path = tmp_path / "probe_activations.jsonl"
    lines = []
    for unit_key, p_bar in ((UNIT_KEY, P_BAR), ("L31#5#0", 1.5)):
        for i in range(20):
            lines.append(
                json.dumps(
                    {
                        "unit_key": unit_key,
                        "token_idx": i,
                        "p_dev": p_bar - 1.0,
                        "p_bar": p_bar,
                        "inv_sigma": INV_SIGMA,
                    }
                )
            )
    act_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "replay_p_pre.jsonl"
    stats = run_replay(
        load_probe_set(probe_path), load_activations(act_path), out
    )
    assert stats["n_rows"] == 2 * 20 * 2
    assert set(stats["a9b"]["units"]) == {UNIT_KEY, "L31#5#0"}
    assert stats["a9b"]["overall"]["n_units"] == 2
    assert stats["replay_ref"]["sha256"] == file_sha256(str(out))


def test_failfast_on_kappa_equal_min_via_cli(tmp_path):
    probe = probe_doc(kappa=0.2, rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.0}})
    rc, out, _, _ = run_ok(tmp_path, probe=probe)
    assert rc == 2
    assert not out.exists()


def test_failfast_when_activations_missing_unit(tmp_path):
    probe_path = write_probe(tmp_path, probe_doc())
    act_path = write_activations(tmp_path, [P_BAR] * 5, unit_key="L31#5#0")
    with pytest.raises(FailFast, match="缺少该 unit"):
        run_replay(
            load_probe_set(probe_path),
            load_activations(act_path),
            tmp_path / "out.jsonl",
        )


def test_failfast_on_unit_role_derived(tmp_path):
    probe_path = write_probe(tmp_path, probe_doc(unit_role=1))
    act_path = write_activations(tmp_path, [P_BAR] * 5)
    with pytest.raises(FailFast, match="unit_role"):
        run_replay(
            load_probe_set(probe_path),
            load_activations(act_path),
            tmp_path / "out.jsonl",
        )


def test_failfast_on_p_bar_mismatch_between_probe_and_activations(tmp_path):
    probe_path = write_probe(tmp_path, probe_doc())
    act_path = tmp_path / "probe_activations.jsonl"
    act_path.write_text(
        json.dumps(
            {"unit_key": UNIT_KEY, "token_idx": 0, "p_dev": 1.0, "p_bar": 9.0, "inv_sigma": INV_SIGMA}
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(FailFast, match="p_bar"):
        run_replay(
            load_probe_set(probe_path),
            load_activations(act_path),
            tmp_path / "out.jsonl",
        )
