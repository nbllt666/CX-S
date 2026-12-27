"""vLLM steer 注入纯逻辑参考镜像的 CPU 单测（T1 / REQ-9）。

覆盖：
- `vllm_steer_ref.compose_step_f32` 与 `cx_steer.scalar.compose_step` 逐 bit 一致；
- 向量化 compose 与标量镜像逐元素 bit 一致；
- Step 7–9（s/δ/λ、axis cap、clamp 边界、反向 alpha_abs<0、零残差不 NaN）；
- `aggregate_audit_ref` 计数、overflow 标记与两条恒等式；
- `build_unit_f32` 与 REQ-2b 公式一致。

运行：`C:\\Python314\\python.exe -m pytest -q tests/test_vllm_steer_ref.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.scalar import compose_step as cx_compose_step  # noqa: E402
from build.motivation_v2.emotion171 import vllm_steer_ref as ref  # noqa: E402

F32 = np.float32


def _bits(x: float) -> bytes:
    return np.float32(x).tobytes()


def test_compose_step_matches_cx_steer_scalar_bitwise() -> None:
    """随机 + 边界（clamp 命中、g≠1、±INF 边界）逐 bit 与 cx_steer.scalar 一致。"""
    rng = np.random.default_rng(20261227)
    cases: list[tuple[float, float, float, float, float, float, float]] = []
    for _ in range(400):
        p_bar = float(rng.normal(0.0, 0.5))
        sigma = float(rng.uniform(0.05, 1.2))
        inv_sigma = float(F32(F32(1.0) / F32(sigma)))
        alpha = float(rng.normal(0.0, 3.0))
        g = float(rng.choice([1.0, 0.5, 1.5, 2.0]))
        p_dev = float(rng.normal(0.0, 4.0))
        clamp_lo = float(F32(F32(p_bar) - F32(F32(3.0) / F32(inv_sigma))))
        clamp_hi = float(F32(F32(p_bar) + F32(F32(3.0) / F32(inv_sigma))))
        cases.append((p_dev, p_bar, inv_sigma, alpha, g, clamp_lo, clamp_hi))
    # 边界：单侧 ±INF、极大 p_dev 触发安全边界与目标侧 clamp
    cases.extend([
        (50.0, 0.0, 1.0 / 0.3, 0.4, 1.0, -0.9, 0.9),
        (-50.0, 0.0, 1.0 / 0.3, 0.4, 1.0, -0.9, float("inf")),
        (0.0, 0.25, 2.0, 5.0, 1.0, float("-inf"), 0.5),
        (0.0, 0.25, 2.0, -5.0, 1.7, -0.5, 0.5),
    ])
    for p_dev, p_bar, inv_sigma, alpha, g, lo, hi in cases:
        got = ref.compose_step_f32(p_dev, p_bar, inv_sigma, alpha, g, lo, hi)
        exp = cx_compose_step(p_dev, p_bar, inv_sigma, alpha, g, lo, hi)
        assert _bits(got.p_pre) == _bits(exp.p_pre)
        assert _bits(got.p_tgt) == _bits(exp.p_tgt)
        assert _bits(got.dp_eff) == _bits(exp.dp_eff)
        assert got.hit_lo is exp.hit_lo
        assert got.hit_hi is exp.hit_hi


def test_compose_vectorized_matches_scalar_bits() -> None:
    """向量化 compose 与标量镜像逐元素 bit 一致。"""
    rng = np.random.default_rng(7)
    p_dev = rng.normal(0.0, 3.0, size=64).astype(np.float32)
    pre, tgt, eff, hit_lo, hit_hi = ref.compose_step_vec(
        p_dev, p_bar=0.1, inv_sigma=3.0, alpha_abs=2.7, g=1.0, clamp_lo=-0.9, clamp_hi=1.1
    )
    for i, val in enumerate(p_dev):
        r = ref.compose_step_f32(float(val), 0.1, 3.0, 2.7, 1.0, -0.9, 1.1)
        assert _bits(float(pre[i])) == _bits(r.p_pre)
        assert _bits(float(tgt[i])) == _bits(r.p_tgt)
        assert _bits(float(eff[i])) == _bits(r.dp_eff)
        assert bool(hit_lo[i]) is r.hit_lo
        assert bool(hit_hi[i]) is r.hit_hi


def _unit_rows(seed: int, n: int, d: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    v = rng.normal(0.0, 1.0, size=(n, d)).astype(np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    a = rng.normal(0.0, 1.0, size=(d,)).astype(np.float32)
    a /= np.linalg.norm(a)
    return v, a


def test_steer_step_c031_hits_are_false_and_direction_correct() -> None:
    """c=0.31（α/σ<3）不触 clamp；正向注入沿 v 投影增加，反向 alpha<0 沿 v 投影减少。"""
    h = np.random.default_rng(3).normal(0.0, 1.0, size=(5, 32)).astype(np.float32)
    v, axis = _unit_rows(11, 2, 32)
    calib = {"p_bar": 0.0, "sigma": 0.35, "h_norm": 3.0}  # α/σ = 0.31·3/0.35 ≈ 2.66 < 3
    assert 0.31 * calib["h_norm"] / calib["sigma"] < 3.0
    units = [ref.build_unit_f32(calib, 19, 0, 0.31), ref.build_unit_f32(calib, 19, 1, 0.31)]
    h_pos, det_pos = ref.steer_step_f32(h, v, axis, units, epsilon=0.05)
    assert not det_pos["hit_lo"].any() and not det_pos["hit_hi"].any()
    # 用足够小的 h（‖h‖≈1）使 s/λ 不缩放，从而符号纯粹
    for j in range(2):
        delta_proj = ((h_pos - h) @ v[j]).astype(np.float32)
        assert np.all(delta_proj > 0)
    units_neg = [ref.build_unit_f32(calib, 19, 0, -0.31), ref.build_unit_f32(calib, 19, 1, -0.31)]
    h_neg, det_neg = ref.steer_step_f32(h, v, axis, units_neg, epsilon=0.05)
    assert not det_neg["hit_lo"].any() and not det_neg["hit_hi"].any()
    for j in range(2):
        delta_proj = ((h_neg - h) @ v[j]).astype(np.float32)
        assert np.all(delta_proj < 0)


def test_steer_step_clamp_and_axis_cap_identities() -> None:
    """强 c（α/σ>3）全行 hit_hi；且当 proj>0 时 Step 8 使 ⟨Y, â⟩=0（axis cap 生效）。"""
    h = np.random.default_rng(5).normal(0.0, 1.0, size=(4, 32)).astype(np.float32)
    v, axis = _unit_rows(13, 1, 32)
    calib = {"p_bar": 0.0, "sigma": 0.3, "h_norm": 3.0}
    unit = ref.build_unit_f32(calib, 19, 0, 1.0)
    assert unit["alpha_abs"] == float(np.float32(np.float32(1.0) * np.float32(3.0))) == 3.0
    h_out, det = ref.steer_step_f32(h, v, axis, [unit], epsilon=0.05)
    assert bool(det["hit_hi"].all()) and not bool(det["hit_lo"].any())
    expected_eff = float(np.float32(np.float32(unit["clamp_hi"]) - np.float32(unit["p_bar"])))
    assert np.allclose(det["dp_eff"], expected_eff, atol=0.0, rtol=0.0)

    # Step 8 恒等式：当 δ>0 时，Y=X−δ·ω·â 必满足 ⟨Y, â⟩ = 0
    y = det["dh"].astype(np.float64) / np.where(det["lam"] == 0, np.nan, det["lam"])[:, None]
    delta = det["delta"].astype(np.float64)
    positive = delta > 0
    assert positive.any()
    assert np.allclose(y[positive] @ axis, 0.0, atol=1e-5)


def test_steer_step_zero_residual_is_finite() -> None:
    """零残差（‖h‖=0）不产生 NaN/Inf（s=λ=1 语义）。"""
    h = np.zeros((2, 16), np.float32)
    v, axis = _unit_rows(17, 1, 16)
    unit = ref.build_unit_f32({"p_bar": 0.0, "sigma": 0.2, "h_norm": 2.0}, 19, 0, 0.31)
    h_out, det = ref.steer_step_f32(h, v, axis, [unit], epsilon=0.05)
    assert np.isfinite(h_out).all() and np.isfinite(det["dh"]).all()
    assert float(det["s"][0]) == 1.0 and float(det["lam"][0]) == 1.0


def test_aggregate_audit_counts_and_identities() -> None:
    """审计聚合：both 档计数、两条恒等式、overflow 截断标记。"""
    unit = {"clamp_lo": -1.0, "clamp_hi": 1.0}
    hit_lo = np.array([[True, False], [False, False], [False, True]], dtype=bool)
    hit_hi = np.array([[False, False], [True, False], [True, True]], dtype=bool)
    s = ref.aggregate_audit_ref([unit, unit], hit_lo, hit_hi, n_tokens=3, max_tokens=10)
    assert s["identity_ok"] is True and s["message"] == ""
    assert s["audit_truncated"] is False and s["audit_overflow_tokens"] == 0
    assert s["samples"] == 6
    assert s["clamp_hit_both"] == 4
    assert s["both_hit_hi"] == 3
    assert s["clamp_hit_sat"] == 4
    assert s["clamp_hit_pos_upper"] == 3

    s2 = ref.aggregate_audit_ref([unit], hit_lo[:, :1], hit_hi[:, :1], n_tokens=3, max_tokens=2)
    assert s2["audit_truncated"] is True and s2["audit_overflow_tokens"] == 1
    assert s2["samples"] == 2 and s2["clamp_hit_both"] == 2
    assert s2["identity_ok"] is True

    bad = ref.aggregate_audit_ref(
        [{"clamp_lo": float("-inf"), "clamp_hi": float("inf")}],
        hit_lo[:, :1], hit_hi[:, :1], n_tokens=3, max_tokens=10,
    )
    assert bad["identity_ok"] is False and "no clamp side" in bad["message"]


def test_build_unit_matches_req2b_formula() -> None:
    """REQ-2b：alpha_abs=c·h_norm；clamp=p_bar∓3/inv_sigma（binary32）；flags=2。"""
    cal = {"p_bar": -0.003457486345529799, "sigma": 0.38546874548265453, "h_norm": 3.1591680396275943}
    u = ref.build_unit_f32(cal, 19, 0, 0.31)
    assert u["layer"] == 19 and u["dir_slot"] == 0
    assert u["alpha_abs"] == float(F32(F32(0.31) * F32(cal["h_norm"])))
    inv_sigma = F32(F32(1.0) / F32(cal["sigma"]))
    assert u["inv_sigma"] == float(inv_sigma)
    three_over = F32(F32(3.0) / inv_sigma)
    assert u["clamp_lo"] == float(F32(F32(cal["p_bar"]) - three_over))
    assert u["clamp_hi"] == float(F32(F32(cal["p_bar"]) + three_over))
    assert u["g"] == 1.0 and u["g_raw"] == 1.0 and u["write_weight"] == [1.0]
    assert u["flags"] == 2 and u["unit_role"] == 0 and u["pair_mode"] == 0
    assert u["opp_unit_index"] == -1
    # c=0.31 时 alpha_abs/sigma < 3（不触 clamp 的边界条件）
    assert u["alpha_abs"] / cal["sigma"] < 3.0


def test_hook_register_inert_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """T2 桩验证：无 CXS_STEER_* 环境变量时 register() 直接返回、不 patch、不 import torch/vllm。"""
    from build.motivation_v2.emotion171 import vllm_steer_hook as hook

    for key in ("CXS_STEER_SPEC", "CXS_STEER_CAPTURE_DIR"):
        monkeypatch.delenv(key, raising=False)
    hook.reset_for_tests()
    hook.register()
    assert hook._STATE["patched"] is False
    assert hook._STATE["orig"] is None


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
