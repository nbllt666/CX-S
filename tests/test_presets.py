"""预设注册表（`presets[]` / `agents[]`）与 mapping_GA 映射契约（§8 / §9.1 / §10.1）。"""

from __future__ import annotations

import numpy as np
import pytest

from cx_steer.canonical import hash_canonical
from cx_steer.errors import ContractError
from cx_steer.presets import (
    AgentConfig,
    MappingGAConfig,
    PresetTable,
    default_mapping_ga,
    epsilon_pair,
    load_presets,
    mapping_ga,
    mapping_ga_sha256,
)
from cx_steer.types import Preset

DOC = {
    "presets": [
        {
            "name": "cat_daily",
            "version": 12,
            "k_add": 1.0,
            "epsilon": {"GDN": 0.05, "QSA": 0.07},
        },
        {
            "name": "work",
            "version": 3,
            "k_add": 1.5,
            "epsilon": {"GDN": 0.02, "QSA": 0.03},
        },
    ],
    "agents": [
        {"agent_id": 1, "preset": "cat_daily", "auto_authorize": False},
        {"agent_id": 2, "preset": "work", "auto_authorize": True},
    ],
}


# ------------------------------------------------------------------ load_presets
def test_load_presets_returns_preset_dict_and_agents():
    table = load_presets(DOC)

    assert isinstance(table, dict)
    assert isinstance(table, PresetTable)
    assert sorted(table) == ["cat_daily", "work"]
    assert isinstance(table["cat_daily"], Preset)
    assert table["cat_daily"].version == 12
    assert table["cat_daily"].k_add == 1.0
    assert epsilon_pair(table["cat_daily"]) == [0.05, 0.07]
    assert epsilon_pair(table["work"]) == [0.02, 0.03]

    assert table.agents[1] == AgentConfig(agent_id=1, preset="cat_daily", auto_authorize=False)
    assert table.agents[2].auto_authorize is True
    assert table.preset_of(2).name == "work"
    assert table.by_version(12).name == "cat_daily"
    assert table.by_version(99) is None


def test_load_presets_without_agents():
    table = load_presets({"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.2}}]})
    assert table.agents == {}
    assert table["p"].k_add == 1.0          # 默认 k_add


@pytest.mark.parametrize(
    "doc",
    [
        pytest.param(
            {"presets": [
                {"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}},
                {"name": "p", "version": 2, "epsilon": {"GDN": 0.1, "QSA": 0.1}},
            ]},
            id="duplicate-name",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "k_add": 0.0,
                          "epsilon": {"GDN": 0.1, "QSA": 0.1}}]},
            id="k_add-zero",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "k_add": -1.0,
                          "epsilon": {"GDN": 0.1, "QSA": 0.1}}]},
            id="k_add-negative",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.0}}]},
            id="epsilon-zero",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": -0.1}}]},
            id="epsilon-negative",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1}}]},
            id="epsilon-missing-group",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"FOO": 0.1, "QSA": 0.1}}]},
            id="epsilon-unknown-group",
        ),
        pytest.param(
            {"presets": [{"name": "", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}}]},
            id="empty-name",
        ),
        pytest.param({"presets": []}, id="empty-presets"),
        pytest.param({"agents": []}, id="missing-presets"),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}}],
             "agents": [{"agent_id": 1, "preset": "nope"}]},
            id="agent-unknown-preset",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}}],
             "agents": [
                 {"agent_id": 1, "preset": "p"},
                 {"agent_id": 1, "preset": "p"},
             ]},
            id="agent-duplicate-id",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}}],
             "agents": [{"agent_id": 0, "preset": "p"}]},
            id="agent-id-zero",
        ),
        pytest.param(
            {"presets": [{"name": "p", "version": 1, "epsilon": {"GDN": 0.1, "QSA": 0.1}}],
             "agents": [{"agent_id": 1, "preset": "p", "auto_authorize": "yes"}]},
            id="agent-auto-authorize-not-bool",
        ),
    ],
)
def test_load_presets_rejects(doc):
    with pytest.raises(ContractError):
        load_presets(doc)


def test_load_presets_rejects_non_object():
    with pytest.raises(ContractError):
        load_presets([])          # type: ignore[arg-type]


