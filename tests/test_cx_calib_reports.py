"""`cx_calib` 实验报告：7 段齐全、JSON 字段对应、汇总表不重复表头、A10 缺失写「未测」。

覆盖：
- `write_job_report` 产出 `.md` + `.json`，7 个必填二级标题齐全且顺序固定；
- JSON 的 `job / samples / layers / quality / tau / kl / a10 / artifacts / conclusion` 与 Markdown 对应；
- A10：残差 dump 缺失 → 段落写「未测」+ 原因；dump 存在 → 调 `tools/check_norm_bound` 得比值与 λ；
- `append_experiment_row`：首次建表头、再次追加不重复表头、同一方向 id 不重复追加；
- `read_report`：存在返回 Markdown，缺失/非法 id 抛 `FileNotFoundError`。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cx_calib.app import create_app
from cx_calib.config import CalibConfig
from cx_calib.reports import (
    EXPERIMENT_FILENAME,
    EXPERIMENT_HEADER,
    REQUIRED_SECTIONS,
    append_experiment_row,
    read_report,
    write_job_report,
)

DIR_ID = "calm_focus_20261205190000"


def _config(tmp_path: Path) -> CalibConfig:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    return CalibConfig(
        root=tmp_path,
        directions_dir=tmp_path / "directions",
        reports_dir=reports_dir,
        model_config=tmp_path / "qwen36_wsl.yaml",
        tokenizer=tmp_path / "tokenizer",
        engine_exe=tmp_path / "strata-q36",
    )


def _job(dir_id: str = DIR_ID, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "id": dir_id,
        "name": "平静专注",
        "state": "done",
        "created_at": "2026-12-05T11:00:00+00:00",
        "finished_at": "2026-12-05T11:05:00+00:00",
        "slot": 0,
        "slot_neg": 1,
        "layers": [1, 2, 3, 4],
        "direction_ids": {
            "pos": "custom_calm_focus_pos",
            "neg": "custom_calm_focus_neg",
        },
        "request": {"name": "平静专注", "slot": None, "alpha_norm": 0.02, "g_raw": 1.0, "kappa": 0.8},
        "samples": {
            "pos_count": 4,
            "neg_count": 4,
            "tokens_total": 32,
            "tokens_max": 4,
            "rows": [{"name": "pos_00", "tokens": 4}],
            "pos_sha256": "a" * 64,
            "neg_sha256": "b" * 64,
        },
    }
    job.update(overrides)
    return job


def _metrics() -> dict[str, Any]:
    return {
        "samples": _job()["samples"],
        "layers": {
            "1": {"group": "GDN", "p_bar": 0.12, "sigma": 1.5, "h_norm": 21.7, "tau": 2.29},
            "3": {"group": "QSA", "p_bar": -0.03, "sigma": 2.1, "h_norm": 30.4, "tau": 4.67},
        },
        "quality": {"cos_pos_neg": 0.08, "d_prime": 2.4, "auc": 0.93},
        "tau": {"gdn": 2.2953, "qsa": 4.6739, "meta_sha256": "c" * 64},
        "kl": {
            "status": "ok",
            "target_layer": 3,
            "steps": 2,
            "summary": {
                "max_kl_decode": 2.5e-06,
                "max_js_decode": 6.1e-07,
                "max_abs_dlogit_decode": 0.47,
                "top1_flips": 0,
                "pos0_bitwise_identical": True,
            },
            "rows": [
                {
                    "pos": 0,
                    "phase": "prompt",
                    "kl": 0.0,
                    "js": 0.0,
                    "max_abs_dlogit": 0.0,
                    "top1_identity": 11,
                    "top1_steer": 11,
                },
                {
                    "pos": 1,
                    "phase": "decode",
                    "kl": 2.5e-06,
                    "js": 6.1e-07,
                    "max_abs_dlogit": 0.47,
                    "top1_identity": 12,
                    "top1_steer": 12,
                },
            ],
        },
    }


def _artifacts(tmp_path: Path, *, with_dump: bool = False) -> dict[str, Any]:
    out_dir = tmp_path / "directions" / DIR_ID
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, Any] = {
        "dir": str(out_dir),
        "dump_dir": str(out_dir / ".dump"),
        "steer_json": None,
        "files": ["pairs.json", "calib.json"],
        "manifest_sha256": "d" * 64,
        "model": "qwen3.6:35a3b",
        "target_layer": 3,
    }
    if not with_dump:
        return artifacts

    dump = out_dir / ".dump"
    dump.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    data = rng.normal(size=(40, 3, 2048)).astype(np.float32)
    (dump / "pos_00.bin").write_bytes(data.tobytes())
    (dump / "pos_00.json").write_text(
        json.dumps({"magic": "cx-residual-dump", "num_layers": 40, "tokens": 3, "hidden": 2048}),
        encoding="utf-8",
    )
    (out_dir / "calib.json").write_text(json.dumps({"layers": {}}), encoding="utf-8")
    (out_dir / "steer_vectors.json").write_text(
        json.dumps({"directions": {"0": {str(layer): [0.1] * 2048 for layer in range(40)}}}),
        encoding="utf-8",
    )
    steer_json = out_dir / "steer_replay_layer3_calm_focus.json"
    steer_json.write_text(
        json.dumps(
            {
                "units": [
                    {
                        "layer": 3,
                        "dir_slot": 0,
                        "inv_sigma": 2.0,
                        "p_bar": 0.0,
                        "alpha_abs": 0.01,
                        "g": 1.0,
                        "clamp_lo": -3.0,
                        "clamp_hi": 3.0,
                        "write_weight": [1.0],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    artifacts["steer_json"] = str(steer_json)
    return artifacts


# --------------------------------------------------------------------------
# 报告内容
# --------------------------------------------------------------------------
def test_report_contains_all_required_sections(tmp_path: Path) -> None:
    config = _config(tmp_path)
    metrics = _metrics()
    md_path, json_path = write_job_report(
        config, _job(), _artifacts(tmp_path), metrics
    )
    assert md_path.name == f"custom_direction_{DIR_ID}.md"
    assert json_path.name == f"custom_direction_{DIR_ID}.json"

    markdown = md_path.read_text(encoding="utf-8")
    positions = [markdown.index(section) for section in REQUIRED_SECTIONS]
    assert positions == sorted(positions), "7 段必须按固定顺序出现"
    assert "平静专注" in markdown
    assert "custom_calm_focus_pos" in markdown
    assert "2.2953" in markdown        # τ_GDN 落地
    assert "0.93" in markdown          # AUC

    document = json.loads(json_path.read_text(encoding="utf-8"))
    for key in ("job", "samples", "layers", "quality", "tau", "kl", "a10", "artifacts",
                "conclusion", "known_limits"):
        assert key in document, key
    assert document["job"]["id"] == DIR_ID
    assert document["samples"]["tokens_total"] == 32
    assert document["quality"]["d_prime"] == 2.4
    assert document["tau"]["gdn"] == 2.2953
    assert document["kl"]["summary"]["top1_flips"] == 0
    assert document["artifacts"]["dir"].endswith(DIR_ID)


def test_report_marks_a10_untested_when_dump_missing(tmp_path: Path) -> None:
    config = _config(tmp_path)
    metrics = _metrics()
    md_path, json_path = write_job_report(config, _job(), _artifacts(tmp_path), metrics)

    markdown = md_path.read_text(encoding="utf-8")
    a10_section = markdown.split(REQUIRED_SECTIONS[5])[1].split(REQUIRED_SECTIONS[6])[0]
    assert "未测" in a10_section
    assert "dump" in a10_section

    document = json.loads(json_path.read_text(encoding="utf-8"))
    assert document["a10"]["status"] == "未测"
    assert document["a10"]["reason"]


def test_report_computes_a10_when_dump_present(tmp_path: Path) -> None:
    config = _config(tmp_path)
    metrics = _metrics()
    artifacts = _artifacts(tmp_path, with_dump=True)
    md_path, json_path = write_job_report(config, _job(), artifacts, metrics)

    document = json.loads(json_path.read_text(encoding="utf-8"))
    a10 = document["a10"]
    assert a10["status"] in ("PASS", "FAIL")
    assert a10["status"] != "未测", a10.get("reason")
    assert a10["rows"] >= 1
    assert "max_ratio_final" in a10
    assert "lambda_min" in a10 and "lambda_max" in a10
    assert Path(a10["out"]).is_file()

    markdown = md_path.read_text(encoding="utf-8")
    a10_section = markdown.split(REQUIRED_SECTIONS[5])[1].split(REQUIRED_SECTIONS[6])[0]
    assert "未测" not in a10_section
    assert a10["status"] in a10_section


# --------------------------------------------------------------------------
# 汇总表
# --------------------------------------------------------------------------
def test_append_experiment_row_creates_header_once(tmp_path: Path) -> None:
    config = _config(tmp_path)
    first = _metrics()
    write_job_report(config, _job(), _artifacts(tmp_path), first)
    path = append_experiment_row(config, _job(), first)

    second = _metrics()
    other = _job("focus_20261205191000")
    write_job_report(config, other, _artifacts(tmp_path), second)
    append_experiment_row(config, other, second)

    text = path.read_text(encoding="utf-8")
    assert path.name == EXPERIMENT_FILENAME
    assert text.count(EXPERIMENT_HEADER) == 1
    assert DIR_ID in text and "focus_20261205191000" in text

    again = append_experiment_row(config, _job(), _metrics())
    assert again.read_text(encoding="utf-8").count(DIR_ID) == 1


# --------------------------------------------------------------------------
# 读取接口
# --------------------------------------------------------------------------
def test_read_report_roundtrip_and_missing(tmp_path: Path) -> None:
    config = _config(tmp_path)
    with pytest.raises(FileNotFoundError):
        read_report(config, DIR_ID)

    write_job_report(config, _job(), _artifacts(tmp_path), _metrics())
    markdown = read_report(config, DIR_ID)
    assert markdown.startswith("# 自定义方向标定报告")

    with pytest.raises(FileNotFoundError):
        read_report(config, "../etc/passwd")


# --------------------------------------------------------------------------
# 路由（Task 5.3）
# --------------------------------------------------------------------------
def test_report_route_serves_markdown(tmp_path: Path) -> None:
    config = _config(tmp_path)
    app = create_app(config)
    with TestClient(app) as client:
        missing = client.get("/v1/directions/calm_v1/report")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "report_not_found"

        write_job_report(config, _job(), _artifacts(tmp_path), _metrics())
        response = client.get(f"/v1/directions/{DIR_ID}/report")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/markdown")
        assert response.text.startswith("# 自定义方向标定报告")
