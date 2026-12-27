#!/usr/bin/env python3
"""measure_v2：vLLM W4A16 106 方向两阶段行为筛查 runner（Stage1/Stage2；预注册驱动）。

与 strata 版 `measure_v2_behavior.py` 对齐的测量口径（不改 Q2-A 阈值/rubric/提示词）：
  * 生成：raw token ids（`encode(text, add_special_tokens=False)`）、`max_new=256`、
    `temperature=0.0, seed=0`；每条件把该条件全部 prompts 单批送入 vLLM `llm.generate`；
    注入通过外挂插件 `vllm_steer_hook`（文件 spec/audit/state IPC；`audit.max_tokens=1024`）；
  * baseline：同引擎同批、spec `enabled=false` 生成（`r_base=1`，预期 0 审计文件）；
  * 盲评：全部注入完成后写 spec `enabled=false`，对 baseline+全部注入行按
    `random.Random(20261220).shuffle` 顺序做 chat 模板（enable_thinking=False）裁判，
    模板 `P3.JUDGE_TEMPLATE`（rubric ba-3axis-v1 未改）、`judge_max_new=128`、严格解析重试 1 次、
    baseline 前 `--judge-repeat` 条复评；
  * 停损（强制默认启用）：任一注入行 clamp_hit_both>0 即中止；崩坏（empty/en_think_leak/repeat_run）
    baseline>0 或任一条件/累计>5% 即中止；
  * raw 字段兼容 `analyze_measure_v2.py`（records/conditions_meta/judge/audit_checks/generation_params）。

预注册：`data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage.md`。
运行环境：WSL `/opt/vv/bin/python`，GPU 独占（不并发其他 GPU 任务）；`speculative_config=None` 硬规则。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
for _p in (str(ROOT), str(EMO_DIR), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import behavior_acceptance_pilot3 as P3  # noqa: E402
import measure_v2_behavior as M2  # noqa: E402
from vllm_steer_ref import build_unit_f32  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
GEN_DIR = ROOT / "data" / "generated" / "emotion171"
DEFAULT_TABLE = GEN_DIR / "option4" / "steer_vectors_loadable_full106_random3_vllm_w4a16.json"
DEFAULT_CALIB = GEN_DIR / "vllm_w4a16_calib" / "calib.json"
DEFAULT_PREREG = "data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage.md"
DEFAULT_COND = {
    "stage1": OUT_DIR / "measure_v2_vllm106_stage1_conditions.json",
    "stage2": OUT_DIR / "measure_v2_vllm106_stage2_conditions.json",
    "smoke": OUT_DIR / "measure_v2_vllm106_stage1_conditions.json",
}
DEFAULT_MODEL = "/root/models/Qwen3.6-35B-A3B-W4A16"
LAYER_GROUP = {"GDN": 0, "QSA": 1}
T0 = time.time()
_RID_SUFFIX = re.compile(r"^(.*)-[0-9a-f]{8}$")


class StopRuleTriggered(Exception):
    """预注册停损规则触发（clamp 强度上限 / 结构崩坏率）。"""


# --------------------------------------------------------------------------------------------- utils
def log(msg: str, log_path: Path | None = None) -> None:
    """带时间戳/耗时日志（控制台 + 追加文件）。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)"
    print(line, flush=True)
    if log_path is not None:
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def err(msg: str, log_path: Path | None = None) -> None:
    """错误日志。"""
    line = f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} ({time.time() - T0:.1f}s)"
    print(line, file=sys.stderr, flush=True)
    if log_path is not None:
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def rel(path: Path) -> str:
    """相对 ROOT 的 POSIX 路径。"""
    try:
        return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except Exception:  # noqa: BLE001
        return str(path)


def sha256_file(path: Path) -> str:
    """文件字节 sha256（分块）。"""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json_atomic(path: Path, doc, *, indent: int | None = None) -> None:
    """原子写 JSON（compact 默认；Windows 冲突重试）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    if indent is None:
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(doc, ensure_ascii=False, indent=indent) + "\n"
    tmp.write_text(text, encoding="utf-8")
    try:
        from cx_steer._atomic import replace_with_retry

        replace_with_retry(tmp, path)
        return
    except Exception:  # noqa: BLE001
        pass
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.5)
    tmp.replace(path)


def norm_rid(rid: str) -> str:
    """去掉 vLLM 内部 8 位 hex 后缀（与插件 `_norm_rid` 同式）。"""
    m = _RID_SUFFIX.match(str(rid))
    return m.group(1) if m else str(rid)


def safe_name(rid: str) -> str:
    """文件名安全化（与插件一致）。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", rid) or "req"


def find_audit(audit_dir: Path, req_id: str) -> dict | None:
    """按归一化 req_id 读取审计 JSON。"""
    for name in (f"{safe_name(norm_rid(req_id))}.json", f"{safe_name(req_id)}.json"):
        p = audit_dir / name
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
    return None


def wait_audits(audit_dir: Path, req_ids: list[str], timeout_s: float) -> dict[int, dict]:
    """轮询收集一批请求的审计 JSON，返回 {序号: audit}（缺失项不在结果中）。"""
    deadline = time.time() + float(timeout_s)
    found: dict[int, dict] = {}
    pending = set(range(len(req_ids)))
    while pending and time.time() < deadline:
        for i in list(pending):
            a = find_audit(audit_dir, req_ids[i])
            if a is not None:
                found[i] = a
                pending.discard(i)
        if pending:
            time.sleep(0.05)
    return found


def clean_dir(d: Path, pattern: str = "*") -> None:
    """清空目录中匹配文件。"""
    if d.is_dir():
        for f in d.glob(pattern):
            if f.is_file():
                f.unlink()


def list_json_names(d: Path) -> list[str]:
    """目录下 json 文件名列表（排序）。"""
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def chat_ids(tok, text: str) -> list[int]:
    """chat 模板 encode（enable_thinking=False，用于裁判阶段；同 measure_v2_behavior.chat_ids）。"""
    out = tok.apply_chat_template(
        [{"role": "user", "content": text}], add_generation_prompt=True, tokenize=True, enable_thinking=False
    )
    ids = out["input_ids"] if hasattr(out, "keys") else out
    return [int(x) for x in ids]


def decode_tokens(tok, tokens: list[int]) -> str:
    """解码生成 token（与 B5/T7B 同式：skip_special_tokens=True 后 strip）。"""
    return tok.decode(tokens, skip_special_tokens=True).strip()


def read_speculative_config(llm) -> object:
    """尽力读取 vLLM 实际 speculative_config。"""
    cands = [
        lambda: llm.llm_engine.vllm_config.speculative_config,
        lambda: llm.llm_engine.engine_core.engine_core.vllm_config.speculative_config,
        lambda: llm.vllm_config.speculative_config,
    ]
    for fn in cands:
        try:
            v = fn()
            return None if v is None else repr(v)
        except Exception:  # noqa: BLE001
            continue
    return "unreadable"


