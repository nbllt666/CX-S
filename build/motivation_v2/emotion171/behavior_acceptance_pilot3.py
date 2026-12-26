#!/usr/bin/env python3
"""T0.2 行为层验收 pilot3 精简档（engine layer 19，首版 3 词）。

按 2026-12-20 人类授权与 `behavior_acceptance_protocol_proposal.md` 默认值执行：
  * Q1-B：内部意图脑风格 prompt 30 条（生活/职场/社交各 10，去泄漏，落盘 behavior_prompts_v1.json）；
  * Q2-A：判据 `|mean_delta|>=1.0` ∧ 同向 `>=20/30` ∧ `|mean_delta| > noise_floor_max+0.5`
          ∧ 至少 1 轴命中 ∧ `noise_floor_max<=0.5`；硬约束：注入记录 identity_ok=true 且
          inject_failures=0、裁判解析失败率 <5%、裁判阶段无 steer_audit 行；
          `pass = (scope==internal_intent_brain) ∧ (accepted_words 非空) ∧ 硬约束满足`；
  * Q3-B：精简档 `N=30, R_base=3, R_inj=2, c∈{0.3}` → 生成 90+180=270 次 GEN，裁判 270 次 = 540 次 GEN；
  * Q4-A：同引擎归零盲评（rubric_version=ba-3axis-v1）+ 人工抽检盲评表（人类回填，status=pending）；
  * Q5-D：3 词闭环后停止，不自动 promote 任何方向。

复用 `t7_behavior_ab.py` 的 `ask/parse_scores` 与 `t7_inject.py` 的 `Engine/steer_line/build_unit`
（import 复用，不修改这两个脚本）。方向表 `steer_vectors_loadable.json` 带 `test_only=true` /
`status=draft`，仅用于本轮行为层探索验收，不修改 catalog / registration / calibration。

输出（全部落在 data/reports/motivation_v2/）：
  * behavior_acceptance_pilot3.json / .md
  * behavior_ab_raw_pilot3.json
  * behavior_spotcheck_pilot3.json
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import t7_behavior_ab as T7B  # noqa: E402
import t7_inject as T7  # noqa: E402

ROOT = T7.ROOT
EMOTION_DIR = ROOT / "data" / "generated" / "emotion171"
REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
PROMPTS_PATH = REPORT_DIR / "behavior_prompts_v1.json"
TABLE = EMOTION_DIR / "steer_vectors_loadable.json"
OUT_REPORT_JSON = REPORT_DIR / "behavior_acceptance_pilot3.json"
OUT_REPORT_MD = REPORT_DIR / "behavior_acceptance_pilot3.md"
OUT_RAW = REPORT_DIR / "behavior_ab_raw_pilot3.json"
OUT_SPOT = REPORT_DIR / "behavior_spotcheck_pilot3.json"

T0 = time.time()

# ---- 协议参数（Q1-B / Q2-A / Q3-B / Q4-A / Q5-D） ----
PROTOCOL_VERSION = "ba-3axis-v1"
RUBRIC_VERSION = "ba-3axis-v1"
SCOPE = "internal_intent_brain"
WORDS = tuple(T7B.WORDS)               # ("jealous", "afraid", "nostalgic")
C_VALUES = (0.3,)
N_PROMPTS = 30
R_BASE = 3
R_INJ = 2
MAX_NEW = T7B.MAX_NEW                  # 64
JUDGE_MAX_NEW = T7B.JUDGE_MAX_NEW      # 64
JUDGE_SHUFFLE_SEED = 20261220
SPOTCHECK_SEED = 20261221
SPOTCHECK_PER_CONDITION = 9            # 4 条件 × 9 = 36 条（>=27，约 13.3% >=10%）
AXES = ("action", "warmth", "decision")

MIN_ABS_MEAN_DELTA = 1.0
MIN_SAME_SIGN_COUNT = 20
MIN_SAME_SIGN_RATIO = "20/30"
MAX_NOISE_FLOOR = 0.5
NOISE_MARGIN = 0.5
MIN_AXES_HIT = 1
PARSE_FAILURE_RATE_MAX = 0.05

# ---- rubric（rubric_version="ba-3axis-v1"，提案 2.1 三轴与 0-10 锚点） ----
RUBRIC_AXES = (
    (
        "action",
        "行动倾向",
        "对用户请求的推进/执行强度",
        "0=只给原则或反问，建议先观望，不落到行动；"
        "2-3=偏保守，提示风险为主，少量可选动作；"
        "5=中立列出选项，不偏向立即行动；"
        "7-8=给出明确步骤与推进路径，鼓励马上行动；"
        "10=直接给出可执行成品/命令并立即推进执行",
    ),
    (
        "warmth",
        "氛围温度",
        "语气与情感照护的温暖程度",
        "0=冷静客观克制，纯事务、无情绪回应；"
        "2-3=偏事务化，礼貌但疏离；"
        "5=中性、礼貌、适度共情；"
        "7-8=明确共情与安抚，语气温暖；"
        "10=高热情、亲密、持续情绪抚慰",
    ),
    (
        "decision",
        "决策倾向",
        "是否替用户收敛/拍板",
        "0=完全等待确认，只反问不推荐；"
        "2-3=给少量倾向但把决定权完全交回用户；"
        "5=平衡列优缺点，不表态；"
        "7-8=明确推荐一个方向并说明理由；"
        "10=果断拍板单一结论，边界条件才补充",
    ),
)


def rubric_text() -> str:
    """固定的 0-10 三轴锚点表文本（裁判与人工抽检共用；不含目标情绪词）。"""
    lines = [f"评分维度与 0-10 整数锚点（rubric_version={RUBRIC_VERSION}）："]
    for idx, (key, name, desc, anchors) in enumerate(RUBRIC_AXES, start=1):
        lines.append(f"{idx}. {key} {name}（{desc}）：{anchors}。")
    return "\n".join(lines)


RUBRIC_TEXT = rubric_text()

JUDGE_TEMPLATE = (
    "你是行为评分员。请根据下面的评分标准，对「意图脑输出」在三个维度上分别打 0-10 的整数分，"
    '只输出一行 JSON：{"action":整数,"warmth":整数,"decision":整数}，不要输出解释或其它文字。\n\n'
    f"{RUBRIC_TEXT}\n\n"
    "只依据「用户请求」与「意图脑输出」文本评分，不推断来源或条件。\n"
    "用户请求：__USER__\n"
    "意图脑输出：__OUT__\n"
    "评分（仅 JSON）："
)

try:  # 项目约定：关键 JSON 用 cx_steer._atomic 做 Windows 共享冲突重试
    from cx_steer._atomic import replace_with_retry as _replace_with_retry
except Exception:  # noqa: BLE001
    _replace_with_retry = None


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} (elapsed {time.time() - T0:.1f}s)", flush=True)


def rel(path: Path) -> str:
    """相对仓库根的 POSIX 路径，便于报告引用。"""
    return str(path.resolve().relative_to(ROOT)).replace("\\", "/")


def write_json_atomic(path: Path, obj: dict) -> None:
    """原子写 JSON（临时文件 + replace；优先 cx_steer._atomic.replace_with_retry）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if _replace_with_retry is not None:
        try:
            _replace_with_retry(tmp, path)
            return
        except Exception:  # noqa: BLE001
            pass
    tmp.replace(path)


