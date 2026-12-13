"""实验报告：`custom_direction_<id>.{md,json}` 双份 + 汇总表追加 + Markdown 读取。

口径：
- Markdown 必须含 7 个二级标题（`REQUIRED_SECTIONS`），缺一即视为报告不完整
  （`write_job_report` 生成后自检，缺失直接抛 `ValueError`，不写半份报告）；
- 同名 `.json` 与 Markdown 字段一一对应（`job / samples / layers / quality / tau /
  kl / a10 / artifacts / conclusion`）；
- A10 段调用 `cx_steer.a10.check()` 离线复算：残差 dump 已在作业收尾删除时
  写「未测」并说明原因（不伪造数字）；
- 汇总表 `calibration_experiments.md` 表头只在缺失时创建一次，同一方向 id 不重复追加。
"""

from __future__ import annotations

import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from .config import CalibConfig

#: 仓库根（`cx_calib/reports.py` → `cx_calib` → `<root>`）
REPO_ROOT: Path = Path(__file__).resolve().parents[1]
TOOLS_DIR: Path = REPO_ROOT / "tools"

#: 报告必须包含的二级标题（顺序即 Markdown 中的顺序）
REQUIRED_SECTIONS: tuple[str, ...] = (
    "## 1. 样本与 token 统计",
    "## 2. 逐层标定量（p̄/σ/‖h‖）",
    "## 3. 方向质量（cos / d' / AUC）",
    "## 4. τ 标定",
    "## 5. 注入前后 logits 对照",
    "## 6. A10 范数上界",
    "## 7. 结论与已知限制",
)

#: 汇总表文件名与表头
EXPERIMENT_FILENAME = "calibration_experiments.md"
EXPERIMENT_HEADER = "| 时间 | 方向 | 样本数 | d' | τ_GDN | τ_QSA | KL_max | A10 比值 | 结论 |"
EXPERIMENT_SEPARATOR = "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"

#: 报告文件名前缀
REPORT_PREFIX = "custom_direction_"

#: 方向 id 白名单（防路径穿越；与 `jobs.JOB_ID_PATTERN` 同口径）
REPORT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_]*$")

#: 已知限制（固定披露项，不随作业成功而消失）
KNOWN_LIMITS: tuple[str, ...] = (
    "τ 与 p̄/σ 依赖本次标定样本的分布；样本分布漂移（画风/语种/场景变化）必须重标。",
    "只标定作业请求的层集合；未列出的层没有标定量，注入前需 `layers` 覆盖目标层。",
    "KL/JS/top-1 对拍只覆盖一条 prompt 与 8 步 decode，是抽样证据而非全分布保证。",
    "A10 是离线保守复算（`λ = min(1, ε‖H‖/‖Y‖)`，不含 δ 收缩项），与 kernel 逐 bit 一致需端到端复核。",
    "方向槽位上限 16（`cx_steer` graph-safe 期定死）；标定次数累积会耗尽 slot。",
    "probe 阶段独立引擎进程独占 GPU，作业期间在线推理不可用（`max_jobs=1`）。",
)


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _num(value: Any, digits: int = 4) -> str:
    """数值格式化（`None` / 非有限 → "—"，避免报告里出现 nan/inf）。"""
    if value is None or isinstance(value, bool):
        return "—"
    if not isinstance(value, (int, float)):
        return str(value)
    number = float(value)
    if not math.isfinite(number):
        return "—"
    return f"{number:.{digits}f}"


def _report_paths(config: CalibConfig, dir_id: str) -> tuple[Path, Path]:
    base = Path(config.reports_dir) / f"{REPORT_PREFIX}{dir_id}"
    return base.with_suffix(".md"), base.with_suffix(".json")


def read_report(config: CalibConfig, dir_id: str) -> str:
    """读取某方向的 Markdown 报告。

    Raises:
        FileNotFoundError: 方向 id 非法或报告不存在（路由层转 404）。
    """
    if not REPORT_ID_PATTERN.match(dir_id or ""):
        raise FileNotFoundError(f"非法方向 id: {dir_id!r}")
    md_path, _ = _report_paths(config, dir_id)
    if not md_path.is_file():
        raise FileNotFoundError(f"报告不存在: {md_path}")
    return md_path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# A10 复算