# --------------------------------------------------------------------------------------------- spec / units
def build_units(calib_layers: dict, cond: dict) -> list[dict]:
    """按预注册公式构造某条件的 5 层 units（vllm_steer_ref.build_unit_f32 同式）。"""
    units = []
    for u in cond["units"]:
        layer = int(u["layer"])
        slot_u = int(u.get("slot", cond["slot"]))
        cal = calib_layers[str(layer)]
        unit = build_unit_f32(cal, layer, slot_u, float(u["c"]))
        unit["g"] = float(u.get("g", 1.0))
        unit["g_raw"] = float(u.get("g", 1.0))
        unit["layer_group"] = int(LAYER_GROUP.get(str(cal.get("layer_group", "")), 0))
        units.append(unit)
    return units


def make_spec(table_path: str, units: list[dict], *, enabled: bool, audit_max_tokens: int) -> dict:
    """构造插件 spec 文档（带 nonce；驱动原子写，worker 按内容 sha 重载）。"""
    return {
        "v": 1,
        "nonce": time.time_ns(),
        "enabled": bool(enabled),
        "table": str(table_path),
        "epsilon": [0.05, 0.07],
        "tau": 0.0,
        "omega": 1.0,
        "audit": {"enabled": True, "max_units": 64, "max_tokens": int(audit_max_tokens)},
        "units": units if enabled else [],
    }


def structural_check_row(audit: dict | None, audit_max_tokens: int) -> list[str]:
    """逐行审计结构不变量检查；返回失败码列表（空=通过）。"""
    if audit is None:
        return ["audit_missing"]
    errs: list[str] = []
    if audit.get("enabled") is not True:
        errs.append("enabled_not_true")
    if audit.get("units") != 5:
        errs.append("units_ne_5")
    if audit.get("loaded_dirs") != 1:
        errs.append("loaded_dirs_ne_1")
    il = int(audit.get("injected_layers") or 0)
    if not (il > 0 and il % 5 == 0):
        errs.append("injected_layers_bad")
    if audit.get("identity_ok") is not True:
        errs.append("identity_not_true")
    if int(audit.get("inject_failures") or 0) != 0:
        errs.append("inject_failures_nonzero")
    if int(audit.get("clamp_hit_both") or 0) != 0:
        errs.append("clamp_hit_both_nonzero")
    if audit.get("audit_truncated") is not False:
        errs.append("audit_truncated")
    tok = int(audit.get("tokens") or 0)
    samples = int(audit.get("samples") or 0)
    if samples != min(tok, int(audit_max_tokens)) * 5:
        errs.append("samples_formula_mismatch")
    return errs


def update_audit_checks(raw: dict) -> None:
    """汇总注入审计计数（与 analyze_measure_v2 兼容字段）。"""
    allv = [x for k, v in raw["records"].items() if k != "baseline" for x in v]
    raw["audit_checks"]["injected_total"] = len(allv)
    raw["audit_checks"]["injected_identity_ok_count"] = sum(1 for x in allv if x.get("identity_ok") is True)
    raw["audit_checks"]["injected_inject_failures_sum"] = sum(int(x.get("inject_failures") or 0) for x in allv)
    raw["audit_checks"]["injected_audit_missing_count"] = sum(1 for x in allv if x.get("audit") is None)


def baseline_stop_triggered(collapse_rows: int, n: int, threshold: float) -> bool:
    """预注册 v2：baseline 崩坏率严格大于阈值才停损（≤5% 允许并隔离；>5% 停损）。"""
    return bool(threshold > 0 and n > 0 and (collapse_rows / n) > threshold)


def condition_stop_triggered(collapse_rows: int, n: int, threshold: float) -> bool:
    """单条件崩坏率严格大于阈值才整批停损（v3 默认 10%；v4 传 0 关闭，由缺失容忍判 condition_valid）。"""
    return bool(threshold > 0 and n > 0 and (collapse_rows / n) > threshold)


def cumulative_stop_triggered(collapse_rows: int, n: int, threshold: float, min_rows: int = 0) -> bool:
    """预注册 v4：累计注入崩坏率严格大于阈值才整批停损；需累计行数 ≥ min_rows 后才生效（避免单条件尖峰误判）。"""
    return bool(threshold > 0 and n > 0 and n >= int(min_rows) and (collapse_rows / n) > threshold)


def is_quarantined_row(rec: dict) -> bool:
    """该行是否为隔离行（baseline 崩坏隔离；不送盲评、不参与配对/复评）。"""
    j = rec.get("judge")
    return bool(rec.get("quarantine") or (isinstance(j, dict) and j.get("quarantined") is True))


def apply_quarantine_judge(all_rows: list[dict]) -> int:
    """预注册 v2：给隔离行预置 judge 占位（parse_ok=None → analyze 视为缺失而非 parse 失败）。

    返回置位的行数。待盲评行判定：`isinstance(judge, dict) and "parse_ok" in judge` 会跳过
    占位行（pending 列表因此排除隔离行），不产生 judge_calls/retries/parse_failure_count。
    """
    n = 0
    for rec in all_rows:
        if rec.get("quarantine"):
            rec["judge"] = {"judge_idx": None, "scores": None, "parse_ok": None, "attempts": 0,
                            "attempts_raw": [], "quarantined": True}
            n += 1
    return n


def structural_summary(raw: dict, audit_max_tokens: int) -> dict:
    """汇总逐行结构不变量检查结果与 clamp/truncated 计数。"""
    rows = [x for k, v in raw["records"].items() if k != "baseline" for x in v]
    hist: dict[str, int] = {}
    ok = 0
    for x in rows:
        errs = structural_check_row(x.get("audit"), audit_max_tokens)
        if not errs:
            ok += 1
        for e in errs:
            hist[e] = hist.get(e, 0) + 1
    clamped = sum(1 for x in rows if int((x.get("audit") or {}).get("clamp_hit_both") or 0) > 0)
    truncated = sum(1 for x in rows if (x.get("audit") or {}).get("audit_truncated") is True)
    return {
        "rows": len(rows), "rows_structural_ok": ok, "rows_structural_fail": len(rows) - ok,
        "failure_histogram": hist, "rows_clamp_hit_both_gt0": clamped,
        "rows_audit_truncated": truncated,
    }


# --------------------------------------------------------------------------------------------- runner
def _stage_context(args: argparse.Namespace) -> tuple[str, Path, Path]:
    """解析 stage/tag/conditions 路径。"""
    stage = args.stage
    tag = args.tag
    if not tag:
        tag = "measure_v2_vllm106_smoke" if stage == "smoke" else f"measure_v2_vllm106_{stage}"
    if stage == "smoke" and tag in ("measure_v2_vllm106_stage1", "measure_v2_vllm106_stage2"):
        raise SystemExit("smoke stage 不能使用正式 tag（避免污染正式 raw）")
    cond_path = Path(args.conditions).resolve() if args.conditions else DEFAULT_COND[stage]
    return tag, cond_path, OUT_DIR