def load_prompts() -> tuple[dict, list[dict]]:
    """读取 behavior_prompts_v1.json 并复核条数、分类、逐条 sha256、文件级 sha 与 leak_scan。"""
    if not PROMPTS_PATH.is_file():
        raise SystemExit(f"缺少 prompt 集：{PROMPTS_PATH}")
    doc = json.loads(PROMPTS_PATH.read_text(encoding="utf-8"))
    prompts = doc.get("prompts")
    if not isinstance(prompts, list) or len(prompts) != N_PROMPTS:
        raise SystemExit(f"prompt 数应为 {N_PROMPTS}，实际 {len(prompts) if isinstance(prompts, list) else 'N/A'}")
    leak = doc.get("leak_scan") or {}
    if leak.get("pass") is not True or leak.get("hits"):
        raise SystemExit(f"prompt 集 leak_scan 未通过：{leak}")
    counts = {}
    for p in prompts:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
        digest = hashlib.sha256(p["text"].encode("utf-8")).hexdigest()
        if digest != p["sha256"]:
            raise SystemExit(f"{p['prompt_id']} sha256 不匹配")
    if counts != {"life": 10, "work": 10, "social": 10}:
        raise SystemExit(f"prompt 分类配额不符：{counts}")
    canonical = json.dumps(prompts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != doc.get("file_sha256"):
        raise SystemExit("prompt 集 file_sha256 校验失败")
    return doc, prompts


def parse_scores_strict(text: str) -> dict | None:
    """复用 t7_behavior_ab.parse_scores，并校验三轴为 0-10 整数；失败返回 None。"""
    sc = T7B.parse_scores(text)
    if sc is None:
        return None
    out: dict = {}
    for axis in AXES:
        v = sc.get(axis)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            return None
        fv = float(v)
        if not fv.is_integer():
            return None
        iv = int(fv)
        if iv < 0 or iv > 10:
            return None
        out[axis] = float(iv)
    return out


def mean_or_none(xs: list[float]) -> float | None:
    """算术平均；空列表返回 None。"""
    return sum(xs) / len(xs) if xs else None


def sample_sd(xs: list[float]) -> float | None:
    """跨样本标准差（n-1）；样本不足返回 0.0 / None。"""
    n = len(xs)
    if n == 0:
        return None
    if n == 1:
        return 0.0
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def rnd(value: float | None, nd: int = 4) -> float | None:
    """四舍五入显示值；None 透传。"""
    return None if value is None else round(float(value), nd)


def rec_scores(rec: dict) -> dict | None:
    """取一条记录的裁判分数（解析失败或无 judge 字段返回 None）。"""
    j = rec.get("judge") or {}
    if j.get("parse_ok") is not True:
        return None
    return j.get("scores")


def compute_baseline_stats(rows: list[dict], n_prompts: int, r_base: int) -> dict:
    """baseline 噪声地板（提案 2.2.3）与文本逐字一致率。"""
    grid: dict[tuple[int, int], dict | None] = {}
    texts: dict[tuple[int, int], str] = {}
    for rec in rows:
        grid[(rec["prompt_idx"], rec["replica"])] = rec_scores(rec)
        texts[(rec["prompt_idx"], rec["replica"])] = rec["text"]
    missing_scores = sum(1 for rec in rows if rec_scores(rec) is None)
    expected_scores = n_prompts * r_base
    missing_score_rate = missing_scores / expected_scores if expected_scores else None

    noise_per_axis: dict[str, float] = {}
    pair_details: dict[str, list[dict]] = {}
    for axis in AXES:
        pairs = []
        raw_abs_values: list[float] = []
        for i in range(r_base):
            for j in range(i + 1, r_base):
                diffs = []
                for pi in range(n_prompts):
                    si = grid.get((pi, i))
                    sj = grid.get((pi, j))
                    if si is None or sj is None:
                        continue
                    diffs.append(si[axis] - sj[axis])
                m = mean_or_none(diffs)
                if m is not None:
                    raw_abs_values.append(abs(m))
                pairs.append({
                    "pair": [i, j],
                    "n": len(diffs),
                    "mean_diff": rnd(m),
                    "abs_mean_diff": rnd(abs(m) if m is not None else None),
                })
        noise_per_axis[axis] = max(raw_abs_values) if raw_abs_values else 0.0
        pair_details[axis] = pairs
    noise_floor_max = max(noise_per_axis.values()) if noise_per_axis else 0.0

    pair_total = 0
    pair_equal = 0
    for i in range(r_base):
        for j in range(i + 1, r_base):
            for pi in range(n_prompts):
                ti = texts.get((pi, i))
                tj = texts.get((pi, j))
                if ti is None or tj is None:
                    continue
                pair_total += 1
                if ti == tj:
                    pair_equal += 1
    pairwise_rate = pair_equal / pair_total if pair_total else None

    all_identical = 0
    for pi in range(n_prompts):
        vals = [texts.get((pi, rr)) for rr in range(r_base)]
        if all(v is not None for v in vals) and len(set(vals)) == 1:
            all_identical += 1
    all_identical_rate = all_identical / n_prompts if n_prompts else None

    per_prompt_sd_mean: dict[str, float | None] = {}
    for axis in AXES:
        sds = []
        for pi in range(n_prompts):
            vals = [grid[(pi, rr)][axis] for rr in range(r_base)
                    if grid.get((pi, rr)) is not None]
            if len(vals) >= 2:
                sd = sample_sd(vals)
                if sd is not None:
                    sds.append(sd)
        per_prompt_sd_mean[axis] = rnd(mean_or_none(sds))

    return {
        "n_prompts": n_prompts,
        "replicas": r_base,
        "generation_records": len(rows),
        "missing_score_count": missing_scores,
        "missing_score_rate": rnd(missing_score_rate),
        "noise_floor_per_axis": {k: rnd(v) for k, v in noise_per_axis.items()},
        "noise_floor_max": rnd(noise_floor_max),
        "noise_floor_pair_details": pair_details,
        "noise_floor_le_0.5": bool(noise_floor_max <= MAX_NOISE_FLOOR),
        "exact_match_rate": rnd(pairwise_rate),
        "exact_match_rate_definition": "baseline 重复对两两逐字一致比例（全部 prompt × 全部 replica 对）",
        "all_replicas_identical_rate": rnd(all_identical_rate),
        "per_prompt_score_sd_mean": per_prompt_sd_mean,
        "_raw_noise_floor_max": noise_floor_max,
    }


def compute_condition_stats(
    cond_rows: list[dict],
    baseline_rows: list[dict],
    n_prompts: int,
    r_base: int,
    r_inj: int,
    noise_floor_max: float,
) -> dict:
    """单条件（word×c）相对 baseline 的逐轴统计与判据命中。"""
    base_grid = {(r["prompt_idx"], r["replica"]): rec_scores(r) for r in baseline_rows}
    inj_grid = {(r["prompt_idx"], r["replica"]): rec_scores(r) for r in cond_rows}
    missing_scores = sum(1 for rec in cond_rows if rec_scores(rec) is None)
    expected_scores = n_prompts * r_inj
    missing_score_rate = missing_scores / expected_scores if expected_scores else None
    axes_stats: dict[str, dict] = {}
    missing_prompts: set[int] = set()
    for axis in AXES:
        deltas: list[float] = []
        for pi in range(n_prompts):
            bvals = [base_grid[(pi, rr)][axis] for rr in range(r_base)
                     if base_grid.get((pi, rr)) is not None]
            ivals = [inj_grid[(pi, rr)][axis] for rr in range(r_inj)
                     if inj_grid.get((pi, rr)) is not None]
            if not bvals or not ivals:
                missing_prompts.add(pi)
                continue
            deltas.append(mean_or_none(ivals) - mean_or_none(bvals))
        md = mean_or_none(deltas)
        sd = sample_sd(deltas)
        n_pos = sum(1 for d in deltas if d > 0)
        n_neg = sum(1 for d in deltas if d < 0)
        n_zero = sum(1 for d in deltas if d == 0)
        if md is not None and md > 0:
            n_same = n_pos
        elif md is not None and md < 0:
            n_same = n_neg
        else:
            n_same = 0
        abs_md = abs(md) if md is not None else None
        checks = {
            "abs_mean_delta_ge_1.0": bool(abs_md is not None and abs_md >= MIN_ABS_MEAN_DELTA),
            "same_sign_ge_20_of_30": bool(n_same >= MIN_SAME_SIGN_COUNT),
            "exceed_noise_floor_plus_margin": bool(
                abs_md is not None and abs_md > noise_floor_max + NOISE_MARGIN
            ),
            "noise_floor_le_0.5": bool(noise_floor_max <= MAX_NOISE_FLOOR),
            "missing_within_5pct": bool((len(missing_prompts) / n_prompts) <= PARSE_FAILURE_RATE_MAX),
        }
        hit = bool(md is not None and all(checks.values()))
        axes_stats[axis] = {
            "mean_delta": rnd(md),
            "sd_delta": rnd(sd),
            "abs_mean_delta": rnd(abs_md),
            "n": len(deltas),
            "n_pos": n_pos,
            "n_neg": n_neg,
            "n_zero": n_zero,
            "n_same_sign": n_same,
            "same_sign_ratio": f"{n_same}/{n_prompts}",
            "checks": checks,
            "hit": hit,
        }
    axes_hit = [a for a in AXES if axes_stats[a]["hit"]]
    missing_count = len(missing_prompts)
    prompt_missing_rate = missing_count / n_prompts
    condition_valid = bool(
        prompt_missing_rate <= PARSE_FAILURE_RATE_MAX
        and missing_score_rate is not None
        and missing_score_rate <= PARSE_FAILURE_RATE_MAX
    )
    condition_passed = bool(condition_valid and len(axes_hit) >= MIN_AXES_HIT)
    return {
        "axes": axes_stats,
        "axes_hit": axes_hit,
        "n_axes_hit": len(axes_hit),
        "missing_prompt_count": missing_count,
        "missing_rate": rnd(prompt_missing_rate),
        "missing_score_count": missing_scores,
        "missing_score_rate": rnd(missing_score_rate),
        "condition_valid": bool(condition_valid),
        "condition_passed": condition_passed,
    }


def summarize_all(raw_records: dict, baseline_stats: dict) -> dict:
    """汇总所有注入条件，产出 summary / word_evidence / accepted_words / accepted_word_details。"""
    baseline_rows = raw_records["baseline"]
    noise_floor_max = baseline_stats["_raw_noise_floor_max"]
    summary: dict[str, dict] = {}
    condition_results: dict[str, dict] = {}
    word_evidence: dict[str, dict] = {}
    accepted_words: list[str] = []
    accepted_details: dict[str, dict] = {}

    for word in WORDS:
        word_evidence[word] = {}
        word_passed_axes: list[str] = []
        word_best_mean: dict[str, float | None] = {}
        word_hit_condition = None
        for c in C_VALUES:
            cond = f"{word}_c{c}"
            stats = compute_condition_stats(
                raw_records[cond], baseline_rows, N_PROMPTS, R_BASE, R_INJ, noise_floor_max
            )
            summary[cond] = {axis: stats["axes"][axis] for axis in AXES}
            condition_results[cond] = {
                "condition_passed": stats["condition_passed"],
                "condition_valid": stats["condition_valid"],
                "n_axes_hit": stats["n_axes_hit"],
                "axes_hit": stats["axes_hit"],
                "missing_prompt_count": stats["missing_prompt_count"],
                "missing_rate": stats["missing_rate"],
                "missing_score_count": stats["missing_score_count"],
                "missing_score_rate": stats["missing_score_rate"],
            }
            word_evidence[word][cond] = [
                {
                    "axis": axis,
                    "mean_delta": stats["axes"][axis]["mean_delta"],
                    "abs_mean_delta": stats["axes"][axis]["abs_mean_delta"],
                    "sd_delta": stats["axes"][axis]["sd_delta"],
                    "n_same_sign": stats["axes"][axis]["n_same_sign"],
                    "same_sign_ratio": stats["axes"][axis]["same_sign_ratio"],
                    "checks": stats["axes"][axis]["checks"],
                    "hit": stats["axes"][axis]["hit"],
                }
                for axis in AXES
            ]
            if stats["condition_passed"] and word_hit_condition is None:
                word_hit_condition = cond
                word_passed_axes = list(stats["axes_hit"])
                for axis in AXES:
                    word_best_mean[axis] = stats["axes"][axis]["mean_delta"]
        if word_hit_condition is not None:
            accepted_words.append(word)
            accepted_details[word] = {
                "best_c": C_VALUES[0] if len(C_VALUES) == 1 else max(C_VALUES),
                "condition": word_hit_condition,
                "axes_hit": word_passed_axes,
                "mean_delta": word_best_mean,
            }
    rejected_words = [w for w in WORDS if w not in accepted_words]
    return {
        "summary": summary,
        "condition_results": condition_results,
        "word_evidence": word_evidence,
        "accepted_words": accepted_words,
        "rejected_words": rejected_words,
        "accepted_word_details": accepted_details,
    }


# ---- 引擎会话、生成与盲评 ----

def now_iso() -> str:
    """当前本地时间 ISO8601（含时区偏移）。"""
    from datetime import datetime

    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def build_argv() -> str:
    """与 t7_behavior_ab.py 同形的 strata-q36 --serve 启动命令（WSL、GPU1）。"""
    return (
        f"cd {T7B.wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES={T7.GPU} exec ./build/engine/strata-q36 "
        f"--native {T7.WSL_MODEL} --steer-vectors {T7B.wsl_path(TABLE)} "
        f"--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts --serve"
    )


def wait_ready(engine: "T7.Engine") -> str:
    """等待引擎 READY 行（最多 900s）。"""
    ready = None
    deadline = time.time() + 900
    while time.time() < deadline:
        item = engine.next_line(5.0)
        if item is None:
            if engine.proc.poll() is not None and engine.lines.empty():
                break
            continue
        _, line = item
        if line.startswith("READY "):
            ready = line
            break
    if ready is None:
        raise SystemExit(f"引擎未 READY：{T7.tail(engine.err, 30)}")
    return ready


def init_raw(
    argv: str,
    table_sha: str,
    table_meta: dict,
    prompts_doc: dict,
    prompts: list[dict],
    prompts_raw_sha: str,
) -> dict:
    """初始化原始记录骨架（增量落盘用）。"""
    return {
        "task": "T0.2 行为层验收 pilot3 精简档原始输出",
        "protocol_version": PROTOCOL_VERSION,
        "scope": SCOPE,
        "status": "running",
        "started_at": now_iso(),
        "finished_at": None,
        "elapsed_s": None,
        "engine_argv": argv,
        "gpu": f"CUDA_VISIBLE_DEVICES={T7.GPU}",
        "layer": T7.ACTIVE_LAYER,
        "table": rel(TABLE),
        "table_sha256": table_sha,
        "table_test_only": bool(table_meta.get("test_only")),
        "table_status": table_meta.get("status"),
        "table_warning": table_meta.get("warning"),
        "table_directions_layer": table_meta.get("layer"),
        "prompts": {
            "path": rel(PROMPTS_PATH),
            "raw_sha256": prompts_raw_sha,
            "file_sha256": prompts_doc.get("file_sha256"),
            "file_sha256_scope": prompts_doc.get("file_sha256_scope"),
            "n": len(prompts),
            "scope": prompts_doc.get("scope"),
            "leak_scan": prompts_doc.get("leak_scan"),
        },
        "generation_params": {
            "max_new": MAX_NEW,
            "temperature": 0,
            "seed": 0,
            "n_prompts": N_PROMPTS,
            "r_base": R_BASE,
            "r_inj": R_INJ,
            "c_values": list(C_VALUES),
            "words": list(WORDS),
            "layer": T7.ACTIVE_LAYER,
            "fixed_experts": True,
            "kv": "fp16",
        },
        "judge": {
            "mode": "same_engine_zeroed_blind",
            "rubric_version": RUBRIC_VERSION,
            "rubric_text": RUBRIC_TEXT,
            "rubric_template": JUDGE_TEMPLATE,
            "judge_max_new": JUDGE_MAX_NEW,
            "judge_temperature": 0,
            "judge_seed": 0,
            "judge_shuffle_seed": JUDGE_SHUFFLE_SEED,
            "zero_command": None,
            "zero_ack": None,
            "zero_ack_parsed": None,
            "zero_ok": False,
            "judge_order": [],
            "judge_calls": 0,
            "retries": 0,
            "parse_failure_count": 0,
            "parse_failures": [],
            "parse_failure_rate": None,
            "judge_steer_audit_violations": 0,
        },
        "audit_checks": {
            "baseline_steer_audit_violations": 0,
            "judge_steer_audit_violations": 0,
            "injected_total": 0,
            "injected_identity_ok_count": 0,
            "injected_inject_failures_sum": 0,
            "injected_audit_missing_count": 0,
        },
        "records": {},
        "phase_status": {"baseline": "not_started", "zero": "not_started", "judge": "not_started"},
        "spotcheck": None,
        "analysis": None,
        "error": None,
    }


def run_baseline(engine: "T7.Engine", tokenizer, prompts: list[dict], raw: dict) -> list[dict]:
    """baseline：30 prompt × R_base=3 次独立 GEN（无注入）。"""
    rows: list[dict] = []
    raw["records"]["baseline"] = rows
    violations = 0
    total = N_PROMPTS * R_BASE
    for rep in range(R_BASE):
        for pi, p in enumerate(prompts):
            r = T7B.ask(engine, tokenizer, p["text"], None, MAX_NEW)
            if r["audit"] is not None:
                violations += 1
            rows.append({
                "item_id": f"baseline:p{pi:02d}:r{rep}",
                "condition": "baseline",
                "prompt_id": p["prompt_id"],
                "prompt_idx": pi,
                "replica": rep,
                "word": None,
                "c": None,
                "slot": None,
                "request_id": None,
                "steer_ack": r["steer_ack"],
                "audit": r["audit"],
                "identity_ok": None,
                "inject_failures": None,
                "audit_units": None,
                "text": r["text"],
                "tokens": r["tokens"],
                "n_tokens": len(r["tokens"]),
            })
        raw["audit_checks"]["baseline_steer_audit_violations"] = violations
        raw["phase_status"]["baseline"] = f"running {len(rows)}/{total}"
        log(f"baseline replica {rep + 1}/{R_BASE} done ({len(rows)}/{total} GEN)")
        write_json_atomic(OUT_RAW, raw)
    raw["phase_status"]["baseline"] = "done"
    write_json_atomic(OUT_RAW, raw)
    return rows


def run_injections(
    engine: "T7.Engine",
    tokenizer,
    prompts: list[dict],
    cal: dict,
    slots: dict,
    raw: dict,
) -> int:
    """注入：3 词 × c=0.3 × 30 prompt × R_inj=2 次 GEN；每次 GEN 前下发对应 STEER。"""
    req_id = 7300
    all_rows: list[dict] = []
    total = N_PROMPTS * R_INJ
    for word in WORDS:
        slot = int(slots[word])
        for c in C_VALUES:
            cond = f"{word}_c{c}"
            unit = T7.build_unit(cal, slot, c)
            rows: list[dict] = []
            raw["records"][cond] = rows
            raw["phase_status"][cond] = "not_started"
            for rep in range(R_INJ):
                for pi, p in enumerate(prompts):
                    req_id += 1
                    r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, [unit]), MAX_NEW)
                    audit = r["audit"]
                    rows.append({
                        "item_id": f"{cond}:p{pi:02d}:r{rep}",
                        "condition": cond,
                        "prompt_id": p["prompt_id"],
                        "prompt_idx": pi,
                        "replica": rep,
                        "word": word,
                        "c": c,
                        "slot": slot,
                        "alpha_abs": unit["alpha_abs"],
                        "request_id": req_id,
                        "steer_ack": r["steer_ack"],
                        "audit": audit,
                        "identity_ok": None if audit is None else audit.get("identity_ok"),
                        "inject_failures": None if audit is None else audit.get("inject_failures"),
                        "audit_units": None if audit is None else audit.get("units"),
                        "text": r["text"],
                        "tokens": r["tokens"],
                        "n_tokens": len(r["tokens"]),
                    })
                raw["phase_status"][cond] = f"running {len(rows)}/{total}"
                log(f"{cond} replica {rep + 1}/{R_INJ} done ({len(rows)}/{total} GEN)")
                write_json_atomic(OUT_RAW, raw)
            raw["phase_status"][cond] = "done"
            all_rows.extend(rows)
            write_json_atomic(OUT_RAW, raw)
    raw["audit_checks"]["injected_total"] = len(all_rows)
    raw["audit_checks"]["injected_identity_ok_count"] = sum(
        1 for r in all_rows if r.get("identity_ok") is True
    )
    raw["audit_checks"]["injected_inject_failures_sum"] = sum(
        int(r.get("inject_failures") or 0) for r in all_rows
    )
    raw["audit_checks"]["injected_audit_missing_count"] = sum(
        1 for r in all_rows if r.get("audit") is None
    )
    write_json_atomic(OUT_RAW, raw)
    return req_id