# --------------------------------------------------------------------------
def _a10_check(artifacts: Mapping[str, Any], metrics: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """优先用作业期已算好的 A10（`metrics.a10`），没有再调 `cx_steer.a10.check()`；都不可算写「未测」+ 原因。"""
    cached = (metrics or {}).get("a10")
    if isinstance(cached, Mapping) and str(cached.get("status", "")).upper() in ("PASS", "FAIL"):
        return dict(cached)
    dump_dir = artifacts.get("dump_dir")
    steer_json = artifacts.get("steer_json")
    out_dir = artifacts.get("dir")
    if not dump_dir or not Path(str(dump_dir)).is_dir():
        return {
            "status": "未测",
            "reason": "残差 dump 在作业收尾时已删除（省空间），A10 需重跑 probe 才能复算",
        }
    if not steer_json or not Path(str(steer_json)).is_file():
        return {"status": "未测", "reason": "缺少 steer-json（KL 对拍阶段未产出编译单元）"}
    if not out_dir:
        return {"status": "未测", "reason": "缺少产物目录"}
    tools = str(TOOLS_DIR)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    try:
        from cx_steer import a10 as check_norm_bound  # noqa: PLC0415 - 惰性 import（只有出报告时才需要）

        out_path = Path(str(out_dir)) / "a10.json"
        summary = check_norm_bound.check(
            str(dump_dir),
            str(out_dir),
            str(steer_json),
            model=str(artifacts.get("model") or "qwen3.6:35a3b"),
            out_path=str(out_path),
        )
    except Exception as exc:  # noqa: BLE001 - 复算失败只影响报告段落
        return {
            "status": "未测",
            "reason": f"A10 复算失败：{type(exc).__name__}: {exc}",
        }

    lambdas: list[float] = []
    try:
        rows = json.loads(Path(out_path).read_text(encoding="utf-8")).get("rows", [])
        lambdas = [float(row["lambda_min"]) for row in rows if "lambda_min" in row]
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        lambdas = []
    result: dict[str, Any] = {
        "status": str(summary.get("verdict", "未测")),
        "max_ratio_final": float(summary.get("max_ratio_final", 0.0)),
        "max_ratio_layer": int(summary.get("max_ratio_layer", 0)),
        "margin": float(summary.get("margin", 0.0)),
        "rows": int(summary.get("row_count", 0)),
        "pass_count": int(summary.get("pass_count", 0)),
        "out": str(out_path),
    }
    if lambdas:
        result["lambda_min"] = min(lambdas)
        result["lambda_max"] = max(lambdas)
    return result


# --------------------------------------------------------------------------
# 结论
# --------------------------------------------------------------------------
def _verdict(metrics: Mapping[str, Any]) -> dict[str, Any]:
    """综合结论（不掩饰未测项）。"""
    quality = metrics.get("quality") or {}
    a10 = metrics.get("a10") or {}
    kl = metrics.get("kl") or {}
    notes: list[str] = []
    d_prime = quality.get("d_prime")
    if isinstance(d_prime, (int, float)):
        notes.append("方向可分（d'≥1）" if float(d_prime) >= 1.0 else "方向可分性偏弱（d'<1）")
    status = str(a10.get("status") or "未测")
    notes.append({"PASS": "A10 通过", "FAIL": "A10 越界"}.get(status, "A10 未测"))
    notes.append("KL 对拍完成" if str(kl.get("status")) == "ok" else "KL 对拍未完成")
    return {"summary": "；".join(notes), "notes": notes}


# --------------------------------------------------------------------------
# 报告生成
# --------------------------------------------------------------------------
def _section_samples(job: Mapping[str, Any], samples: Mapping[str, Any]) -> list[str]:
    lines = [
        "## 1. 样本与 token 统计",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 方向 id | `{job.get('id')}` |",
        f"| 方向名 | {job.get('name')} |",
        f"| 状态 | {job.get('state')} |",
        f"| 正极样本数 | {samples.get('pos_count', 0)} |",
        f"| 负极样本数 | {samples.get('neg_count', 0)} |",
        f"| token 总数 | {samples.get('tokens_total', 0)} |",
        f"| 单条最大 token | {samples.get('tokens_max', 0)} |",
        f"| 目标层（KL/A10） | {job.get('target_layer', '—')} |",
        f"| 槽位（正 / 负） | {job.get('slot', '—')} / {job.get('slot_neg', '—')} |",
        f"| 正极样本 sha256 | `{str(samples.get('pos_sha256') or '')[:16]}…` |",
        f"| 负极样本 sha256 | `{str(samples.get('neg_sha256') or '')[:16]}…` |",
        "",
    ]
    rows = samples.get("rows") or []
    if rows:
        lines += ["| 样本 | tokens |", "| --- | --- |"]
        lines += [f"| {row.get('name')} | {row.get('tokens')} |" for row in rows]
        lines.append("")
    return lines


def _section_layers(layers: Mapping[str, Any]) -> list[str]:
    lines = [
        "## 2. 逐层标定量（p̄/σ/‖h‖）",
        "",
        "沿对照轴 `â = unit(mean(pos) − mean(neg))` 统计（尾部 16 token）；`τ` 按层组取值。",
        "",
        "| 层 | 组 | p̄ | σ | ‖h‖ | τ |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for key in sorted(layers, key=lambda item: int(item)):
        row = layers[key]
        lines.append(
            f"| {key} | {row.get('group', '—')} | {_num(row.get('p_bar'))} | "
            f"{_num(row.get('sigma'))} | {_num(row.get('h_norm'), 2)} | {_num(row.get('tau'))} |"
        )
    if not layers:
        lines.append("| — | — | — | — | — | — |")
    lines.append("")
    return lines


def _section_quality(quality: Mapping[str, Any]) -> list[str]:
    return [
        "## 3. 方向质量（cos / d' / AUC）",
        "",
        "| 指标 | 值 | 说明 |",
        "| --- | --- | --- |",
        f"| cos(pos, neg) | {_num(quality.get('cos_pos_neg'))} | 两极单位向量（各自相对语料质心）的夹角余弦；"
        "8+8 均衡语料下两极天然反向（≈ −1），明显偏离 −1 才说明两极不对称 |",
        f"| d' | {_num(quality.get('d_prime'))} | `(μ_pos − μ_neg)/pooled σ`，沿对照轴逐层计算后取均值 |",
        f"| AUC | {_num(quality.get('auc'))} | token 级可分性（0.5 = 随机） |",
        "",
    ]


def _section_tau(tau: Mapping[str, Any]) -> list[str]:
    return [
        "## 4. τ 标定",
        "",
        "`τ_g = max(0, p99(|⟨h, â⟩ − p̄|))`，GDN / QSA 两桶各自取 p99（与 "
        "`calibrate_from_residuals.calibrate()` 同口径）；线上 `δ = max(s·q − τ, 0)`。",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| τ_GDN | {_num(tau.get('gdn'))} |",
        f"| τ_QSA | {_num(tau.get('qsa'))} |",
        f"| τ_calib_meta_sha256 | `{str(tau.get('meta_sha256') or '')}` |",
        "",
    ]


def _section_kl(kl: Mapping[str, Any]) -> list[str]:
    lines = ["## 5. 注入前后 logits 对照", ""]
    if str(kl.get("status")) != "ok":
        error = kl.get("error") or {}
        lines += [
            f"本次未取得对数比对照：`{error.get('code', 'unknown')}` {error.get('message', '')}".strip(),
            "",
        ]
        return lines
    summary = kl.get("summary") or {}
    lines += [
        "同一 prompt、同一引擎、temperature=0；pos0 是 prompt 相位（不注入），pos1+ 是 decode 相位。",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
        f"| max KL(注入‖恒等) | {_num(summary.get('max_kl_decode'), 6)} |",
        f"| max JS | {_num(summary.get('max_js_decode'), 6)} |",
        f"| max｜Δlogit｜ | {_num(summary.get('max_abs_dlogit_decode'))} |",
        f"| top-1 翻转数 | {summary.get('top1_flips', 0)} |",
        f"| pos0 逐字节一致 | {summary.get('pos0_bitwise_identical')} |",
        f"| 注入层 / 步数 | {kl.get('target_layer', '—')} / {kl.get('steps', '—')} |",
        "",
    ]
    rows = kl.get("rows") or []
    if rows:
        lines += ["| pos | 相位 | KL | JS | max｜Δlogit｜ | top-1（恒等→注入） |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for row in rows:
            lines.append(
                f"| {row.get('pos')} | {row.get('phase')} | {_num(row.get('kl'), 6)} | "
                f"{_num(row.get('js'), 6)} | {_num(row.get('max_abs_dlogit'))} | "
                f"{row.get('top1_identity')} → {row.get('top1_steer')} |"
            )
        lines.append("")
    return lines


def _section_a10(a10: Mapping[str, Any]) -> list[str]:
    lines = ["## 6. A10 范数上界", ""]
    status = str(a10.get("status") or "未测")
    if status == "未测":
        lines += [f"未测：{a10.get('reason') or 'A10 复算不可用'}", ""]
        return lines
    lines += [
        "`λ = min(1, ε‖H‖_F/‖Y‖_F)`、`ΔH_final = λΔH`（不含 δ 项，保守口径）；判据 "
        "`max‖ΔH_final‖/‖H‖ ≤ ε_g`。",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 结论 | {status} |",
        f"| max‖ΔH_final‖/‖H‖ | {_num(a10.get('max_ratio_final'), 6)} |",
        f"| 最差层 | {a10.get('max_ratio_layer', '—')} |",
        f"| 余量（ε − 比值） | {_num(a10.get('margin'), 6)} |",
        f"| λ 区间 | [{_num(a10.get('lambda_min'), 4)}, {_num(a10.get('lambda_max'), 4)}] |",
        f"| 通过行数 | {a10.get('pass_count', 0)} / {a10.get('rows', 0)} |",
        "",
    ]
    return lines


def _section_conclusion(conclusion: Mapping[str, Any], metrics: Mapping[str, Any]) -> list[str]:
    lines = [
        "## 7. 结论与已知限制",
        "",
        f"**结论**：{conclusion.get('summary') or '—'}",
        "",
        "已知限制：",
        "",
    ]
    lines += [f"- {item}" for item in KNOWN_LIMITS]
    kl = metrics.get("kl") or {}
    if str(kl.get("status")) != "ok":
        error = kl.get("error") or {}
        lines.append(
            f"- 本作业 KL 对拍未完成（`{error.get('code', 'unknown')}`）：{error.get('message', '')}"
        )
    a10 = metrics.get("a10") or {}
    if str(a10.get("status")) == "未测":
        lines.append(f"- 本作业 A10 未测：{a10.get('reason') or '不可用'}")
    lines.append("")
    return lines


def write_job_report(
    config: CalibConfig,
    job: Mapping[str, Any],
    artifacts: Mapping[str, Any],
    metrics: dict[str, Any],
) -> tuple[Path, Path]:
    """生成 `custom_direction_<id>.md` + 同名 `.json`，返回两个落盘路径。

    Args:
        config: 服务配置（用 `reports_dir`）。
        job: 作业文档（`job.json` 的公开字段）。
        artifacts: 实体路径（`dir` / `dump_dir` / `steer_json` / `model` / `files`）。
        metrics: 作业指标（会被写入 `a10` 与 `conclusion` 两个子项）。

    Returns:
        `(md_path, json_path)`。

    Raises:
        ValueError: 生成后的 Markdown 缺少任一必填二级标题（不写半份报告）。
    """
    dir_id = str(job.get("id") or "")
    if not REPORT_ID_PATTERN.match(dir_id):
        raise ValueError(f"非法方向 id: {dir_id!r}")
    md_path, json_path = _report_paths(config, dir_id)
    md_path.parent.mkdir(parents=True, exist_ok=True)

    metrics["a10"] = _a10_check(artifacts, metrics)
    metrics["conclusion"] = _verdict(metrics)

    samples = dict(metrics.get("samples") or job.get("samples") or {})
    layers = dict(metrics.get("layers") or {})
    quality = dict(metrics.get("quality") or {})
    tau = dict(metrics.get("tau") or {})
    kl = dict(metrics.get("kl") or {})

    job_view = {
        "id": dir_id,
        "name": job.get("name"),
        "state": job.get("state"),
        "created_at": job.get("created_at"),
        "finished_at": job.get("finished_at"),
        "slot": job.get("slot"),
        "slot_neg": job.get("slot_neg"),
        "layers": job.get("layers"),
        "direction_ids": job.get("direction_ids"),
        "target_layer": artifacts.get("target_layer") or kl.get("target_layer"),
        "request": job.get("request"),
    }

    lines: list[str] = [
        f"# 自定义方向标定报告：{job.get('name')}",
        "",
        f"- 作业 id：`{dir_id}`",
        f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 模型档案：`{artifacts.get('model') or '—'}`",
        f"- 方向 id：正极 `{(job.get('direction_ids') or {}).get('pos')}` / "
        f"负极 `{(job.get('direction_ids') or {}).get('neg')}`",
        f"- 产物目录：`{artifacts.get('dir')}`（8 件契约产物 + `manifest.json`）",
        "",
    ]
    lines += _section_samples(job_view, samples)
    lines += _section_layers(layers)
    lines += _section_quality(quality)
    lines += _section_tau(tau)
    lines += _section_kl(kl)
    lines += _section_a10(metrics["a10"])
    lines += _section_conclusion(metrics["conclusion"], metrics)
    markdown = "\n".join(lines).rstrip() + "\n"

    missing = [section for section in REQUIRED_SECTIONS if section not in markdown]
    if missing:
        raise ValueError(f"报告缺少必填段落 {missing}（拒绝写半份报告）")

    document = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "job": job_view,
        "samples": samples,
        "layers": layers,
        "quality": quality,
        "tau": tau,
        "kl": kl,
        "a10": metrics["a10"],
        "conclusion": metrics["conclusion"],
        "artifacts": {
            "dir": artifacts.get("dir"),
            "files": list(artifacts.get("files") or []),
            "manifest_sha256": artifacts.get("manifest_sha256"),
            "steer_json": artifacts.get("steer_json"),
        },
        "known_limits": list(KNOWN_LIMITS),
    }

    md_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return md_path, json_path


# --------------------------------------------------------------------------
# 汇总表
# --------------------------------------------------------------------------
def append_experiment_row(
    config: CalibConfig, job: Mapping[str, Any], metrics: Mapping[str, Any]
) -> Path:
    """追加一行摘要到 `calibration_experiments.md`（表头只在缺失时创建）。"""
    path = Path(config.reports_dir) / EXPERIMENT_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    quality = metrics.get("quality") or {}
    tau = metrics.get("tau") or {}
    kl = metrics.get("kl") or {}
    a10 = metrics.get("a10") or {}
    summary = (kl.get("summary") or {}) if isinstance(kl, Mapping) else {}
    conclusion = metrics.get("conclusion") or _verdict(metrics)

    dir_id = str(job.get("id") or "")
    a10_ratio = a10.get("max_ratio_final")
    row = "| {time} | {name}（`{dir_id}`） | {samples} | {d_prime} | {tau_gdn} | {tau_qsa} | {kl} | {a10} | {verdict} |".format(
        time=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
        name=job.get("name"),
        dir_id=dir_id,
        samples=int((job.get("samples") or {}).get("pos_count", 0))
        + int((job.get("samples") or {}).get("neg_count", 0)),
        d_prime=_num(quality.get("d_prime"), 3),
        tau_gdn=_num(tau.get("gdn"), 3),
        tau_qsa=_num(tau.get("qsa"), 3),
        kl=_num(summary.get("max_kl_decode"), 6),
        a10=_num(a10_ratio, 6) if a10_ratio is not None else str(a10.get("status") or "未测"),
        verdict=str(conclusion.get("summary") or "—").replace("|", "/"),
    )

    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if dir_id and f"`{dir_id}`" in existing:
        return path  # 同一方向不重复追加（重跑作业会有新 id）
    lines: list[str] = []
    if not existing.strip():
        lines += ["# 自定义方向标定汇总", ""]
    if EXPERIMENT_HEADER not in existing:
        lines += [EXPERIMENT_HEADER, EXPERIMENT_SEPARATOR]
    lines.append(row)
    text = "\n".join(lines) + "\n"
    if existing and not existing.endswith("\n"):
        text = "\n" + text
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


__all__ = [
    "EXPERIMENT_FILENAME",
    "EXPERIMENT_HEADER",
    "KNOWN_LIMITS",
    "REPORT_PREFIX",
    "REQUIRED_SECTIONS",
    "append_experiment_row",
    "read_report",
    "write_job_report",
]
