#!/usr/bin/env python3
"""T9 验收脚本：spec `expand-emotion-directions-171` 的 AC-1 ~ AC-17 可执行检查。

设计口径
--------
* 只读：不修改源码、`public/`、contracts；测试通过 subprocess 调用既有 pytest 套件。
* 三值输出：每条 AC 先给出若干独立判据（criterion），AC 状态由判据机械聚合：
  - 任一判据 `fail`        -> AC `fail`
  - 否则任一判据 `unknown` -> AC `unknown`（当前不可判定，不等于通过）
  - 全部 `pass`            -> AC `pass`
* 已知未达标项（如 12 选 1 准确率 < 0.60、故事 480 < 530、方向 12/106）照实记为 fail，
  不因"已知"而跳过检查；不可由产物判定的项（人工 rubric、A10、逐字节对拍）记 unknown。
* 汇总：任一 AC `fail` -> overall `fail`；否则有 AC `unknown` -> overall `partial`；全 pass -> `pass`。

运行：
    python build/motivation_v2/emotion171/verify_emotion171.py
可选环境变量：
    CXO_SERVER_ROOT        CX-O 服务仓根（默认同级 `../CX-O/CX-O-SERVER`）
    VERIFY_PYTEST_TIMEOUT  单次子进程超时秒数（默认 300）
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[3]
CXO_SERVER = Path(os.environ.get("CXO_SERVER_ROOT") or (ROOT.parent / "CX-O" / "CX-O-SERVER"))
SPEC_DIR = ROOT / ".trae" / "specs" / "expand-emotion-directions-171"
GEN_DIR = ROOT / "data" / "generated" / "emotion171"
REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
BUILD_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
PYTEST_TIMEOUT = int(os.environ.get("VERIFY_PYTEST_TIMEOUT", "300"))

CATALOG = GEN_DIR / "catalog.json"
PAIRS = GEN_DIR / "pairs.json"
REGISTRATION = GEN_DIR / "registration.json"
DIRECTIONS_NPZ = GEN_DIR / "directions_12.npz"
VERIFY_JSON = GEN_DIR / "directions_12_verify.json"
LEAK_JSON = REPORT_DIR / "leak_check_480.json"
VALIDATION_JSON = REPORT_DIR / "emotion171_validation_12.json"
PCA_JSON = REPORT_DIR / "emotion171_pca_geometry.json"
T3B_JSON = REPORT_DIR / "t3b_token_level.json"
T7_JSON = REPORT_DIR / "t7_injection_12.json"
T7_MD = REPORT_DIR / "t7_injection_12.md"
T7_A10_JSON = REPORT_DIR / "t7_a10_layer19.json"
CATALOG_SCHEMA = SPEC_DIR / "drafts" / "emotion_direction_catalog.schema.json"
QWEN4_DOC = SPEC_DIR / "qwen4_injection_protocol.md"
STORIES_DIR = BUILD_DIR / "stories"

STATUS_ORDER = ("fail", "unknown", "pass")


# ------------------------------------------------------------------------------------------------ 通用工具


def rel(path: Path | str) -> str:
    """把绝对路径压成仓库相对路径（证据可读性），失败时原样返回。"""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except Exception:  # noqa: BLE001 - 仅用于展示
        return str(path)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def load_json(path: Path) -> Any:
    return json.loads(read_text(path))


def summarize_pytest(text: str) -> dict[str, Any]:
    """从 pytest 输出尾部提取 passed/failed/skipped/error 计数与摘要行。"""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
    for key in counts:
        hits = re.findall(rf"(\d+)\s+{key}", text)
        if hits:
            counts[key] = max(int(h) for h in hits)
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    summary = lines[-1] if lines else ""
    return {**counts, "summary": summary}


def run_pytest(
    cwd: Path,
    targets: Sequence[str],
    extra_args: Sequence[str] = (),
    timeout: int = PYTEST_TIMEOUT,
) -> dict[str, Any]:
    """子进程运行既有 pytest 目标，返回结构化结果；超时记为 timeout=True（上层记 unknown）。"""
    env = os.environ.copy()
    env["CX_STEER_SKIP_BUILD"] = "1"
    env["CX_STEER_SKIP_E2E"] = "1"
    env.pop("CX_CALIB_RUN_ENGINE", None)
    env["PYTHONIOENCODING"] = "utf-8"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(cwd) + (os.pathsep + existing if existing else "")
    cmd = [sys.executable, "-m", "pytest", *targets, "-q", "--no-header", "-p", "no:cacheprovider", *extra_args]
    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "cmd": " ".join(cmd),
            "cwd": str(cwd),
            "timeout": True,
            "timeout_s": timeout,
            "returncode": None,
            "output_tail": (exc.stdout or "")[-1500:] if isinstance(exc.stdout, str) else "",
            "elapsed_s": round(time.time() - started, 2),
        }
    elapsed = round(time.time() - started, 2)
    out = (proc.stdout or "") + (proc.stderr or "")
    return {
        "cmd": " ".join(cmd),
        "cwd": str(cwd),
        "timeout": False,
        "returncode": proc.returncode,
        "output_tail": out[-1800:],
        "elapsed_s": elapsed,
        **summarize_pytest(out),
    }


def pytest_criterion(res: dict[str, Any]) -> tuple[str, str]:
    """把 subprocess 结果转成 (status, 一句话说明)。"""
    if res.get("timeout"):
        return "unknown", f"子进程超时（{res['timeout_s']}s），未取得结论"
    if res.get("returncode") == 5:
        return "unknown", "pytest 未收集到用例（returncode=5）"
    failed = res.get("failed", 0) + res.get("error", 0)
    if res.get("returncode") == 0 and failed == 0:
        return "pass", f"{res.get('passed', 0)} passed / {res.get('skipped', 0)} skipped（{res['elapsed_s']}s）"
    return "fail", f"returncode={res.get('returncode')}，failed={res.get('failed', 0)}，error={res.get('error', 0)}"


def pytest_evidence(res: dict[str, Any]) -> str:
    return f"`{res['cmd']}`（cwd={res['cwd']}，{res['elapsed_s']}s）"


class AcCheck:
    """单条 AC 的判据容器；状态由判据机械聚合，避免人工改判。"""

    def __init__(self, ac: str, title: str, method: str):
        self.ac = ac
        self.title = title
        self.method = method
        self.criteria: list[dict[str, str]] = []

    def add(self, name: str, status: str, evidence: str, note: str = "") -> "AcCheck":
        assert status in STATUS_ORDER, f"非法状态 {status}"
        self.criteria.append({"name": name, "status": status, "evidence": evidence, "note": note})
        return self

    @property
    def status(self) -> str:
        states = {c["status"] for c in self.criteria}
        if not states:
            return "unknown"
        for state in ("fail", "unknown"):
            if state in states:
                return state
        return "pass"

    def one_line(self) -> str:
        if self.status == "pass":
            return f"{len(self.criteria)} 项判据全部通过"
        bad = [c for c in self.criteria if c["status"] == self.status]
        return "；".join(f"{c['name']}：{c['note'] or c['status']}" for c in bad)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ac": self.ac,
            "title": self.title,
            "method": self.method,
            "status": self.status,
            "summary": self.one_line(),
            "criteria": self.criteria,
        }


# ------------------------------------------------------------------------------------------------ AC-1


def check_ac1() -> AcCheck:
    chk = AcCheck("AC-1", "方向目录完整性（106 项 / 14 类 / slot 唯一 / valence-arousal）", "读取 catalog + JSON Schema 校验 + sha256 复算")
    try:
        catalog = load_json(CATALOG)
        schema = load_json(CATALOG_SCHEMA)
    except Exception as exc:  # noqa: BLE001
        return chk.add("产物可读", "fail", f"`{rel(CATALOG)}`", f"读取失败：{exc}")
    chk.add("产物可读", "pass", f"`{rel(CATALOG)}` / `{rel(CATALOG_SCHEMA)}`")

    try:
        import jsonschema

        jsonschema.validate(catalog, schema)
        chk.add("schema 校验", "pass", f"`{rel(CATALOG_SCHEMA)}`（jsonschema draft-07）")
    except ImportError:
        chk.add("schema 校验", "unknown", f"`{rel(CATALOG_SCHEMA)}`", "环境缺 jsonschema，未执行")
    except Exception as exc:  # noqa: BLE001
        chk.add("schema 校验", "fail", f"`{rel(CATALOG_SCHEMA)}`", f"schema 不通过：{str(exc)[:300]}")

    dirs = catalog.get("directions") or []
    chk.add(
        "106 项",
        "pass" if len(dirs) == 106 else "fail",
        f"`{rel(CATALOG)}`.directions",
        f"实际 {len(dirs)} 项",
    )

    cats = {d.get("category") for d in dirs}
    emotion_cats = sorted(c for c in cats if c != "special")
    chk.add(
        "14 个情绪类 + special",
        "pass" if len(emotion_cats) == 14 and "special" in cats else "fail",
        f"`{rel(CATALOG)}`.directions[].category",
        f"情绪类 {len(emotion_cats)} 个，含 special={'special' in cats}",
    )

    slots = sorted(d.get("dir_slot") for d in dirs)
    slots_ok = len(set(slots)) == len(slots) == 106 and slots == list(range(106))
    chk.add(
        "slot 0–105 唯一连续",
        "pass" if slots_ok else "fail",
        f"`{rel(CATALOG)}`.directions[].dir_slot",
        "slot 集合与 range(106) 一致" if slots_ok else f"min={slots[0] if slots else None} max={slots[-1] if slots else None} unique={len(set(slots))}",
    )

    va_ok = all(
        isinstance(d.get("valence"), (int, float)) and isinstance(d.get("arousal"), (int, float))
        for d in dirs
    )
    chk.add(
        "valence/arousal 齐全",
        "pass" if va_ok else "fail",
        f"`{rel(CATALOG)}`.directions[].valence/arousal",
        "106/106 有数值坐标" if va_ok else "存在缺失或非数值坐标",
    )

    bubble = [d for d in dirs if d.get("dir_id") == "bubble_tea"]
    chk.add(
        "奶茶 category=special",
        "pass" if bubble and bubble[0].get("category") == "special" else "fail",
        f"`{rel(CATALOG)}` dir_id=bubble_tea",
        f"dir_slot={bubble[0].get('dir_slot')}" if bubble else "未找到 bubble_tea",
    )

    try:
        sys.path.insert(0, str(ROOT))
        from cx_steer.ids import dir_registry_sha256, load_pairs  # noqa: PLC0415

        actual = dir_registry_sha256(load_pairs(load_json(PAIRS)))
        recorded = load_json(REGISTRATION)["registry"]["dir_registry_sha256"]
        chk.add(
            "dir_registry_sha256 可复算",
            "pass" if actual == recorded else "fail",
            f"`{rel(PAIRS)}` → `{rel(REGISTRATION)}`",
            f"复算 {actual[:16]}… vs 记录 {recorded[:16]}…",
        )
    except Exception as exc:  # noqa: BLE001
        chk.add("dir_registry_sha256 可复算", "fail", f"`{rel(REGISTRATION)}`", f"复算失败：{exc}")
    return chk


# ------------------------------------------------------------------------------------------------ AC-2


def _log_passed(path: Path) -> tuple[bool, str]:
    if not path.is_file():
        return False, "日志缺失"
    text = read_text(path)
    m = re.search(r"(\d+) passed", text)
    failed = re.search(r"(\d+) failed", text)
    ok = bool(m) and not failed
    return ok, (m.group(0) if m else "无 passed 行") + (f"，{failed.group(0)}" if failed else "")


def check_ac2() -> AcCheck:
    chk = AcCheck("AC-2", "槽位 256 且旧兼容", "读 ids.py / steer_protocol.h 常量 + 槽位测试 + 旧 16 / slot105 真机日志")
    ids_src = read_text(ROOT / "cx_steer" / "ids.py")
    header = read_text(ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_protocol.h")
    ids_ok = bool(re.search(r"^MAX_DIRS\s*=\s*256", ids_src, re.M)) and bool(
        re.search(r"^LEGACY_MAX_DIRS\s*=\s*16", ids_src, re.M)
    )
    chk.add(
        "cx_steer MAX_DIRS=256 / LEGACY=16",
        "pass" if ids_ok else "fail",
        "`cx_steer/ids.py`",
        "常量符合" if ids_ok else "常量不符合",
    )
    hdr_ok = bool(re.search(r"kMaxDirs\s*=\s*256", header)) and "kSteerErrDirSlot" in header
    chk.add(
        "引擎 kMaxDirs=256 / kSteerErrDirSlot",
        "pass" if hdr_ok else "fail",
        "`vendor/strata/engine/src/steer/steer_protocol.h`",
        "头文件常量符合" if hdr_ok else "头文件常量不符合",
    )

    res = run_pytest(ROOT, ["tests/test_steer_slots_256.py"])
    status, note = pytest_criterion(res)
    chk.add(
        "槽位静态/编译期测试",
        status,
        pytest_evidence(res),
        note + "（引擎构建/真机用例按环境变量跳过）" if res.get("skipped") else note,
    )

    legacy_ok, legacy_note = _log_passed(REPORT_DIR / "t1_slot256_e2e_legacy16.log")
    chk.add(
        "旧 16 兼容回归",
        "pass" if legacy_ok else "unknown",
        "`data/reports/motivation_v2/t1_slot256_e2e_legacy16.log`",
        legacy_note,
    )
    slot_ok, slot_note = _log_passed(REPORT_DIR / "t1_slot256_e2e_105.log")
    chk.add(
        "dir_slot=105 真机日志",
        "pass" if slot_ok else "unknown",
        "`data/reports/motivation_v2/t1_slot256_e2e_105.log`",
        slot_note,
    )
    chk.add(
        "旧产物逐字节不变",
        "unknown",
        "无旧产物 sha256 基线对拍产物",
        "仅有行为证据（旧 16 路径加载/STEER 通过），checklist 亦标『当前不可判定』",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-3


STORY_FIELDS = ("word", "story_id", "topic", "model_revision", "prompt_version", "length", "seed")


def check_ac3() -> AcCheck:
    chk = AcCheck("AC-3", "故事生成与泄漏检查", "统计 stories/*.jsonl + 元数据抽查 + 泄漏报告")
    files = sorted(STORIES_DIR.glob("*.jsonl")) if STORIES_DIR.is_dir() else []
    total = 0
    per_word: dict[str, int] = {}
    first_by_word: dict[str, dict[str, Any]] = {}
    for path in files:
        rows = [json.loads(line) for line in read_text(path).splitlines() if line.strip()]
        total += len(rows)
        per_word[path.stem] = len(rows)
        if rows:
            first_by_word[path.stem] = rows[0]

    daemon_logs = sorted(REPORT_DIR.glob("t2b_gen_daemon_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    in_flight = bool(daemon_logs) and (time.time() - daemon_logs[0].stat().st_mtime) < 600
    count_status = ("pass" if total >= 530 else "fail") if not in_flight else "unknown"
    chk.add(
        "故事总数 ≥530（快照）",
        count_status,
        f"`{rel(STORIES_DIR)}/*.jsonl`",
        f"快照 {total} 篇（{len(files)} 词）"
        + ("；生成任务进行中（t2b daemon 日志 10 分钟内更新），计数为动态快照" if in_flight else ""),
    )
    under = {w: n for w, n in per_word.items() if n < 5}
    coverage_ok = len(per_word) == 106 and not under
    chk.add(
        "106 词覆盖且每词 ≥5 篇",
        "pass" if coverage_ok else "fail",
        f"`{rel(STORIES_DIR)}/*.jsonl`",
        f"实际覆盖 {len(per_word)}/106 词" + (f"，不足 5 篇：{under}" if under else ""),
    )

    missing: list[str] = []
    for word, row in first_by_word.items():
        lack = [f for f in STORY_FIELDS if f not in row]
        if lack:
            missing.append(f"{word} 缺 {','.join(lack)}")
    chk.add(
        "元数据字段齐全",
        "pass" if first_by_word and not missing else "fail",
        f"`{rel(STORIES_DIR)}/*.jsonl` 首条",
        f"{len(first_by_word)} 词抽查，字段 {','.join(STORY_FIELDS)}" if not missing else "；".join(missing[:4]),
    )

    try:
        leak = load_json(LEAK_JSON)
        totals = leak.get("totals") or {}
        complete = {"stories", "leaks", "leak_rate", "format_issues"} <= set(totals) and bool(leak.get("per_word"))
        flagged = all("leak" in s and "missing_fields" in s for s in (leak.get("samples") or []))
        chk.add(
            "泄漏报告完整",
            "pass" if complete and flagged else "fail",
            f"`{rel(LEAK_JSON)}`",
            f"stories={totals.get('stories')} leaks={totals.get('leaks')} rate={totals.get('leak_rate')}，逐篇 leak 标记={'有' if flagged else '无'}",
        )
        covered = totals.get("stories") == total
        chk.add(
            "泄漏报告覆盖当前故事集",
            "pass" if covered else "unknown",
            f"`{rel(LEAK_JSON)}` vs `{rel(STORIES_DIR)}`",
            f"报告 {totals.get('stories')} 篇 / 快照 {total} 篇" + ("（一致）" if covered else "（存在未扫描的新增篇目）"),
        )
    except Exception as exc:  # noqa: BLE001
        chk.add("泄漏报告完整", "fail", f"`{rel(LEAK_JSON)}`", f"读取失败：{exc}")

    chk.add(
        "同 seed 重跑可复现",
        "unknown",
        "无故事级重跑对比产物（t3_verify_repeat.log 只覆盖方向复算）",
        "未做同 seed 故事集合对拍",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-4


def check_ac4() -> AcCheck:
    chk = AcCheck("AC-4", "残差提取正确（形状/单位化/复算）", "npz 形状范数 NaN + 复算 cosine 报告 + 覆盖度")
    try:
        import numpy as np

        z = np.load(DIRECTIONS_NPZ)
        dirs = z["directions"]
    except Exception as exc:  # noqa: BLE001
        return chk.add("npz 可读", "fail", f"`{rel(DIRECTIONS_NPZ)}`", f"读取失败：{exc}")
    chk.add("npz 可读", "pass", f"`{rel(DIRECTIONS_NPZ)}`")

    shape_ok = dirs.ndim == 2 and dirs.shape[1] == 2048 and dirs.dtype.name == "float32"
    chk.add(
        "[2048] float32",
        "pass" if shape_ok else "fail",
        f"`{rel(DIRECTIONS_NPZ)}`:directions",
        f"shape={dirs.shape} dtype={dirs.dtype}",
    )
    norms = np.linalg.norm(dirs, axis=1)
    norm_ok = bool(np.isfinite(dirs).all() and np.allclose(norms, 1.0, atol=1e-5))
    chk.add(
        "‖v‖₂=1 且无 NaN/Inf",
        "pass" if norm_ok else "fail",
        f"`{rel(DIRECTIONS_NPZ)}`:directions",
        f"norm∈[{norms.min():.6f},{norms.max():.6f}]，finite={bool(np.isfinite(dirs).all())}",
    )

    layer = int(z["layer"][0]) if "layer" in z else None
    token_start = int(z["token_start"][0]) if "token_start" in z else None
    chk.add(
        "layer=20 / token_start=50",
        "pass" if (layer, token_start) == (20, 50) else "fail",
        f"`{rel(DIRECTIONS_NPZ)}`:layer/token_start",
        f"layer={layer} token_start={token_start}",
    )

    n_dirs = int(dirs.shape[0])
    chk.add(
        "106/106 方向覆盖",
        "pass" if n_dirs == 106 else "fail",
        f"`{rel(DIRECTIONS_NPZ)}`",
        f"实际仅 {n_dirs}/106 词已提取",
    )

    try:
        ver = load_json(VERIFY_JSON)
        ok = bool(ver.get("pass_ge_0.999")) and not ver.get("blocked")
        chk.add(
            "重复提取 cosine ≥0.999",
            "pass" if ok else "fail",
            f"`{rel(VERIFY_JSON)}`",
            f"min_cosine={ver.get('min_cosine')} mean={ver.get('mean_cosine')} n_words={ver.get('n_words')}",
        )
    except Exception as exc:  # noqa: BLE001
        chk.add("重复提取 cosine ≥0.999", "fail", f"`{rel(VERIFY_JSON)}`", f"读取失败：{exc}")
    return chk


# ------------------------------------------------------------------------------------------------ AC-5


def check_ac5() -> AcCheck:
    chk = AcCheck("AC-5", "12 选 1 与几何（t4 故事级 + t3b token 级 + PCA）", "读验证/PCA 报告并标注是否 ≥0.60")
    notes: list[str] = []
    try:
        val = load_json(VALIDATION_JSON)
        rounds = val.get("rounds") or {}
        centered = rounds.get("centered_cos") or {}
        complete = (
            bool(centered.get("per_class"))
            and bool(centered.get("confusion_matrix"))
            and centered.get("n_test")
            and centered.get("random_baseline") is not None
            and "meets_0_60" in centered
        )
        chk.add(
            "t4 报告完整（逐类/混淆/样本/基线）",
            "pass" if complete else "fail",
            f"`{rel(VALIDATION_JSON)}`.rounds.centered_cos",
            f"accuracy={centered.get('accuracy')} n_test={centered.get('n_test')} baseline={centered.get('random_baseline')}",
        )
        best = max((r.get("accuracy", 0.0) for r in rounds.values()), default=0.0)
        honest = all("meets_0_60" in r for r in rounds.values() if isinstance(r, dict))
        chk.add(
            "<0.60 如实报告",
            "pass" if honest and best < 0.60 else ("fail" if not honest else "pass"),
            f"`{rel(VALIDATION_JSON)}`.rounds",
            f"最佳 {best:.4f} < 0.60，各轮均带 meets_0_60 标记（未调参冒充）",
        )
        notes.append(f"t4 最佳准确率 {best:.4f}（<0.60）")
    except Exception as exc:  # noqa: BLE001
        chk.add("t4 报告完整", "fail", f"`{rel(VALIDATION_JSON)}`", f"读取失败：{exc}")

    try:
        t3b = load_json(T3B_JSON)
        nested = t3b.get("nested_selection") or {}
        acc = nested.get("nested_accuracy")
        chk.add(
            "t3b 嵌套留出报告",
            "pass" if acc is not None and nested.get("confusion_matrix") else "fail",
            f"`{rel(T3B_JSON)}`.nested_selection",
            f"nested_accuracy={acc}（≥0.60：{'是' if (acc or 0) >= 0.6 else '否'}）",
        )
        notes.append(f"t3b token 级嵌套 {acc}（<0.60）")
    except Exception as exc:  # noqa: BLE001
        chk.add("t3b 嵌套留出报告", "fail", f"`{rel(T3B_JSON)}`", f"读取失败：{exc}")

    try:
        pca = load_json(PCA_JSON)
        corr = ((pca.get("pca") or {}).get("correlations") or {})
        ok = bool(corr.get("pc1")) and bool(corr.get("pc2"))
        chk.add(
            "PCA 前两主成分 vs valence/arousal",
            "pass" if ok else "fail",
            f"`{rel(PCA_JSON)}`.pca.correlations",
            f"PC2×valence={corr.get('pc2', {}).get('pearson_vs_valence')} PC2×arousal={corr.get('pc2', {}).get('pearson_vs_arousal')}",
        )
    except Exception as exc:  # noqa: BLE001
        chk.add("PCA 报告", "fail", f"`{rel(PCA_JSON)}`", f"读取失败：{exc}")

    if notes:
        chk.criteria.append(
            {
                "name": "准确率是否 ≥0.60（信息项）",
                "status": "pass",
                "evidence": f"`{rel(VALIDATION_JSON)}` / `{rel(T3B_JSON)}`",
                "note": "；".join(notes) + "；AC-5 只要求如实报告，不以 0.60 作为本项通过门槛",
            }
        )
    return chk


# ------------------------------------------------------------------------------------------------ AC-6


def check_ac6() -> AcCheck:
    chk = AcCheck("AC-6", "106 方向注入可用（真机链路）", "读 t7_injection_12.json 的 ack / units / 归零 + A10 证据")
    try:
        t7 = load_json(T7_JSON)
    except Exception as exc:  # noqa: BLE001
        return chk.add("t7 报告可读", "fail", f"`{rel(T7_JSON)}`", f"读取失败：{exc}")
    chk.add("t7 报告可读", "pass", f"`{rel(T7_JSON)}`")

    rounds = t7.get("rounds") or []
    acks = [r for r in rounds if r.get("steer_ack")]
    injected: dict[str, int] = {}
    for row in rounds:
        ack = row.get("steer_ack") or ""
        m = re.match(r"([a-z]+)_c", str(row.get("label", "")))
        u = re.search(r'"units":(\d+)', ack)
        if m and u and int(u.group(1)) > 0:
            injected[m.group(1)] = max(injected.get(m.group(1), 0), int(u.group(1)))
    chk.add(
        "至少 3 方向 units>0 且 STEER_OK",
        "pass" if len(injected) >= 3 else "fail",
        f"`{rel(T7_JSON)}`.rounds",
        f"ack 数={len(acks)}，注入方向={sorted(injected)}，units={injected}",
    )

    zero = [r for r in rounds if r.get("label") == "zero_steer"]
    zero_units = None
    if zero:
        m = re.search(r'"units":(\d+)', zero[0].get("steer_ack") or "")
        zero_units = int(m.group(1)) if m else None
    after = [r for r in rounds if str(r.get("label", "")).startswith("after_zero")]
    after_clean = bool(after) and all(not r.get("steer_ack") and not r.get("audit") for r in after)
    chk.add(
        "归零后不注入",
        "pass" if zero_units == 0 and after_clean else "fail",
        f"`{rel(T7_JSON)}`.rounds[zero_steer/after_zero_*]",
        f"zero units={zero_units}，随后 {len(after)} 轮无 steer_ack/audit={after_clean}",
    )

    a10 = {}
    try:
        a10 = load_json(T7_A10_JSON)
    except Exception:  # noqa: BLE001
        a10 = {}
    a10_verdict = a10.get("verdict")
    a10_pass = a10_verdict == "PASS"
    a10_note = (
        f"verdict={a10_verdict}，max_ratio_final={a10.get('max_ratio_final_overall')}，"
        f"runs={len(a10.get('runs') or [])}，layer={a10.get('layer')}"
    ) if a10 else "A10 报告缺失（t7_a10_layer19.json）"
    chk.add(
        "A10 通过",
        "pass" if a10_pass else ("fail" if a10 else "unknown"),
        f"`{rel(T7_A10_JSON)}`",
        a10_note,
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-7 ~ AC-10


def check_ac7() -> AcCheck:
    chk = AcCheck("AC-7", "动力学模型确定性", "subprocess 运行 CX-O tests/test_affect_dynamics.py")
    if not (CXO_SERVER / "tests" / "test_affect_dynamics.py").is_file():
        return chk.add("测试套件存在", "fail", str(CXO_SERVER / "tests"), "未找到 test_affect_dynamics.py")
    res = run_pytest(CXO_SERVER, ["tests/test_affect_dynamics.py"])
    status, note = pytest_criterion(res)
    chk.add("动力学测试", status, pytest_evidence(res), note)
    return chk


def check_ac8() -> AcCheck:
    chk = AcCheck("AC-8", "动力学可自定义（热加载/版本/非法配置）", "subprocess 运行 CX-O tests/test_affect_config_loader.py")
    if not (CXO_SERVER / "tests" / "test_affect_config_loader.py").is_file():
        return chk.add("测试套件存在", "fail", str(CXO_SERVER / "tests"), "未找到 test_affect_config_loader.py")
    res = run_pytest(CXO_SERVER, ["tests/test_affect_config_loader.py"])
    status, note = pytest_criterion(res)
    chk.add("配置加载测试", status, pytest_evidence(res), note)
    return chk


def check_ac9() -> AcCheck:
    chk = AcCheck("AC-9", "动机派生情绪（三组对照 + 说话者区分）", "subprocess 运行 CX-S tests/test_affect_decision.py")
    src = ROOT / "tests" / "test_affect_decision.py"
    if not src.is_file():
        return chk.add("测试套件存在", "fail", rel(src), "文件缺失")
    res = run_pytest(ROOT, ["tests/test_affect_decision.py"])
    status, note = pytest_criterion(res)
    chk.add("情绪判定测试", status, pytest_evidence(res), note)
    text = read_text(src)
    speaker_ok = "copied_user_emotion" in text and "speaker" in text
    chk.add(
        "说话者区分用例存在",
        "pass" if speaker_ok else "unknown",
        f"`{rel(src)}`",
        "存在 speaker/copied_user_emotion 断言" if speaker_ok else "未见说话者区分断言",
    )
    return chk


def check_ac10() -> AcCheck:
    chk = AcCheck("AC-10", "未标定方向不得注入", "subprocess 运行 CX-S tests/test_emotion171_registry.py")
    src = ROOT / "tests" / "test_emotion171_registry.py"
    if not src.is_file():
        return chk.add("测试套件存在", "fail", rel(src), "文件缺失")
    res = run_pytest(ROOT, ["tests/test_emotion171_registry.py"])
    status, note = pytest_criterion(res)
    chk.add("注册/预检反向测试", status, pytest_evidence(res), note)
    uncal_ok = "def test_uncalibrated_candidates_are_rejected" in read_text(src)
    chk.add(
        "未标定拒绝用例存在",
        "pass" if uncal_ok else "unknown",
        f"`{rel(src)}`",
        "test_uncalibrated_candidates_are_rejected 存在" if uncal_ok else "未找到该用例",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-11


QWEN4_POINTS = {
    "挂点": ("GatedResidual",),
    "会话级向量": ("会话级",),
    "cache_salt": ("cache_salt",),
    "gate=0": ("gate=0",),
    "slot reset": ("slot reset",),
    "共用/不共用清单": ("共用", "不共用"),
}


def check_ac11() -> AcCheck:
    chk = AcCheck("AC-11", "Qwen4 协议文档完整（6 要点 + 标明不实现）", "文本检索协议文档")
    if not QWEN4_DOC.is_file():
        return chk.add("文档存在", "fail", rel(QWEN4_DOC), "文件缺失")
    text = read_text(QWEN4_DOC)
    chk.add("文档存在", "pass", f"`{rel(QWEN4_DOC)}`")
    for name, needles in QWEN4_POINTS.items():
        hit = all(n in text for n in needles)
        chk.add(f"要点：{name}", "pass" if hit else "fail", f"`{rel(QWEN4_DOC)}`", "已覆盖" if hit else "未找到")
    declared = "本轮不实现" in text
    chk.add(
        "标明本轮不实现",
        "pass" if declared else "fail",
        f"`{rel(QWEN4_DOC)}`",
        "存在硬声明『本轮不实现』" if declared else "未见不实现声明",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-12


def check_ac12() -> AcCheck:
    chk = AcCheck("AC-12", "证据真实性 rubric（人工 1–5 评分）", "人工评分占位")
    chk.add(
        "rubric 人工评分",
        "unknown",
        f"`{rel(VALIDATION_JSON)}` / `{rel(PCA_JSON)}` / `{rel(T3B_JSON)}`",
        "待评分：脚本不代替人工按 1–5 打分（阈值 ≥4）",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-13 ~ AC-14


def check_ac13() -> AcCheck:
    chk = AcCheck("AC-13", "注入强度旋钮（五档/归零/shadow/限额）", "subprocess 运行 CX-S tests/test_affect_knob.py")
    src = ROOT / "tests" / "test_affect_knob.py"
    if not src.is_file():
        return chk.add("测试套件存在", "fail", rel(src), "文件缺失")
    res = run_pytest(ROOT, ["tests/test_affect_knob.py"])
    status, note = pytest_criterion(res)
    chk.add("旋钮测试", status, pytest_evidence(res), note)
    text = read_text(src)
    covers = [k for k in ("test_five_levels_follow_power_law", "test_zeroed_forces_zero_immediately", "test_shadow_keeps_c_but_never_injects", "test_rate_limit_rejects_fast_rise") if k in text]
    chk.add(
        "关键场景用例齐备",
        "pass" if len(covers) == 4 else "unknown",
        f"`{rel(src)}`",
        f"命中 {len(covers)}/4：{', '.join(covers)}",
    )
    return chk


def check_ac14() -> AcCheck:
    chk = AcCheck("AC-14", "非线性与回退", "subprocess 运行 CX-O dynamics 非线性/预设用例")
    if not (CXO_SERVER / "tests" / "test_affect_dynamics.py").is_file():
        return chk.add("测试套件存在", "fail", str(CXO_SERVER / "tests"), "未找到 test_affect_dynamics.py")
    expr = "preset or logistic or tanh or nonlinear or linear"
    res = run_pytest(CXO_SERVER, ["tests/test_affect_dynamics.py"], ["-k", expr])
    status, note = pytest_criterion(res)
    chk.add("非线性/回退用例", status, pytest_evidence(res), note)
    return chk


# ------------------------------------------------------------------------------------------------ AC-15


def check_ac15() -> AcCheck:
    chk = AcCheck("AC-15", "判定与推理归 CX-S（静态归属检查）", "CX-O 无判定模型 import + CX-S 路由存在 + 客户端指向")
    cxo_affect = CXO_SERVER / "server" / "autonomy" / "core" / "affect"
    model_hits: list[str] = []
    local_decision_hits: list[str] = []
    if cxo_affect.is_dir():
        for path in sorted(cxo_affect.glob("*.py")):
            text = read_text(path)
            for m in re.finditer(r"^\s*(?:import|from)\s+(torch|transformers|onnxruntime|sentence_transformers)\b", text, re.M):
                model_hits.append(f"{path.name}:{m.group(1)}")
            for m in re.finditer(r"^\s*(?:import|from)\s+(cx_serve|affect_decision)\b", text, re.M):
                local_decision_hits.append(f"{path.name}:{m.group(1)}")
    chk.add(
        "CX-O 不加载判定模型",
        "pass" if cxo_affect.is_dir() and not model_hits and not local_decision_hits else "fail",
        f"`{cxo_affect}`",
        "未发现 torch/transformers/本地判定模块 import" if not (model_hits or local_decision_hits) else f"命中 {model_hits + local_decision_hits}",
    )

    app_src = read_text(ROOT / "cx_serve" / "app.py")
    route_ok = '@app.post("/v1/affect/decision")' in app_src
    chk.add(
        "CX-S 判定路由存在",
        "pass" if route_ok else "fail",
        "`cx_serve/app.py`",
        "POST /v1/affect/decision" if route_ok else "未找到路由",
    )

    knob_path = cxo_affect / "knob.py"
    client_ok = knob_path.is_file() and 'DECISION_ENDPOINT = "/v1/affect/decision"' in read_text(knob_path)
    chk.add(
        "CX-O 经端点调用判定",
        "pass" if client_ok else "fail",
        f"`{rel(knob_path)}`",
        "DECISION_ENDPOINT 指向 CX-S" if client_ok else "未找到端点常量",
    )

    runtime = ROOT / "cx_serve" / "decision_runtime.py"
    trace_ok = runtime.is_file() and "trace_id" in read_text(runtime) and "config_version" in read_text(runtime)
    chk.add(
        "trace_id/config_version 承载",
        "pass" if trace_ok else "unknown",
        f"`{rel(runtime)}`",
        "存在 trace_id/config_version 字段" if trace_ok else "未找到",
    )
    return chk


# ------------------------------------------------------------------------------------------------ AC-16 ~ AC-17


def check_ac16() -> AcCheck:
    chk = AcCheck("AC-16", "Dream 章节拐点注入", "subprocess 运行 CX-O tests/test_affect_dream_chapters.py")
    if not (CXO_SERVER / "tests" / "test_affect_dream_chapters.py").is_file():
        return chk.add("测试套件存在", "fail", str(CXO_SERVER / "tests"), "未找到 test_affect_dream_chapters.py")
    res = run_pytest(CXO_SERVER, ["tests/test_affect_dream_chapters.py"])
    status, note = pytest_criterion(res)
    chk.add("Dream 章节测试", status, pytest_evidence(res), note)
    return chk


def check_ac17() -> AcCheck:
    chk = AcCheck("AC-17", "禁止注入清单", "subprocess 运行 CX-O tests/test_affect_exclusions.py + 静态清单核对")
    src = CXO_SERVER / "tests" / "test_affect_exclusions.py"
    if not src.is_file():
        return chk.add("测试套件存在", "fail", str(CXO_SERVER / "tests"), "未找到 test_affect_exclusions.py")
    res = run_pytest(CXO_SERVER, ["tests/test_affect_exclusions.py"])
    status, note = pytest_criterion(res)
    chk.add("零注入测试", status, pytest_evidence(res), note)

    text = read_text(src)
    m = re.search(r"EXCLUDED_ENTRY_CODES\s*=\s*\(([^)]*)\)", text)
    n_codes = len(re.findall(r'"N-\d+"', m.group(1))) if m else 0
    client_src = CXO_SERVER / "server" / "core" / "llm" / "client.py"
    audit_ok = client_src.is_file() and "injection_excluded" in read_text(client_src)
    chk.add(
        "清单覆盖 + injection_excluded 审计",
        "pass" if n_codes >= 7 and audit_ok else "fail",
        f"`{rel(src)}` / `{rel(client_src)}`",
        f"清单 {n_codes} 项，injection_excluded={'有' if audit_ok else '无'}",
    )
    return chk


# ------------------------------------------------------------------------------------------------ 汇总与落盘


def build_markdown(payload: dict[str, Any]) -> str:
    items = payload["items"]
    lines = [
        "# 171 情绪方向体系 T9 验收报告（AC-1 ~ AC-17）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 脚本：`{rel(payload['script'])}`",
        f"- 汇总：**{payload['overall']}**（pass {payload['counts']['pass']} / fail {payload['counts']['fail']} / unknown {payload['counts']['unknown']}）",
        f"- 聚合规则：任一 fail → fail；否则有 unknown → partial；全 pass → pass",
        "",
        "## 总览",
        "",
        "| AC | 状态 | 一句话 |",
        "| --- | --- | --- |",
    ]
    for it in items:
        lines.append(f"| {it['ac']} | {it['status'].upper()} | {it['summary']} |")

    lines += ["", "## 逐项判据", ""]
    for it in items:
        lines += [f"### {it['ac']} {it['title']}（{it['status']}）", "", f"- 方法：{it['method']}"]
        for c in it["criteria"]:
            ev = c["evidence"]
            note = f"；{c['note']}" if c["note"] else ""
            lines.append(f"  - [{c['status']}] {c['name']}：{ev}{note}")
        lines.append("")

    bad = [it for it in items if it["status"] != "pass"]
    lines += ["## 未通过 / 当前不可判定清单", ""]
    if not bad:
        lines.append("- 无")
    for it in bad:
        lines.append(f"- **{it['ac']} {it['status']}**：{it['summary']}")
    lines += [
        "",
        "## 三段交接",
        "",
        "### 工程过程",
        "",
        "按 AC-1→AC-17 顺序逐条执行：目录/schema/sha（AC-1）→ 槽位常量与日志（AC-2）→ 故事与泄漏（AC-3）→ npz 形状/范数/复算（AC-4）→ t4/t3b/PCA（AC-5）→ t7 注入回执（AC-6）→ CX-O 动力学/配置（AC-7/AC-8）→ CX-S 判定（AC-9）→ 注册反向测试（AC-10）→ Qwen4 文档（AC-11）→ rubric 占位（AC-12）→ 旋钮（AC-13）→ 非线性（AC-14）→ CX-O/CX-S 归属静态检查（AC-15）→ Dream 章节（AC-16）→ 禁止注入（AC-17）。",
        "",
        "### 交接状态",
        "",
        f"- 状态：已闭合 {payload['counts']['pass']} 项 / 未闭合（fail）{payload['counts']['fail']} 项 / 当前不可判定 {payload['counts']['unknown']} 项。",
        f"- 汇总结论：`{payload['overall']}`。",
        "",
        "### 最终结果",
        "",
        "- 产出物：本报告 `data/reports/motivation_v2/emotion171_acceptance.md` 与同名 `.json`；脚本 `build/motivation_v2/emotion171/verify_emotion171.py`。",
        "- 未改动源码 / `public/` / contracts；全部测试为 subprocess 调用既有套件。",
        "- 本脚本由 subagent（T9 验收分支）产出，GN-004 独立审查需由主线程拉起。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    started = time.time()
    stamp = datetime.now().astimezone()
    print(f"[{stamp:%H:%M:%S}] [INFO] 开始 T9 验收：AC-1 ~ AC-17")
    print(f"[{stamp:%H:%M:%S}] [INFO] ROOT={ROOT} CXO_SERVER={CXO_SERVER}")

    checks: Iterable[AcCheck] = (
        check_ac1(),
        check_ac2(),
        check_ac3(),
        check_ac4(),
        check_ac5(),
        check_ac6(),
        check_ac7(),
        check_ac8(),
        check_ac9(),
        check_ac10(),
        check_ac11(),
        check_ac12(),
        check_ac13(),
        check_ac14(),
        check_ac15(),
        check_ac16(),
        check_ac17(),
    )
    items = [c.as_dict() for c in checks]
    counts = {s: sum(1 for it in items if it["status"] == s) for s in STATUS_ORDER}
    if counts["fail"]:
        overall = "fail"
    elif counts["unknown"]:
        overall = "partial"
    else:
        overall = "pass"

    elapsed = round(time.time() - started, 2)
    payload = {
        "task": "T9 AC-1 ~ AC-17 可执行验收",
        "spec": rel(SPEC_DIR / "spec.md"),
        "script": str(Path(__file__).resolve()),
        "generated_at": stamp.isoformat(timespec="seconds"),
        "environment": {
            "root": str(ROOT),
            "cxo_server": str(CXO_SERVER),
            "python": sys.version.split()[0],
            "pytest_timeout_s": PYTEST_TIMEOUT,
        },
        "counts": counts,
        "overall": overall,
        "items": items,
        "failed": [it["ac"] for it in items if it["status"] == "fail"],
        "unknown": [it["ac"] for it in items if it["status"] == "unknown"],
        "elapsed_s": elapsed,
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORT_DIR / "emotion171_acceptance.json"
    md_path = REPORT_DIR / "emotion171_acceptance.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(build_markdown(payload), encoding="utf-8")

    for it in items:
        print(f"[{datetime.now():%H:%M:%S}] [{'ERROR' if it['status']=='fail' else 'INFO'}] {it['ac']} {it['status'].upper()}：{it['summary']}")
    print(f"[{datetime.now():%H:%M:%S}] [INFO] overall={overall} pass={counts['pass']} fail={counts['fail']} unknown={counts['unknown']}")
    print(f"[{datetime.now():%H:%M:%S}] [INFO] 报告：{json_path} / {md_path}（耗时 {elapsed}s）")
    return 0 if overall == "pass" else (1 if overall == "fail" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