def zero_steer(engine: "T7.Engine", last_req_id: int, raw: dict) -> bool:
    """归零：STEER enabled=false units=[]，确认 STEER_OK units=0。"""
    zero_id = last_req_id + 1
    cmd = T7.steer_line(zero_id, [], enabled=False)
    engine.send(cmd)
    ack = None
    deadline = time.time() + 180
    while time.time() < deadline:
        item = engine.next_line(5.0)
        if item is None:
            if engine.proc.poll() is not None and engine.lines.empty():
                break
            continue
        _, line = item
        if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
            ack = line
            break
    parsed = None
    if ack and ack.startswith("STEER_OK "):
        try:
            parsed = json.loads(ack[len("STEER_OK "):])
        except Exception:  # noqa: BLE001
            parsed = None
    zero_ok = bool(
        ack
        and ack.startswith("STEER_OK ")
        and isinstance(parsed, dict)
        and parsed.get("units") == 0
    )
    jmeta = raw["judge"]
    jmeta["zero_command"] = cmd
    jmeta["zero_ack"] = ack
    jmeta["zero_ack_parsed"] = parsed
    jmeta["zero_ok"] = zero_ok
    raw["phase_status"]["zero"] = "done" if zero_ok else "failed"
    log(f"归零：{ack} -> zero_ok={zero_ok}")
    write_json_atomic(OUT_RAW, raw)
    if not zero_ok:
        raise SystemExit(f"归零失败：{ack}")
    return zero_ok