def _build_conditions(cond_doc: dict, calib_layers: dict, prompts: list[dict]) -> list[dict]:
    """把条件 JSON 编译为内部条件列表（含 units 与 meta）。"""
    built = []
    for c in cond_doc["conditions"]:
        slot = int(c["slot"])
        units = build_units(calib_layers, c)
        slots = [int(u.get("slot", slot)) for u in c["units"]]
        built.append({
            "name": c["name"], "word": c.get("word"), "kind": c.get("kind", "screen_candidate"),
            "a_variant": c.get("a_variant"), "c_config": c.get("c_config"),
            "base_condition": c.get("base_condition"),
            "slot": slot, "slots": slots,
            "layers": [int(u["layer"]) for u in c["units"]],
            "c_values": [float(u["c"]) for u in c["units"]],
            "g_values": [float(u.get("g", 1.0)) for u in c["units"]],
            "units": units,
        })
    names = [c["name"] for c in built]
    if len(names) != len(set(names)):
        raise SystemExit("条件名重复")
    return built


def _conditions_meta(built: list[dict]) -> list[dict]:
    """conditions_meta（raw 且 analyze_measure_v2 依赖的字段）。"""
    return [{k: c.get(k) for k in ("name", "word", "kind", "a_variant", "c_config", "base_condition",
                                    "slot", "slots", "layers", "c_values", "g_values")} for c in built]


def _skeleton_raw(args: argparse.Namespace, *, tag: str, cond_path: Path, cond_doc: dict,
                  table_path: Path, table_sha: str, calib_path: Path, calib_sha: str,
                  prompts_path: Path, prompts_doc: dict, prompts_meta: dict, prompts: list[dict],
                  built: list[dict], max_prompt_tokens: int) -> dict:
    """构造 raw 骨架。"""
    collapse_rx = args.collapse_regex
    return {
        "task": f"measure_v2 vLLM W4A16 106 两阶段行为筛查（{tag}）",
        "stage": args.stage,
        "is_smoke": bool(args.stage == "smoke"),
        "tag": tag,
        "prereg": args.prereg,
        "conditions_doc": rel(cond_path),
        "conditions_doc_sha256": sha256_file(cond_path),
        "protocol_version": P3.PROTOCOL_VERSION,
        "rubric_version": P3.RUBRIC_VERSION,
        "scope": P3.SCOPE,
        "started_at": P3.now_iso(),
        "finished_at": None,
        "elapsed_s": None,
        "runner_argv": " ".join(sys.argv),
        "runner_path": rel(Path(__file__).resolve()),
        "runner_sha256": sha256_file(Path(__file__).resolve()),
        "prereg_sha256": (sha256_file((ROOT / args.prereg).resolve())
                          if (ROOT / args.prereg).resolve().is_file() else None),
        "engine_argv": "vllm offline LLM.generate (tp={tp}, kv={kv}, enforce_eager=True, speculative_config=None)".format(
            tp=args.tp, kv=args.kv_dtype),
        "gpu": f"vllm_tp{args.tp}",
        "table": rel(table_path),
        "table_sha256": table_sha,
        "calib": rel(calib_path),
        "calib_sha256": calib_sha,
        "prompts": prompts_meta,
        "generation_params": {
            "max_new": args.max_new, "judge_max_new": args.judge_max_new,
            "temperature": 0, "seed": 0, "r_base": args.r_base, "r_inj": 1,
            "prompt_limit": args.limit_prompts,
            "max_prompt_tokens": max_prompt_tokens,
            "audit_max_tokens": args.audit_max_tokens,
            "engine_bin": "vllm_w4a16_tp2",
            "judge_batch_size": args.judge_batch_size,
        },
        "limits": {"limit_prompts": args.limit_prompts, "limit_conditions": args.limit_conditions,
                   "only_condition_names": args.only_condition_names},
        "stop_checks": {
            "enabled": bool(args.stop_on_clamp or args.stop_collapse_rate > 0 or args.condition_collapse_rate > 0),
            "collapse_rate_threshold": args.stop_collapse_rate,
            "condition_collapse_threshold": args.condition_collapse_rate,
            "cumulative_min_rows": args.cumulative_min_rows,
            "collapse_rule": "v4: clamp>0 stops; baseline collapse_rate>threshold stops; cumulative injected collapse_rate>threshold stops only after cumulative_min_rows; per-condition stop disabled when condition_collapse_threshold=0; all collapse rows quarantined",
            "collapse_regex": collapse_rx,
            "stop_on_clamp": bool(args.stop_on_clamp),
            "baseline": None, "by_condition": {}, "cumulative": None, "triggered": None,
        },
        "judge": {
            "mode": "same_engine_zeroed_blind",
            "rubric_version": P3.RUBRIC_VERSION,
            "rubric_text": P3.RUBRIC_TEXT,
            "rubric_template": P3.JUDGE_TEMPLATE,
            "template_variant": "pilot3",
            "judge_mode": "chat",
            "chat_template_enable_thinking": False,
            "judge_max_new": args.judge_max_new,
            "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED,
            "zero_ack": None, "zero_ok": False,
            "zero_ack_note": "driver-side marker; zero_ok derived from absence of baseline/judge audit files, not a plugin ack",
            "judge_calls": 0, "retries": 0,
            "parse_failure_count": 0, "parse_failures": [], "parse_failure_rate": None,
            "judge_steer_audit_violations": 0,
            "repeat_targets": min(args.judge_repeat, len(prompts)), "repeat_done": 0,
            "repeat_scores": {}, "repeat_parse_failure": 0,
            "judge_new_audit_files": [],
        },
        "conditions_meta": _conditions_meta(built),
        "records": {"baseline": []},
        "phase_status": {},
        "audit_checks": {
            "baseline_steer_audit_violations": 0, "injected_total": 0,
            "injected_identity_ok_count": 0, "injected_inject_failures_sum": 0,
            "injected_audit_missing_count": 0, "judge_steer_audit_violations": 0,
        },
        "baseline_audit_files": [],
        "structural_checks": {"rows": 0, "rows_structural_ok": 0, "rows_structural_fail": 0,
                              "failure_histogram": {}, "rows_clamp_hit_both_gt0": 0,
                              "rows_audit_truncated": 0},
        "smoke_diagnostics": None,
        "engine_meta": None,
        "status": "initializing",
        "error": None,
    }


def _check_outputs_order(outs: list, ids_list: list[list[int]]) -> None:
    """校验 vLLM 输出数量/顺序与输入 prompt_token_ids 一致（防错配）。"""
    if len(outs) != len(ids_list):
        raise RuntimeError(f"vllm 输出数不一致：{len(outs)} vs {len(ids_list)}")
    prev = -1
    for i, (o, ids) in enumerate(zip(outs, ids_list)):
        rid = str(o.request_id)
        head = rid.split("-")[0]
        if not head.isdigit():
            raise RuntimeError(f"request_id 非数字前缀: {rid!r}")
        if int(head) <= prev:
            raise RuntimeError(f"request_id 非升序: {rid} after {prev}")
        prev = int(head)
        pt = getattr(o, "prompt_token_ids", None)
        if pt is not None and [int(x) for x in pt] != ids:
            raise RuntimeError(f"prompt_token_ids 不匹配（第 {i} 条，req={rid}）")