# ---------------------------------------------------------------- mapping_GA
def test_default_mapping_ga_doc():
    doc = default_mapping_ga()
    assert doc == {
        "version": 1,
        "alpha_scale": 0.02,
        "mu_ref": 0.0,
        "gain_scale": 0.30,
        "p_ref_valence": pytest.approx(1.0 / 3.0),
        "g_raw_floor": 0.0,
    }
    assert MappingGAConfig.from_dict(doc) == MappingGAConfig()


def test_mapping_ga_monotonic_in_mu():
    cfg = MappingGAConfig()
    values = [mapping_ga(mu, 1.0, 1.0 / 3.0, cfg)["alpha_norm"] for mu in (-1.0, 0.0, 1.0, 2.0)]
    assert values == sorted(values)
    assert values[1] == 0.0
    assert mapping_ga(0.5, 1.0, 1.0 / 3.0, cfg)["alpha_norm"] == pytest.approx(0.01, rel=1e-6)


def test_mapping_ga_monotonic_in_p_valence_and_reference():
    cfg = MappingGAConfig()
    g_values = [mapping_ga(0.0, 1.0, p, cfg)["g_raw"] for p in (0.0, 1.0 / 3.0, 1.0)]
    assert g_values == sorted(g_values)
    assert g_values[1] == pytest.approx(1.0, abs=1e-7)
    assert mapping_ga(0.0, 1.0, 1.0, cfg)["g_raw"] == pytest.approx(1.2, rel=1e-6)


def test_mapping_ga_g_raw_floor_clamps():
    cfg = MappingGAConfig()
    out = mapping_ga(0.0, 1.0, -5.0, cfg)
    assert out["g_raw"] == 0.0

    lifted = MappingGAConfig(g_raw_floor=0.5)
    assert mapping_ga(0.0, 1.0, -5.0, lifted)["g_raw"] == pytest.approx(0.5, rel=1e-7)


def test_mapping_ga_values_are_float32():
    out = mapping_ga(0.3123, 1.0, 0.1187, MappingGAConfig())
    for value in out.values():
        assert value == float(np.float32(value))
    assert set(out) == {"alpha_norm", "g_raw"}


def test_mapping_ga_kappa_only_validated_not_applied():
    cfg = MappingGAConfig()
    assert mapping_ga(0.4, 0.2, 0.5, cfg) == mapping_ga(0.4, 1.0, 0.5, cfg)
    with pytest.raises(ContractError):
        mapping_ga(0.4, 1.5, 0.5, cfg)
    with pytest.raises(ContractError):
        mapping_ga(float("nan"), 1.0, 0.5, cfg)
    with pytest.raises(ContractError):
        mapping_ga(0.4, 1.0, float("inf"), cfg)


def test_mapping_ga_accepts_dict_cfg():
    assert mapping_ga(0.5, 1.0, 0.5, default_mapping_ga()) == mapping_ga(
        0.5, 1.0, 0.5, MappingGAConfig()
    )


def test_mapping_ga_config_validation():
    with pytest.raises(ContractError):
        MappingGAConfig.from_dict({"version": 0})
    with pytest.raises(ContractError):
        MappingGAConfig.from_dict({"g_raw_floor": -0.1})
    with pytest.raises(ContractError):
        MappingGAConfig.from_dict({"alpha_scale": float("nan")})
    with pytest.raises(ContractError):
        MappingGAConfig.from_dict("not-a-doc")


# ------------------------------------------------------------ mapping_GA 哈希
def test_mapping_ga_sha256_is_stable_and_matches_canonical():
    doc = default_mapping_ga()
    sha = mapping_ga_sha256(doc)
    assert sha == mapping_ga_sha256(default_mapping_ga())
    assert sha == mapping_ga_sha256(MappingGAConfig())
    assert sha == hash_canonical(doc)
    assert len(sha) == 64 and sha == sha.lower()


def test_mapping_ga_sha256_changes_when_field_changes():
    base = default_mapping_ga()
    sha = mapping_ga_sha256(base)
    for key, value in (
        ("version", 2),
        ("alpha_scale", 0.021),
        ("mu_ref", 0.01),
        ("gain_scale", 0.31),
        ("p_ref_valence", 0.34),
        ("g_raw_floor", 0.01),
    ):
        changed = dict(base)
        changed[key] = value
        assert mapping_ga_sha256(changed) != sha, f"{key} 改动未改变哈希（无法触发重放）"