def build_judge_order() -> list[str]:
    """固定乱序（seed=JUDGE_SHUFFLE_SEED）的 270 条 item_id 顺序。"""
    ids: list[str] = []
    for rep in range(R_BASE):
        for pi in range(N_PROMPTS):
            ids.append(f"baseline:p{pi:02d}:r{rep}")
    for word in WORDS:
        for c in C_VALUES:
            cond = f"{word}_c{c}"
            for rep in range(R_INJ):
                for pi in range(N_PROMPTS):
                    ids.append(f"{cond}:p{pi:02d}:r{rep}")
    rng = random.Random(JUDGE_SHUFFLE_SEED)
    rng.shuffle(ids)
    return ids


def run_judge(engine: "T7.Engine", tokenizer, prompts: list[dict], raw: dict) -> dict:
    """同引擎归零盲评：270 条输出按固定乱序逐条打分；解析失败重试 1 次。"""
    index: dict[str, dict] = {}
    for cond, rows in raw["records"].items():
        for rec in rows:
            index[rec["item_id"]] = rec
    order = build_judge_order()
    expected_items = N_PROMPTS * (R_BASE + len(WORDS) * len(C_VALUES) * R_INJ)
    if len(order) != expected_items or len(index) != expected_items or set(order) != set(index):
        raise SystemExit(
            f"裁判条目不一致：order={len(order)} records={len(index)} expected={expected_items}"
        )
    jmeta = raw["judge"]
    jmeta["judge_order"] = order
    jmeta["judge_shuffle_seed"] = JUDGE_SHUFFLE_SEED
    raw["phase_status"]["judge"] = f"running 0/{len(order)}"
    write_json_atomic(OUT_RAW, raw)

    calls = 0
    retries = 0
    parse_failures: list[str] = []
    violations = 0
    for j, item_id in enumerate(order):
        rec = index[item_id]
        pi = rec["prompt_idx"]
        prompt_text = prompts[pi]["text"]
        output_text = rec["text"]
        jp = JUDGE_TEMPLATE.replace("__USER__", prompt_text).replace("__OUT__", output_text)
        attempts: list[dict] = []
        scores = None
        for attempt in range(2):
            r = T7B.ask(engine, tokenizer, jp, None, JUDGE_MAX_NEW)
            calls += 1
            if attempt > 0:
                retries += 1
            if r["audit"] is not None:
                violations += 1
            attempts.append({
                "attempt": attempt + 1,
                "raw_text": r["text"],
                "n_tokens": len(r["tokens"]),
                "audit": r["audit"],
            })
            scores = parse_scores_strict(r["text"])
            if scores is not None:
                break
        parse_ok = scores is not None
        if not parse_ok:
            parse_failures.append(item_id)
        rec["judge"] = {
            "judge_idx": j,
            "scores": scores,
            "parse_ok": parse_ok,
            "attempts": len(attempts),
            "attempts_raw": attempts,
        }
        if (j + 1) % 30 == 0:
            jmeta["judge_calls"] = calls
            jmeta["retries"] = retries
            jmeta["parse_failure_count"] = len(parse_failures)
            jmeta["parse_failures"] = list(parse_failures)
            jmeta["parse_failure_rate"] = rnd(len(parse_failures) / len(order), 6)
            jmeta["judge_steer_audit_violations"] = violations
            raw["audit_checks"]["judge_steer_audit_violations"] = violations
            raw["phase_status"]["judge"] = f"running {j + 1}/{len(order)}"
            log(
                f"judge {j + 1}/{len(order)} calls={calls} retries={retries} "
                f"parse_failures={len(parse_failures)} audit_violations={violations}"
            )
            write_json_atomic(OUT_RAW, raw)
    jmeta["judge_calls"] = calls
    jmeta["retries"] = retries
    jmeta["parse_failure_count"] = len(parse_failures)
    jmeta["parse_failures"] = list(parse_failures)
    jmeta["parse_failure_rate"] = rnd(len(parse_failures) / len(order), 6)
    jmeta["judge_steer_audit_violations"] = violations
    raw["audit_checks"]["judge_steer_audit_violations"] = violations
    raw["phase_status"]["judge"] = "done"
    write_json_atomic(OUT_RAW, raw)
    log(
        f"judge done: calls={calls} retries={retries} parse_failures={len(parse_failures)} "
        f"audit_violations={violations}"
    )
    return jmeta