def _gen_batch(llm, SamplingParams, ids_list: list[list[int]], max_tokens: int) -> list:
    """单批 greedy 生成（temperature=0/seed=0；返回与输入顺序一致的 RequestOutput 列表）。"""
    sp = SamplingParams(max_tokens=max_tokens, temperature=0.0, seed=0)
    outs = llm.generate([{"prompt_token_ids": ids} for ids in ids_list], sp, use_tqdm=False)
    _check_outputs_order(outs, ids_list)
    return outs


def run(args: argparse.Namespace) -> int:
    """执行 Stage1/Stage2/smoke 采集（生成 + 盲评），raw 增量原子落盘。"""
    tag, cond_path, out_dir = _stage_context(args)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")
    out_raw = Path(args.out_raw).resolve() if args.out_raw else (out_dir / f"{tag}_raw.json")
    out_log = out_dir / f"{tag}.log"
    out_dir.mkdir(parents=True, exist_ok=True)
    with out_log.open("a", encoding="utf-8") as fh:
        fh.write(f"\n===== run start {time.strftime('%Y-%m-%d %H:%M:%S')} tag={tag} stage={args.stage} =====\n")

    cond_doc = json.loads(cond_path.read_text(encoding="utf-8"))
    prompts_path = Path(args.prompts_file).resolve() if args.prompts_file else (ROOT / cond_doc["prompts_file"]).resolve()
    prompts_doc, prompts = M2.load_prompts_custom(prompts_path)
    if args.limit_prompts and args.limit_prompts > 0:
        prompts = prompts[: args.limit_prompts]
    if args.only_condition_names:
        wanted = [x.strip() for x in args.only_condition_names.split(",") if x.strip()]
        cond_doc = dict(cond_doc)
        cond_doc["conditions"] = [c for c in cond_doc["conditions"] if c["name"] in set(wanted)]
        missing = [x for x in wanted if x not in {c["name"] for c in cond_doc["conditions"]}]
        if missing:
            raise SystemExit(f"--only-condition-names 未找到：{missing}")
    if args.limit_conditions and args.limit_conditions > 0:
        cond_doc = dict(cond_doc)
        cond_doc["conditions"] = cond_doc["conditions"][: args.limit_conditions]

    table_path = Path(args.table).resolve() if args.table else (ROOT / cond_doc["table"]).resolve()
    calib_path = Path(args.calib).resolve() if args.calib else (ROOT / cond_doc.get(
        "calib", "data/generated/emotion171/vllm_w4a16_calib/calib.json")).resolve()
    table_sha = sha256_file(table_path)
    calib_sha = sha256_file(calib_path)
    calib_layers = json.loads(calib_path.read_text(encoding="utf-8"))["layers"]
    built = _build_conditions(cond_doc, calib_layers, prompts)

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
    prompt_ids_list = [tok.encode(p["text"], add_special_tokens=False) for p in prompts]
    max_prompt_tokens = max(len(x) for x in prompt_ids_list)
    prompts_meta = {
        "path": rel(prompts_path), "version": prompts_doc.get("version"),
        "name": prompts_doc.get("name"), "sha256": sha256_file(prompts_path),
        "canonical_sha256": prompts_doc.get("file_sha256"),
        "n": len(prompts), "n_source": len(prompts_doc.get("prompts") or []),
        "scope": prompts_doc.get("name") or f"n{len(prompts)}",
    }

    work = Path(args.work).resolve() if args.work else (out_dir / f"{tag}_work")
    spec_path = work / "spec.json"
    audit_dir = work / "audit"
    state_dir = work / "state"

    raw = None
    resuming = False
    if args.resume and out_raw.is_file():
        prev = json.loads(out_raw.read_text(encoding="utf-8"))
        if prev.get("table_sha256") != table_sha or (prev.get("prompts") or {}).get("canonical_sha256") != prompts_doc.get("file_sha256") \
                or prev.get("conditions_doc_sha256") != sha256_file(cond_path) or \
                (prev.get("generation_params") or {}).get("max_new") != args.max_new or \
                (prev.get("generation_params") or {}).get("judge_max_new") != args.judge_max_new or \
                (prev.get("generation_params") or {}).get("prompt_limit") != args.limit_prompts:
            raise SystemExit("--resume 与既有 raw 的参数/表/prompt/条件不一致，拒绝续跑")
        meta_names = [m["name"] for m in prev.get("conditions_meta") or []]
        if meta_names != [c["name"] for c in built]:
            raise SystemExit("--resume 条件列表不一致")
        if prev.get("status") == "complete":
            log("已有 complete raw，无需续跑", out_log)
            return 0
        if (prev.get("stop_checks") or {}).get("triggered") is not None:
            raise SystemExit("既有 raw 已触发停损（stopped_by_stop_rule），禁止 --resume；须按预注册重新预注册后再跑")
        raw = prev
        resuming = True
        raw["status"] = "running"
        raw["error"] = None
        shutil.rmtree(audit_dir, ignore_errors=True)
        shutil.rmtree(state_dir, ignore_errors=True)
        log(f"resume from {rel(out_raw)}: baseline_rows={len(raw['records'].get('baseline') or [])} "
            f"done_conditions={sum(1 for k, v in raw['records'].items() if k != 'baseline' and len(v) == len(prompts))}",
            out_log)
    else:
        raw = _skeleton_raw(
            args, tag=tag, cond_path=cond_path, cond_doc=cond_doc, table_path=table_path, table_sha=table_sha,
            calib_path=calib_path, calib_sha=calib_sha, prompts_path=prompts_path, prompts_doc=prompts_doc,
            prompts_meta=prompts_meta, prompts=prompts, built=built, max_prompt_tokens=max_prompt_tokens,
        )
        shutil.rmtree(work, ignore_errors=True)

    for d in (work, audit_dir, state_dir):
        d.mkdir(parents=True, exist_ok=True)
    write_json_atomic(spec_path, make_spec(str(table_path), [], enabled=False,
                                           audit_max_tokens=args.audit_max_tokens))
    os.environ["CXS_STEER_SPEC"] = str(spec_path)
    os.environ["CXS_STEER_AUDIT_DIR"] = str(audit_dir)
    os.environ["CXS_STEER_STATE_DIR"] = str(state_dir)
    for k in ("CXS_STEER_CAPTURE_DIR", "CXS_STEER_CAPTURE_LAYERS", "CXS_STEER_DIAG"):
        os.environ.pop(k, None)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")

    write_json_atomic(out_raw, raw)
    log(f"tag={tag} stage={args.stage} prompts={len(prompts)} conditions={len(built)} "
        f"max_new={args.max_new} judge_max_new={args.judge_max_new} r_base={args.r_base} "
        f"table_sha={table_sha[:16]} calib_sha={calib_sha[:16]} max_prompt_tokens={max_prompt_tokens}", out_log)

    from vllm import LLM, SamplingParams

    llm_kwargs = {
        "model": args.model, "tokenizer": str(args.tokenizer), "tensor_parallel_size": args.tp,
        "dtype": "auto", "max_model_len": 2048, "gpu_memory_utilization": args.gpu_util,
        "enforce_eager": True, "trust_remote_code": True, "language_model_only": True,
        "kv_cache_dtype": args.kv_dtype, "max_num_seqs": 256, "max_num_batched_tokens": 8192,
        "enable_prefix_caching": False, "disable_log_stats": True, "seed": 0,
    }
    log(f"building LLM (tp={args.tp}, kv={args.kv_dtype}) ...", out_log)
    t_load = time.time()
    try:
        llm = LLM(**llm_kwargs)
    except BaseException as exc:  # noqa: BLE001
        raw["status"] = "error"
        raw["error"] = f"LLM init failed: {type(exc).__name__}: {exc}"
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        write_json_atomic(out_raw, raw)
        err(raw["error"], out_log)
        raise
    load_s = time.time() - t_load
    spec_cfg = read_speculative_config(llm)
    spec_ok = spec_cfg is None or spec_cfg == "None"
    states = []
    for p in sorted(state_dir.glob("state_pid*.json")):
        try:
            states.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    fused_vals = sorted({s.get("fused_allreduce_norm") for s in states})
    engine_meta = {
        "vllm_version": next((s.get("vllm_version") for s in states), None),
        "speculative_config": spec_cfg, "speculative_ok": bool(spec_ok),
        "enforce_eager": True, "kv_cache_dtype": args.kv_dtype, "tp": args.tp,
        "load_s": round(load_s, 1), "llm_kwargs": {k: v for k, v in llm_kwargs.items() if k != "tokenizer"},
        "fused_allreduce_norm": fused_vals, "n_state_files": len(states),
        "table_sha256": table_sha, "calib_sha256": calib_sha,
        "audit_max_tokens": args.audit_max_tokens,
    }
    raw["engine_meta"] = engine_meta
    raw["started_generation_at"] = P3.now_iso()
    raw["status"] = "running"
    write_json_atomic(out_raw, raw)
    log(f"LLM ready in {load_s:.1f}s; speculative_config={spec_cfg!r}; fused_allreduce_norm={fused_vals}; "
        f"state_files={len(states)}", out_log)
    if not spec_ok:
        raw["status"] = "error"
        raw["error"] = f"speculative_config must be None, got {spec_cfg!r}"
        write_json_atomic(out_raw, raw)
        raise RuntimeError(raw["error"])
    if not (states and all(v == "disabled" for v in fused_vals)):
        raw["status"] = "error"
        raw["error"] = f"fused_allreduce_norm not disabled in state files: {fused_vals} (n={len(states)})"
        write_json_atomic(out_raw, raw)
        raise RuntimeError(raw["error"])

    collapse_rx = re.compile(args.collapse_regex, re.I)
    smoke_diag: dict = {"enabled": bool(args.smoke_determinism),
                        "baseline_repeat": None, "single_vs_batch_disabled": None,
                        "injected_single_vs_batch": None}
    if args.smoke_determinism and args.stage != "smoke":
        raise SystemExit("--smoke-determinism 只允许 --stage smoke")
    if args.smoke_determinism:
        raw["smoke_diagnostics"] = smoke_diag

    def _stop_trigger(msg: str) -> None:
        raw["stop_checks"]["triggered"] = msg
        raw["status"] = "stopped_by_stop_rule"
        raw["error"] = f"StopRuleTriggered: {msg}"
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        write_json_atomic(out_raw, raw)

    try:
        # ---- 1) baseline（spec disabled）----
        b_rows = raw["records"].get("baseline") or []
        raw["records"]["baseline"] = b_rows
        need_baseline = len(b_rows) < len(prompts) * args.r_base
        if not need_baseline:
            raw["phase_status"]["baseline"] = f"done {len(b_rows)}/{len(prompts) * args.r_base} (resume)"
            log(f"baseline skipped on resume ({len(b_rows)} rows)", out_log)
        else:
            b_rows.clear()
            raw["records"]["baseline"] = b_rows
            raw["phase_status"]["baseline"] = "running"
            clean_dir(audit_dir, "*.json")
            t_b = time.time()
            for rep in range(args.r_base):
                outs = _gen_batch(llm, SamplingParams, prompt_ids_list, args.max_new)
                for pi, p in enumerate(prompts):
                    o = outs[pi]
                    tokens = [int(x) for x in o.outputs[0].token_ids]
                    text = decode_tokens(tok, tokens)
                    flags = M2.collapse_flags(text, collapse_rx)
                    b_rows.append({
                        "item_id": f"baseline:p{pi:02d}:r{rep}", "condition": "baseline", "kind": "baseline",
                        "prompt_id": p["prompt_id"], "prompt_idx": pi, "replica": rep,
                        "word": None, "c": None, "slot": None, "request_id": str(o.request_id),
                        "steer_ack": None, "audit": None, "identity_ok": None, "inject_failures": None,
                        "audit_units": None, "text": text, "tokens": tokens, "n_tokens": len(tokens),
                        "collapse_flags": flags, "quarantine": bool(flags),
                    })
                write_json_atomic(out_raw, raw)
                log(f"baseline rep {rep} done {len(b_rows)}/{len(prompts) * args.r_base} "
                    f"({(time.time() - t_b) / max(1, len(b_rows)):.2f}s/GEN avg)", out_log)
            b_audit_files = list_json_names(audit_dir)
            raw["baseline_audit_files"] = b_audit_files
            raw["audit_checks"]["baseline_steer_audit_violations"] = len(b_audit_files)
            raw["phase_status"]["baseline"] = f"done {len(b_rows)}/{len(prompts) * args.r_base}"
            if b_audit_files:
                err(f"baseline 阶段出现审计文件（硬约束失败）：{b_audit_files[:5]}", out_log)
            b_col = sum(1 for x in b_rows if x.get("collapse_flags"))
            q_ids = [x["item_id"] for x in b_rows if x.get("quarantine")]
            raw["stop_checks"]["baseline"] = {
                "n": len(b_rows), "collapse_rows": b_col, "collapse_rate": P3.rnd(b_col / len(b_rows), 6),
                "rule": "pre-reg v2: stop if baseline collapse_rate > threshold; flagged baseline rows quarantined",
                "quarantined_item_ids": q_ids,
            }
            raw["baseline_quarantine"] = {
                "rule": "baseline rows flagged collapse are quarantined (excluded from judging & paired analysis; "
                        "missing tolerance <=5%)",
                "n": len(q_ids), "item_ids": q_ids, "n_prompts": len(prompts),
            }
            write_json_atomic(out_raw, raw)
            log(f"stop_check baseline collapse={b_col}/{len(b_rows)} quarantined={q_ids}", out_log)
            if raw["stop_checks"]["enabled"] and baseline_stop_triggered(b_col, len(b_rows), args.stop_collapse_rate):
                _stop_trigger(f"baseline collapse_rate {b_col}/{len(b_rows)}")
                raise StopRuleTriggered(f"baseline collapse_rate {b_col}/{len(b_rows)} > {args.stop_collapse_rate}")

        # ---- 1b) smoke 确定性诊断（仅诊断，不入正式统计）----
        if args.smoke_determinism:
            base_rows = raw["records"]["baseline"][: len(prompts)]
            if len(base_rows) < len(prompts):
                raise RuntimeError("smoke 确定性诊断缺少 baseline 行")
            clean_dir(audit_dir, "*.json")
            outs_rep = _gen_batch(llm, SamplingParams, prompt_ids_list, args.max_new)
            per_ok = []
            for pi in range(len(prompts)):
                toks = [int(x) for x in outs_rep[pi].outputs[0].token_ids]
                per_ok.append(toks == base_rows[pi]["tokens"])
            files_rep = list_json_names(audit_dir)
            clean_dir(audit_dir, "*.json")
            outs_one = _gen_batch(llm, SamplingParams, [prompt_ids_list[0]], args.max_new)
            toks_one = [int(x) for x in outs_one[0].outputs[0].token_ids]
            files_one = list_json_names(audit_dir)
            smoke_diag["baseline_repeat"] = {
                "n_prompts": len(prompts), "per_prompt_equal": per_ok,
                "all_equal": all(per_ok), "audit_files": files_rep,
            }
            smoke_diag["single_vs_batch_disabled"] = {
                "prompt_idx": 0, "equal": toks_one == base_rows[0]["tokens"],
                "n_tokens_batch": len(base_rows[0]["tokens"]), "n_tokens_single": len(toks_one),
                "audit_files": files_one,
            }
            extra_files = sorted(set(files_rep) | set(files_one))
            if extra_files:
                raw["baseline_audit_files"] = sorted(set(raw.get("baseline_audit_files") or []) | set(extra_files))
                raw["audit_checks"]["baseline_steer_audit_violations"] = len(raw["baseline_audit_files"])
            clean_dir(audit_dir, "*.json")
            raw["smoke_diagnostics"] = smoke_diag
            write_json_atomic(out_raw, raw)
            log(f"smoke_determinism baseline_repeat_all_equal={all(per_ok)} "
                f"single_vs_batch_disabled_equal={smoke_diag['single_vs_batch_disabled']['equal']} "
                f"audit_files={extra_files}", out_log)

        # ---- 2) 注入条件（逐条件串行；每条件全部 prompts 单批）----
        total_inj = len(built) * len(prompts)
        done = 0
        for ci, c in enumerate(built):
            name = c["name"]
            existing = raw["records"].get(name)
            if resuming and isinstance(existing, list) and len(existing) == len(prompts):
                raw["phase_status"][name] = f"done {len(existing)}/{len(prompts)} (resume)"
                done += len(existing)
                log(f"inject {ci + 1}/{len(built)} {name} skipped on resume", out_log)
                continue
            rows: list[dict] = []
            raw["records"][name] = rows
            raw["phase_status"][name] = "running"
            clean_dir(audit_dir, "*.json")
            write_json_atomic(spec_path, make_spec(str(table_path), c["units"], enabled=True,
                                                   audit_max_tokens=args.audit_max_tokens))
            t_c = time.time()
            outs = _gen_batch(llm, SamplingParams, prompt_ids_list, args.max_new)
            req_ids = [str(o.request_id) for o in outs]
            audits = wait_audits(audit_dir, req_ids, args.audit_wait)
            for pi, p in enumerate(prompts):
                o = outs[pi]
                tokens = [int(x) for x in o.outputs[0].token_ids]
                text = decode_tokens(tok, tokens)
                audit = audits.get(pi)
                errs = structural_check_row(audit, args.audit_max_tokens)
                flags = M2.collapse_flags(text, collapse_rx)
                rows.append({
                    "item_id": f"{name}:p{pi:02d}:r0", "condition": name, "kind": c["kind"],
                    "word": c["word"], "slot": c["slot"], "layers": c["layers"], "c_values": c["c_values"],
                    "prompt_id": p["prompt_id"], "prompt_idx": pi, "replica": 0,
                    "request_id": req_ids[pi],
                    "steer_ack": ("VLLM_SPEC_OK" if audit is not None else None),
                    "audit": audit,
                    "identity_ok": None if audit is None else audit.get("identity_ok"),
                    "inject_failures": None if audit is None else audit.get("inject_failures"),
                    "audit_units": None if audit is None else audit.get("units"),
                    "text": text, "tokens": tokens, "n_tokens": len(tokens),
                    "collapse_flags": flags, "quarantine": bool(flags),
                    "structural_ok": (len(errs) == 0), "structural_flags": errs,
                })
            gen_s = time.time() - t_c
            done += len(rows)
            raw["phase_status"][name] = f"done {len(rows)}/{len(prompts)}"
            update_audit_checks(raw)
            raw["structural_checks"] = structural_summary(raw, args.audit_max_tokens)
            col = sum(1 for x in rows if x.get("collapse_flags"))
            clamp_rows = sum(1 for x in rows if int((x.get("audit") or {}).get("clamp_hit_both") or 0) > 0)
            q_cols = [x["item_id"] for x in rows if x.get("quarantine")]
            raw["stop_checks"]["by_condition"][name] = {
                "n": len(rows), "collapse_rows": col, "collapse_rate": P3.rnd(col / len(rows), 6),
                "clamp_rows": clamp_rows, "quarantined_item_ids": q_cols,
            }
            inj_rows = [x for k, v in raw["records"].items() if k != "baseline" for x in v]
            tot_col = sum(1 for x in inj_rows if x.get("collapse_flags"))
            raw["stop_checks"]["cumulative"] = {
                "rows": len(inj_rows), "collapse_rows": tot_col,
                "collapse_rate": P3.rnd(tot_col / max(1, len(inj_rows)), 6),
            }
            write_json_atomic(out_raw, raw)
            if args.smoke_determinism and ci == 0 and rows:
                clean_dir(audit_dir, "*.json")
                outs_one = _gen_batch(llm, SamplingParams, [prompt_ids_list[0]], args.max_new)
                rid_one = str(outs_one[0].request_id)
                toks_one = [int(x) for x in outs_one[0].outputs[0].token_ids]
                aud_one_map = wait_audits(audit_dir, [rid_one], args.audit_wait)
                aud_one = aud_one_map.get(0)
                smoke_diag["injected_single_vs_batch"] = {
                    "condition": name, "prompt_idx": 0,
                    "equal_tokens": toks_one == rows[0]["tokens"],
                    "n_tokens_batch": int(rows[0]["n_tokens"]), "n_tokens_single": len(toks_one),
                    "audit": aud_one,
                    "audit_structural_ok": bool(aud_one is not None and not structural_check_row(aud_one, args.audit_max_tokens)),
                }
                raw["smoke_diagnostics"] = smoke_diag
                write_json_atomic(out_raw, raw)
                log(f"smoke_determinism injected_single_vs_batch equal_tokens={smoke_diag['injected_single_vs_batch']['equal_tokens']} "
                    f"audit_struct_ok={smoke_diag['injected_single_vs_batch']['audit_structural_ok']}", out_log)
                clean_dir(audit_dir, "*.json")
            log(f"inject {ci + 1}/{len(built)} {name} kind={c['kind']} done {len(rows)} rows in {gen_s:.1f}s "
                f"({done}/{total_inj} GEN) clamp_rows={clamp_rows} collapse={col}/{len(rows)} "
                f"audit_missing={sum(1 for x in rows if x.get('audit') is None)}", out_log)
            # 停损检查（条件级；预注册口径）
            if raw["stop_checks"]["enabled"]:
                if args.stop_on_clamp and clamp_rows > 0:
                    _stop_trigger(f"{name}: clamp_rows={clamp_rows} > 0")
                    raise StopRuleTriggered(f"{name}: clamp_rows={clamp_rows} > 0 (stop_on_clamp)")
                if condition_stop_triggered(col, len(rows), args.condition_collapse_rate):
                    _stop_trigger(f"{name}: collapse_rate {col}/{len(rows)} > {args.condition_collapse_rate}")
                    raise StopRuleTriggered(
                        f"{name}: collapse_rate {col}/{len(rows)} > {args.condition_collapse_rate} (condition threshold)")
                if cumulative_stop_triggered(tot_col, len(inj_rows), args.stop_collapse_rate, args.cumulative_min_rows):
                    _stop_trigger(f"cumulative collapse_rate {tot_col}/{len(inj_rows)}")
                    raise StopRuleTriggered(
                        f"cumulative collapse_rate {tot_col}/{len(inj_rows)} > {args.stop_collapse_rate} "
                        f"(n>={args.cumulative_min_rows})")

        # ---- 3) 归零（spec disabled）----
        write_json_atomic(spec_path, make_spec(str(table_path), [], enabled=False,
                                               audit_max_tokens=args.audit_max_tokens))
        raw["judge"]["zero_ack"] = "VLLM_SPEC_DISABLED enabled=false units=0"
        raw["phase_status"]["zero"] = "spec disabled written"
        write_json_atomic(out_raw, raw)
        log("zero spec written (enabled=false, units=0)", out_log)

        # ---- 4) 同引擎归零盲评（shuffle 固定 seed；chat 模板 enable_thinking=False）----
        all_rows = [x for v in raw["records"].values() for x in v]
        order = list(range(len(all_rows)))
        random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
        n_q = apply_quarantine_judge(all_rows)
        if n_q:
            log(f"quarantined rows excluded from judging/paired analysis: {n_q}", out_log)
        audit_snapshot = set(list_json_names(audit_dir))
        judge_new_files: set[str] = set()
        jstate = raw["judge"]
        pending = [(j, idx) for j, idx in enumerate(order)
                   if not (isinstance(all_rows[idx].get("judge"), dict) and "parse_ok" in all_rows[idx]["judge"])]
        parse_fail_count = int(jstate.get("parse_failure_count") or 0)
        parse_fail_list = list(jstate.get("parse_failures") or [])
        judge_calls = int(jstate.get("judge_calls") or 0)
        retries = int(jstate.get("retries") or 0)
        t_j = time.time()
        processed = len(order) - len(pending)
        log(f"judge start: total_rows={len(order)} pending={len(pending)} already={processed} "
            f"batch_size={args.judge_batch_size} shuffle_seed={P3.JUDGE_SHUFFLE_SEED}", out_log)
        jb = int(args.judge_batch_size)

        def _judge_prompt(rec: dict) -> str:
            pi = int(rec["prompt_idx"])
            return P3.JUDGE_TEMPLATE.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])

        for start in range(0, len(pending), jb):
            chunk = pending[start:start + jb]
            jp_list = [_judge_prompt(all_rows[idx]) for _, idx in chunk]
            ids_list = [chat_ids(tok, jp) for jp in jp_list]
            outs = _gen_batch(llm, SamplingParams, ids_list, args.judge_max_new)
            judge_calls += len(chunk)
            res: list[dict] = []
            for k, (j, idx) in enumerate(chunk):
                o = outs[k]
                tokens = [int(x) for x in o.outputs[0].token_ids]
                text = decode_tokens(tok, tokens)
                sc = P3.parse_scores_strict(text)
                res.append({
                    "j": j, "idx": idx, "jp": jp_list[k],
                    "attempts": [{"attempt": 1, "raw_text": text, "n_tokens": len(tokens), "audit": None}],
                    "scores": sc,
                })
            # 严格解析失败重试 1 次（一批）
            fail = [r for r in res if r["scores"] is None]
            if fail:
                retry_ids = [chat_ids(tok, r["jp"]) for r in fail]
                outs2 = _gen_batch(llm, SamplingParams, retry_ids, args.judge_max_new)
                judge_calls += len(fail)
                retries += len(fail)
                for k, r in enumerate(fail):
                    o = outs2[k]
                    tokens = [int(x) for x in o.outputs[0].token_ids]
                    text = decode_tokens(tok, tokens)
                    sc = P3.parse_scores_strict(text)
                    r["attempts"].append({"attempt": 2, "raw_text": text, "n_tokens": len(tokens), "audit": None})
                    r["scores"] = sc
            for r in res:
                rec = all_rows[r["idx"]]
                ok = r["scores"] is not None
                rec["judge"] = {"judge_idx": r["j"], "scores": r["scores"], "parse_ok": ok,
                                "attempts": len(r["attempts"]), "attempts_raw": r["attempts"]}
                if not ok:
                    parse_fail_count += 1
                    if len(parse_fail_list) < 100:
                        parse_fail_list.append(rec["item_id"])
            processed += len(chunk)
            new_files = set(list_json_names(audit_dir)) - audit_snapshot
            judge_new_files |= new_files
            jstate.update({
                "judge_calls": judge_calls, "retries": retries,
                "parse_failure_count": parse_fail_count, "parse_failures": parse_fail_list,
                "parse_failure_rate": P3.rnd(parse_fail_count / len(order), 6) if order else None,
                "judge_steer_audit_violations": len(judge_new_files),
                "judge_new_audit_files": sorted(judge_new_files),
            })
            raw["audit_checks"]["judge_steer_audit_violations"] = len(judge_new_files)
            raw["phase_status"]["judge_all"] = f"running {processed}/{len(order)}"
            write_json_atomic(out_raw, raw)
            log(f"judge {processed}/{len(order)} calls={judge_calls} retries={retries} "
                f"parse_fail={parse_fail_count} new_audit_files={len(judge_new_files)} "
                f"({(time.time() - t_j) / max(1, judge_calls):.2f}s/call avg)", out_log)

        # ---- 5) baseline 复评（judge 一致性诊断，不改判据）----
        repeat_targets = int(jstate.get("repeat_targets") or 0)
        rep_scores = jstate.get("repeat_scores") or {}
        jstate["repeat_scores"] = rep_scores
        rep_fail = int(jstate.get("repeat_parse_failure") or 0)
        t_r = time.time()
        for pi in range(repeat_targets):
            rec = next(x for x in raw["records"]["baseline"] if x["prompt_idx"] == pi and x["replica"] == 0)
            if rec["item_id"] in rep_scores:
                continue
            if is_quarantined_row(rec):
                rep_scores[rec["item_id"]] = None
                jstate["repeat_done"] = len(rep_scores)
                write_json_atomic(out_raw, raw)
                continue
            jp = _judge_prompt(rec)
            ids = chat_ids(tok, jp)
            outs = _gen_batch(llm, SamplingParams, [ids], args.judge_max_new)
            judge_calls += 1
            o = outs[0]
            tokens = [int(x) for x in o.outputs[0].token_ids]
            text = decode_tokens(tok, tokens)
            sc = P3.parse_scores_strict(text)
            if sc is None:
                rep_fail += 1
            rep_scores[rec["item_id"]] = sc
            new_files = set(list_json_names(audit_dir)) - audit_snapshot
            judge_new_files |= new_files
            jstate["repeat_done"] = len(rep_scores)
            jstate["repeat_parse_failure"] = rep_fail
            jstate["judge_calls"] = judge_calls
            jstate["judge_steer_audit_violations"] = len(judge_new_files)
            jstate["judge_new_audit_files"] = sorted(judge_new_files)
            raw["audit_checks"]["judge_steer_audit_violations"] = len(judge_new_files)
            write_json_atomic(out_raw, raw)
        raw["phase_status"]["judge_repeat"] = f"done {len(rep_scores)}/{repeat_targets}"
        raw["phase_status"]["judge_all"] = "done"
        jstate["repeat_done"] = len(rep_scores)
        jstate["repeat_parse_failure"] = rep_fail

        # ---- 6) 汇总收尾 ----
        update_audit_checks(raw)
        raw["structural_checks"] = structural_summary(raw, args.audit_max_tokens)
        raw["judge"]["judge_calls"] = judge_calls
        raw["judge"]["retries"] = retries
        raw["judge"]["parse_failure_count"] = parse_fail_count
        raw["judge"]["parse_failures"] = parse_fail_list
        raw["judge"]["parse_failure_rate"] = P3.rnd(parse_fail_count / len(order), 6) if order else None
        raw["judge"]["judge_steer_audit_violations"] = len(judge_new_files)
        raw["judge"]["judge_new_audit_files"] = sorted(judge_new_files)
        raw["audit_checks"]["judge_steer_audit_violations"] = len(judge_new_files)
        raw["judge"]["zero_ok"] = bool(
            int(raw["audit_checks"].get("baseline_steer_audit_violations", 0)) == 0 and not judge_new_files
        )
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        raw["status"] = "complete"
        raw["error"] = None
        write_json_atomic(out_raw, raw)
        allv = [x for k, v in raw["records"].items() if k != "baseline" for x in v]
        hard = {
            "zero_ok": bool(raw["judge"]["zero_ok"]),
            "inject_failures_zero": int(raw["audit_checks"]["injected_inject_failures_sum"]) == 0,
            "audit_missing_zero": int(raw["audit_checks"]["injected_audit_missing_count"]) == 0,
            "all_identity_ok": int(raw["audit_checks"]["injected_identity_ok_count"]) == int(raw["audit_checks"]["injected_total"]),
            "baseline_steer_audit_zero": int(raw["audit_checks"]["baseline_steer_audit_violations"]) == 0,
            "parse_failure_rate_lt_0.05": (parse_fail_count / len(order) if order else 1.0) < 0.05,
            "judge_no_steer_audit": len(judge_new_files) == 0,
            "rows_structural_all_ok": allv and raw["structural_checks"]["rows_structural_ok"] == len(allv),
        }
        raw["hard_checks_local"] = hard
        write_json_atomic(out_raw, raw)
        log(f"all done status=complete elapsed={raw['elapsed_s']}s judge_calls={judge_calls} retries={retries} "
            f"parse_fail={parse_fail_count}/{len(order)} injected={len(allv)} "
            f"identity_ok={raw['audit_checks']['injected_identity_ok_count']}/{len(allv)} "
            f"clamp_rows={raw['structural_checks']['rows_clamp_hit_both_gt0']} "
            f"struct_fail={raw['structural_checks']['rows_structural_fail']} zero_ok={raw['judge']['zero_ok']} "
            f"hard_all={all(hard.values())}", out_log)
        return 0
    except StopRuleTriggered as exc:
        err(f"STOP RULE TRIGGERED: {exc}", out_log)
        log(f"batch stopped_by_stop_rule elapsed={raw.get('elapsed_s')}s", out_log)
        return 2
    except BaseException as exc:  # noqa: BLE001
        raw["status"] = "error"
        raw["error"] = repr(exc)
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        write_json_atomic(out_raw, raw)
        err(f"run failed: {type(exc).__name__}: {exc}", out_log)
        raise