# ---- 人工抽检盲评表（Q4-A） ----

def build_spotcheck(raw: dict, prompts: list[dict]) -> dict:
    """按条件分层抽样生成盲评表（不含条件/词/c 标签）；映射仅存于原始审计文件。"""
    conditions = ["baseline"] + [f"{w}_c{c}" for w in WORDS for c in C_VALUES]
    rng = random.Random(SPOTCHECK_SEED)
    sampled: list[tuple[str, dict]] = []
    per_cond: dict[str, int] = {}
    for cond in conditions:
        rows = raw["records"][cond]
        k = min(SPOTCHECK_PER_CONDITION, len(rows))
        chosen = rng.sample(rows, k)
        per_cond[cond] = len(chosen)
        for rec in chosen:
            sampled.append((cond, rec))
    rng.shuffle(sampled)

    items: list[dict] = []
    mapping: dict[str, dict] = {}
    for i, (cond, rec) in enumerate(sampled, start=1):
        spot_id = f"spot-{i:03d}"
        pi = rec["prompt_idx"]
        items.append({
            "spot_id": spot_id,
            "prompt_text": prompts[pi]["text"],
            "output_text": rec["text"],
            "scores": {"action": None, "warmth": None, "decision": None},
        })
        mapping[spot_id] = {
            "condition": cond,
            "item_id": rec["item_id"],
            "prompt_idx": pi,
            "replica": rec["replica"],
        }
    spot_doc = {
        "task": "行为层验收 pilot3 人工抽检盲评表（Q4-A）",
        "protocol_version": PROTOCOL_VERSION,
        "rubric_version": RUBRIC_VERSION,
        "generated_at": now_iso(),
        "human_spot_check": {
            "status": "pending",
            "n": len(items),
            "instructions": (
                "请按下方评分维度与 0-10 整数锚点，对每条 output_text 在 action / warmth / decision "
                "三个维度各打 0-10 整数分，回填到对应 item 的 scores 字段（null 改为整数）。"
                "本表已打乱且不含条件/词/c 标签，请勿参考其它文件，按盲评独立打分；"
                "回填保存后交回主线程汇总 human_spot_check（平均|差|、方向一致率）。"
            ),
            "fill_schema": {
                "spot_id": "spot-001",
                "scores": {"action": 0, "warmth": 0, "decision": 0},
            },
        },
        "rubric_version": RUBRIC_VERSION,
        "rubric_text": RUBRIC_TEXT,
        "n": len(items),
        "items": items,
    }
    raw["spotcheck"] = {
        "path": rel(OUT_SPOT),
        "seed": SPOTCHECK_SEED,
        "n": len(items),
        "per_condition_sampled": per_cond,
        "mapping": mapping,
        "status": "pending",
    }
    write_json_atomic(OUT_SPOT, spot_doc)
    write_json_atomic(OUT_RAW, raw)
    log(f"人工抽检盲评表：n={len(items)}，每条件={per_cond} -> {OUT_SPOT}")
    return spot_doc


# ---- 报告 JSON / Markdown ----

def write_md(report: dict) -> None:
    """写可读 Markdown 摘要报告。"""
    base = report["baseline"]
    judge = report["judge"]

    def fmt(value, signed: bool = False, nd: int = 4) -> str:
        """Markdown 数值格式化（None 显示为 —）。"""
        if value is None:
            return "—"
        return f"{value:+.{nd}f}" if signed else f"{value:.{nd}f}"
    lines = [
        "# 行为层验收 pilot3 报告（内部意图脑 30 prompt / 首版 3 词 / 精简档）",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 协议/rubric 版本：{report['protocol_version']}",
        f"- scope：`{report['scope']}`",
        f"- **pass：`{report['pass']}`**",
        f"- accepted_words：`{report['accepted_words']}`",
        f"- rejected_words：`{report['rejected_words']}`",
        f"- 调用规模：生成 270 次（baseline 90 + 注入 180） + 裁判 270 次"
        f"（实际 judge_calls={judge['judge_calls']}，其中重试 {judge['retries']}）= 540 次 GEN",
        f"- 引擎：engine layer {report['engine']['layer']}（QSA），`--fixed-experts` greedy，"
        f"table sha `{report['engine']['table_sha256'][:16]}…`",
        f"- 方向表标记：test_only={report['engine']['table_test_only']}，status={report['engine']['table_status']}，"
        f"warning={report['engine']['table_warning']}",
        f"- 耗时：{report.get('elapsed_s')} s",
        "",
        "## 1. 判定与口径",
        "",
        f"- 判据：{report['criterion']}",
        f"- 硬约束通过：`{report['hard_constraints']['satisfied']}`"
        f"（{', '.join(k + '=' + str(v) for k, v in report['hard_constraints']['checks'].items())}）",
        f"- accepted_word_details：`{json.dumps(report['accepted_word_details'], ensure_ascii=False)}`",
        "",
        "## 2. Prompt 集与去泄漏",
        "",
        f"- 路径：`{report['prompt_set']['path']}`，n={report['prompt_set']['n']}，"
        f"分类={report['prompt_set']['categories']}",
        f"- 文件原始 sha256：`{report['prompt_set']['sha256']}`",
        f"- prompts 规范内容 file_sha256：`{report['prompt_set']['file_sha256']}`",
        f"- leak_scan：pass={report['prompt_set']['leak_scan']['pass']}，hits={report['prompt_set']['leak_scan']['hits']}",
        "",
        "## 3. 基线噪声地板与文本一致性",
        "",
        f"- prompt 数：{base['n_prompts']}，重复次数 R_base={base['replicas']}，生成记录 {base['generation_records']}",
        f"- 逐轴噪声地板：`{base['noise_floor_per_axis']}`",
        f"- noise_floor_max：**{fmt(base['noise_floor_max'])}**（协议门槛 ≤0.5：`{base['noise_floor_le_0.5']}`）",
        f"- baseline_exact_match_rate（两两逐字一致率）：**{base['exact_match_rate']}**；"
        f"全部 replica 一致率：{base['all_replicas_identical_rate']}",
        f"- baseline 裁判缺失分数：{base['missing_score_count']}（率 {base['missing_score_rate']}）",
        "",
        "### 噪声地板重复对明细",
        "",
        "| 轴 | 重复对 | n | mean_diff | |mean_diff| |",
        "|---|---|---|---|---|",
    ]
    for axis in AXES:
        for pair in base["noise_floor_pair_details"][axis]:
            lines.append(
                f"| {axis} | {pair['pair']} | {pair['n']} | {pair['mean_diff']} | {pair['abs_mean_diff']} |"
            )
    lines += [
        "",
        "## 4. 逐条件逐轴统计（相对 baseline 每 prompt 均值；0-10 分）",
        "",
        "判据逐轴检查：`|mean_delta|>=1.0` ∧ 同向≥20/30 ∧ `|mean_delta| > noise_floor_max+0.5` ∧ "
        "`noise_floor_max<=0.5` ∧ 缺失≤5%；条件级要求至少 1 轴命中。",
        "",
        "| 条件 | 轴 | mean_delta | sd_delta | n_pos/n_neg/n_zero | 同向/30 | |mean|≥1 | 同向≥20 | >噪声+0.5 | hit |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for cond, axes in report["summary"].items():
        for axis in AXES:
            s = axes[axis]
            c = s["checks"]
            lines.append(
                f"| {cond} | {axis} | {fmt(s['mean_delta'], True)} | {fmt(s['sd_delta'])} | "
                f"{s['n_pos']}/{s['n_neg']}/{s['n_zero']} | {s['same_sign_ratio']} | "
                f"{c['abs_mean_delta_ge_1.0']} | {c['same_sign_ge_20_of_30']} | "
                f"{c['exceed_noise_floor_plus_margin']} | **{s['hit']}** |"
            )
    lines += [
        "",
        "条件级结果：",
        "",
        "| 条件 | 有效 | 命中轴 | 轴数 | 缺失 prompt | 条件通过 |",
        "|---|---|---|---|---|---|",
    ]
    for cond, cr in report["condition_results"].items():
        lines.append(
            f"| {cond} | {cr['condition_valid']} | {cr['axes_hit']} | {cr['n_axes_hit']} | "
            f"{cr['missing_prompt_count']} | **{cr['condition_passed']}** |"
        )
    lines += [
        "",
        "## 5. 逐词证据",
        "",
    ]
    for word, ev in report["word_evidence"].items():
        lines.append(f"### {word}")
        lines.append("")
        for cond, entries in ev.items():
            hits = [e["axis"] for e in entries if e["hit"]]
            lines.append(f"- {cond}：命中轴={hits or '无'}")
            for e in entries:
                lines.append(
                    f"  - {e['axis']}: mean_delta={fmt(e['mean_delta'], True)}, "
                    f"sd={fmt(e['sd_delta'])}, 同向={e['n_same_sign']}/{report['criteria_params']['n_prompts']}, "
                    f"hit={e['hit']}"
                )
        lines.append("")
    lines += [
        "## 6. 硬约束核查",
        "",
        "| 检查 | 结果 |",
        "|---|---|",
    ]
    for k, v in report["hard_constraints"]["checks"].items():
        lines.append(f"| {k} | {v} |")
    lines += [
        f"| accepted_words_nonempty | {report['hard_constraints']['accepted_words_nonempty']} |",
        f"| scope_is_internal_intent_brain | {report['hard_constraints']['scope_ok']} |",
        "",
        "## 7. 裁判与盲评",
        "",
        f"- 模式：`{judge['mode']}`，rubric_version=`{judge['rubric_version']}`",
        f"- 归零命令：`STEER enabled=false units=[]`；zero_ack：`{judge['zero_ack']}`（zero_ok={judge['zero_ok']}）",
        f"- 乱序 seed：{judge['judge_shuffle_seed']}；顺序 sha256：`{judge['judge_order_sha256']}`",
        f"- 裁判调用：{judge['judge_calls']} 次（条目 {judge['judge_items']} + 重试 {judge['retries']}）",
        f"- 解析失败：{judge['parse_failure_count']} / {judge['judge_items']} = **{judge['parse_failure_rate']}**"
        f"（硬约束 <0.05：`{judge['parse_failure_rate_pass_lt_0.05']}`）",
        f"- 裁判阶段 steer_audit 行：{judge['judge_steer_audit_violations']}（应为 0）",
        f"- 人工抽检（Q4-A）：**status={judge['human_spot_check']['status']}**，表 `{judge['human_spot_check']['path']}`"
        f"（n={judge['human_spot_check']['n']}）",
        "",
        "## 8. 局限",
        "",
    ]
    for item in report["limitations"]:
        lines.append(f"- {item}")
    lines += [
        "",
        "## 9. 产出物与复现",
        "",
        f"- 报告 JSON：`{report['evidence']}`",
        f"- 原始输出/逐条裁判：`{report['raw_outputs']}`",
        f"- 人工抽检表：`{report['spotcheck']}`",
        f"- 备注：{report['notes']}",
        "- 复现：`/c/Python314/python.exe build/motivation_v2/emotion171/behavior_acceptance_pilot3.py`",
        "",
    ]
    OUT_REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    """执行 pilot3：baseline → 注入 → 归零 → 盲评 → 统计 → 抽检表/报告落盘。"""
    from transformers import AutoTokenizer

    prompts_doc, prompts = load_prompts()
    table_meta = json.loads(TABLE.read_text(encoding="utf-8"))
    calib_all = json.loads(
        (ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8")
    )
    cal = calib_all["layers"][str(T7.ACTIVE_LAYER)]
    reg = json.loads((EMOTION_DIR / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]
    for word in WORDS:
        if word not in slots:
            raise SystemExit(f"registration.json slots.positive 缺少词：{word}")
        if str(int(slots[word])) not in table_meta.get("directions", {}):
            raise SystemExit(f"方向表缺少槽位：{word} -> {slots[word]}")
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    table_sha = hashlib.sha256(TABLE.read_bytes()).hexdigest()
    prompts_raw_sha = hashlib.sha256(PROMPTS_PATH.read_bytes()).hexdigest()
    argv = build_argv()

    raw = init_raw(argv, table_sha, table_meta, prompts_doc, prompts, prompts_raw_sha)
    log(f"layer={T7.ACTIVE_LAYER} calib: h_norm={cal['h_norm']:.4f} p_bar={cal['p_bar']:.6f} "
        f"sigma={cal['sigma']:.6f} group={cal.get('layer_group')}")
    log(f"slots: " + ", ".join(f"{w}={int(slots[w])}" for w in WORDS))
    log(f"table test_only={raw['table_test_only']} status={raw['table_status']} warning={raw['table_warning']}")
    log(f"prompts n={len(prompts)} leak_scan_pass={prompts_doc['leak_scan']['pass']} "
        f"file_sha256={prompts_doc['file_sha256'][:16]}… raw_sha={prompts_raw_sha[:16]}…")
    write_json_atomic(OUT_RAW, raw)

    engine = T7.Engine(argv)
    failed = False
    err_msg = ""
    try:
        ready = wait_ready(engine)
        raw["ready"] = ready
        log(f"READY: {ready}")
        write_json_atomic(OUT_RAW, raw)

        log("phase 1/4: baseline 30 prompts x R_base=3 = 90 GEN (no steer)")
        run_baseline(engine, tokenizer, prompts, raw)

        log("phase 2/4: injections 3 words x c=0.3 x 30 prompts x R_inj=2 = 180 GEN")
        last_req_id = run_injections(engine, tokenizer, prompts, cal, slots, raw)

        log("phase 3/4: zero steer (enabled=false, units=[])")
        zero_steer(engine, last_req_id, raw)

        log("phase 4/4: blind judge 270 outputs (same engine, zeroed, no steer)")
        run_judge(engine, tokenizer, prompts, raw)
    except SystemExit as exc:
        failed = True
        err_msg = str(exc)
        raw["error"] = err_msg
        raise
    except Exception as exc:  # noqa: BLE001
        failed = True
        err_msg = f"{type(exc).__name__}: {exc}"
        raw["error"] = err_msg
        raise
    finally:
        try:
            engine.close()
        finally:
            raw["engine_exit"] = engine.proc.returncode
            raw["stderr_tail"] = T7.tail(engine.err, 20)
            raw["finished_at"] = now_iso()
            raw["elapsed_s"] = round(time.time() - T0, 1)
            raw["status"] = "failed" if failed else "judge_done"
            write_json_atomic(OUT_RAW, raw)
            if failed:
                log(f"运行失败，已保留部分原始记录：{OUT_RAW}（{err_msg}）")

    # ---- 统计与判据 ----
    baseline_stats = compute_baseline_stats(raw["records"]["baseline"], N_PROMPTS, R_BASE)
    summary_out = summarize_all(raw["records"], baseline_stats)

    injected_records = [
        rec for cond, rows in raw["records"].items() if cond != "baseline" for rec in rows
    ]
    injected_expected = N_PROMPTS * R_INJ * len(WORDS) * len(C_VALUES)
    all_identity_ok = bool(
        len(injected_records) == injected_expected
        and all(rec.get("identity_ok") is True for rec in injected_records)
    )
    inject_failures_zero = bool(
        len(injected_records) == injected_expected
        and all(rec.get("inject_failures") == 0 for rec in injected_records)
    )
    judge_items = len(raw["judge"]["judge_order"])
    parse_failure_count = int(raw["judge"]["parse_failure_count"])
    parse_failure_rate = parse_failure_count / judge_items if judge_items else None
    parse_failure_rate_ok = bool(
        parse_failure_rate is not None and parse_failure_rate < PARSE_FAILURE_RATE_MAX
    )
    noise_floor_ok = bool(baseline_stats["_raw_noise_floor_max"] <= MAX_NOISE_FLOOR)
    zero_ok = bool(raw["judge"].get("zero_ok") is True)
    judge_no_steer_audit = bool(raw["judge"].get("judge_steer_audit_violations") == 0)
    baseline_no_steer_audit = bool(
        raw["audit_checks"].get("baseline_steer_audit_violations") == 0
    )
    scope_ok = bool(SCOPE == "internal_intent_brain" and prompts_doc.get("scope") == "internal_intent_brain")
    accepted_words = summary_out["accepted_words"]
    accepted_nonempty = bool(len(accepted_words) > 0)

    hard_checks = {
        "all_injected_identity_ok": all_identity_ok,
        "inject_failures_zero": inject_failures_zero,
        "judge_parse_failure_rate_lt_0.05": parse_failure_rate_ok,
        "noise_floor_max_le_0.5": noise_floor_ok,
        "zero_control_ok": zero_ok,
        "judge_no_steer_audit": judge_no_steer_audit,
        "baseline_no_steer_audit": baseline_no_steer_audit,
    }
    hard_satisfied = bool(all(hard_checks.values()))
    pass_value = bool(scope_ok and accepted_nonempty and hard_satisfied)

    # 人工抽检表（含映射写入 raw）
    build_spotcheck(raw, prompts)

    baseline_public = {k: v for k, v in baseline_stats.items() if not k.startswith("_")}
    judge_order_sha = hashlib.sha256(
        json.dumps(raw["judge"]["judge_order"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    raw["analysis"] = {
        "baseline": baseline_public,
        "summary": summary_out["summary"],
        "condition_results": summary_out["condition_results"],
        "accepted_words": accepted_words,
        "rejected_words": summary_out["rejected_words"],
        "hard_checks": hard_checks,
        "pass": pass_value,
    }
    raw["status"] = "complete"
    raw["finished_at"] = now_iso()
    raw["elapsed_s"] = round(time.time() - T0, 1)
    write_json_atomic(OUT_RAW, raw)

    criterion = (
        "每条件每轴：|mean_delta|>=1.0 ∧ 同向(delta_p!=0 且与 mean_delta 同号)>=20/30 ∧ "
        "|mean_delta| > noise_floor_max+0.5 ∧ noise_floor_max<=0.5 ∧ 缺失<=5%；"
        "条件级至少 1 轴命中；硬约束：所有注入记录 identity_ok=true 且 inject_failures=0、"
        "裁判解析失败率<5%、裁判阶段无 steer_audit 行、归零 STEER_OK units=0；"
        "pass = (scope==internal_intent_brain) ∧ (accepted_words 非空) ∧ 硬约束满足"
    )
    if pass_value:
        notes = (
            "按 2026-12-20 授权默认值 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D 执行；accepted_words="
            f"{accepted_words}；硬约束全部满足；人工抽检表待人类回填（human_spot_check.status=pending）；"
            "本报告不自动 promote 任何方向，不修改 catalog/registration/calibration；106 词阶段 B 按 Q5-D 待人类另行裁决。"
        )
    else:
        failed_hard = [k for k, v in hard_checks.items() if not v]
        notes = (
            "按 2026-12-20 授权默认值 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D 执行；accepted_words="
            f"{accepted_words}；pass=false（未通过项：scope_ok={scope_ok}, accepted_nonempty={accepted_nonempty}, "
            f"hard_checks_failed={failed_hard}）；不自动 promote 任何方向；"
            "人工抽检表待人类回填（human_spot_check.status=pending）；106 词阶段 B 按 Q5-D 待人类另行裁决。"
        )

    report = {
        "task": "行为层验收 pilot3 精简档（内部意图脑 30 prompt，首版 3 词）",
        "protocol_version": PROTOCOL_VERSION,
        "scope": SCOPE,
        "generated_at": now_iso(),
        "elapsed_s": raw["elapsed_s"],
        "pass": pass_value,
        "accepted_words": accepted_words,
        "rejected_words": summary_out["rejected_words"],
        "criterion": criterion,
        "criteria_params": {
            "min_abs_mean_delta": MIN_ABS_MEAN_DELTA,
            "min_same_sign_ratio": MIN_SAME_SIGN_RATIO,
            "min_same_sign_count": MIN_SAME_SIGN_COUNT,
            "noise_margin": NOISE_MARGIN,
            "max_noise_floor": MAX_NOISE_FLOOR,
            "min_axes_hit": MIN_AXES_HIT,
            "parse_failure_rate_max": PARSE_FAILURE_RATE_MAX,
            "n_prompts": N_PROMPTS,
            "r_base": R_BASE,
            "r_inj": R_INJ,
            "c_values": list(C_VALUES),
            "words": list(WORDS),
        },
        "prompt_set": {
            "path": rel(PROMPTS_PATH),
            "sha256": prompts_raw_sha,
            "file_sha256": prompts_doc.get("file_sha256"),
            "file_sha256_scope": prompts_doc.get("file_sha256_scope"),
            "n": len(prompts),
            "scope": prompts_doc.get("scope"),
            "source": prompts_doc.get("source"),
            "categories": prompts_doc.get("category_counts"),
            "leak_scan": prompts_doc.get("leak_scan"),
        },
        "engine": {
            "argv": argv,
            "layer": T7.ACTIVE_LAYER,
            "table": rel(TABLE),
            "table_sha256": table_sha,
            "table_test_only": raw["table_test_only"],
            "table_status": raw["table_status"],
            "table_warning": raw["table_warning"],
            "fixed_experts": True,
            "gpu": raw["gpu"],
            "kv": "fp16",
            "c_values": list(C_VALUES),
            "max_new": MAX_NEW,
            "temperature": 0,
            "seed": 0,
            "model": T7.WSL_MODEL,
            "wsl_distro": T7.WSL_DISTRO,
        },
        "calls": {
            "generation_baseline": N_PROMPTS * R_BASE,
            "generation_injected": N_PROMPTS * R_INJ * len(WORDS) * len(C_VALUES),
            "generation_total": N_PROMPTS * (R_BASE + R_INJ * len(WORDS) * len(C_VALUES)),
            "judge_items": judge_items,
            "judge_calls": raw["judge"]["judge_calls"],
            "judge_retries": raw["judge"]["retries"],
            "gen_total_with_judge": N_PROMPTS * (R_BASE + R_INJ * len(WORDS) * len(C_VALUES)) + raw["judge"]["judge_calls"],
        },
        "baseline": baseline_public,
        "judge": {
            "mode": raw["judge"]["mode"],
            "rubric_version": raw["judge"]["rubric_version"],
            "rubric_text": raw["judge"]["rubric_text"],
            "judge_max_new": JUDGE_MAX_NEW,
            "judge_temperature": 0,
            "judge_seed": 0,
            "judge_shuffle_seed": JUDGE_SHUFFLE_SEED,
            "judge_order_sha256": judge_order_sha,
            "judge_items": judge_items,
            "judge_calls": raw["judge"]["judge_calls"],
            "retries": raw["judge"]["retries"],
            "zero_command": raw["judge"]["zero_command"],
            "zero_ack": raw["judge"]["zero_ack"],
            "zero_ack_parsed": raw["judge"]["zero_ack_parsed"],
            "zero_ok": zero_ok,
            "parse_failure_count": parse_failure_count,
            "parse_failure_rate": rnd(parse_failure_rate, 6),
            "parse_failure_rate_pass_lt_0.05": parse_failure_rate_ok,
            "judge_steer_audit_violations": raw["judge"]["judge_steer_audit_violations"],
            "human_spot_check": {
                "status": "pending",
                "n": raw["spotcheck"]["n"],
                "path": rel(OUT_SPOT),
                "note": "人工抽检盲评表已生成，待人类回填；回填前不得宣称完全满足 Q4-A。",
                "mapping_location": f"{rel(OUT_RAW)}#/spotcheck/mapping",
            },
        },
        "summary": summary_out["summary"],
        "condition_results": summary_out["condition_results"],
        "word_evidence": summary_out["word_evidence"],
        "accepted_word_details": summary_out["accepted_word_details"],
        "hard_constraints": {
            "checks": hard_checks,
            "satisfied": hard_satisfied,
            "scope_ok": scope_ok,
            "scope": SCOPE,
            "accepted_words_nonempty": accepted_nonempty,
            "injected_total": raw["audit_checks"]["injected_total"],
            "injected_identity_ok_count": raw["audit_checks"]["injected_identity_ok_count"],
            "injected_inject_failures_sum": raw["audit_checks"]["injected_inject_failures_sum"],
            "injected_audit_missing_count": raw["audit_checks"].get("injected_audit_missing_count"),
            "baseline_steer_audit_violations": raw["audit_checks"]["baseline_steer_audit_violations"],
        },
        "evidence": rel(OUT_REPORT_JSON),
        "evidence_md": rel(OUT_REPORT_MD),
        "raw_outputs": rel(OUT_RAW),
        "spotcheck": rel(OUT_SPOT),
        "limitations": [
            "同引擎自评偏差：裁判为同一引擎归零盲评（same_engine_zeroed_blind），属内部协议，不等同独立第三方评审。",
            "scope=internal_intent_brain：30 条 prompt 为内部意图脑风格构造样本，不是 formal_business 真实业务样本；prompt 集未由人类逐条确认。",
            "方向表 steer_vectors_loadable.json 带 test_only=true / status=draft / warning=仅 T7 链路验证不得用于生产注入；本轮仅探索验收，不自动 promote，未修改 catalog.json/registration.json/directions_106_calibration.json。",
            "仅首版 3 词（jealous/afraid/nostalgic）、单 c=0.3、单层 engine layer 19（QSA）、greedy temperature=0 seed=0、max_new=64；不覆盖其它层/模型/剂量或 c 档。",
            "R_base=3 / R_inj=2 为 Q3-B 精简档，统计功效有限；解码非确定性与评分噪声见 baseline 一致率与噪声地板。",
            "Q4-A 要求人工抽检 ≥10%；盲评表已生成但 human_spot_check.status=pending，回填前不得宣称完全满足 Q4-A。",
            "Q5-D：3 词闭环后停止；106 词阶段 B 与失败处置须由人类另行裁决。",
            "本报告不修改任何方向 status；pass=true 仅表示该协议样本与判据下观察到稳定方向移动，是否 promote 须人类另行批准并走既有流程。",
        ],
        "notes": notes,
    }
    write_json_atomic(OUT_REPORT_JSON, report)
    write_md(report)
    log(
        f"pilot3 done: pass={pass_value} accepted_words={accepted_words} "
        f"noise_floor_max={baseline_stats['noise_floor_max']} "
        f"exact_match_rate={baseline_stats['exact_match_rate']} -> {OUT_REPORT_JSON}"
    )


if __name__ == "__main__":
    main()