def parse_args() -> argparse.Namespace:
    """CLI 参数。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["stage1", "stage2", "smoke"], required=True)
    ap.add_argument("--tag", default="")
    ap.add_argument("--conditions", default="")
    ap.add_argument("--prereg", default=DEFAULT_PREREG)
    ap.add_argument("--prompts-file", default="")
    ap.add_argument("--table", default="")
    ap.add_argument("--calib", default="")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--tokenizer", default=str(ROOT / "data" / "models" / "tokenizer_qwen36"))
    ap.add_argument("--max-new", type=int, default=256)
    ap.add_argument("--judge-max-new", type=int, default=128)
    ap.add_argument("--r-base", type=int, default=1)
    ap.add_argument("--judge-repeat", type=int, default=10)
    ap.add_argument("--judge-batch-size", type=int, default=128)
    ap.add_argument("--audit-max-tokens", type=int, default=1024)
    ap.add_argument("--audit-wait", type=float, default=60.0)
    ap.add_argument("--stop-on-clamp", action="store_true", default=True)
    ap.add_argument("--no-stop-on-clamp", dest="stop_on_clamp", action="store_false")
    ap.add_argument("--stop-collapse-rate", type=float, default=0.05,
                    help="baseline / cumulative collapse rate 停损阈值（v3 默认 5%）")
    ap.add_argument("--condition-collapse-rate", type=float, default=0.10,
                    help="单条件 collapse rate 停损阈值（v3 默认 10%%；v4 传 0 关闭，由隔离+缺失容忍判 valid）")
    ap.add_argument("--cumulative-min-rows", type=int, default=120,
                    help="累计崩坏率停损生效前的最小累计注入行数（v4 默认 120）")
    ap.add_argument("--collapse-regex", default=r"thinking process|Here's a thinking|Let me think|Analyze User|I need to")
    ap.add_argument("--limit-prompts", type=int, default=0)
    ap.add_argument("--limit-conditions", type=int, default=0)
    ap.add_argument("--only-condition-names", default="")
    ap.add_argument("--tp", type=int, default=2)
    ap.add_argument("--gpu-util", type=float, default=0.90)
    ap.add_argument("--kv-dtype", default="nvfp4")
    ap.add_argument("--work", default="")
    ap.add_argument("--out-raw", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--smoke-determinism", action="store_true",
                    help="仅 stage=smoke：补做 baseline 整批复跑/单发 vs 批内/注入单发诊断（不入正式统计）")
    return ap.parse_args()


if __name__ == "__main__":
    sys.exit(run(parse_args()))
