"""NFR-2 基准包契约自检：只校验冻结输入、分位数口径与 stub 语义，不制造性能结论。"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH))
import bench_policy  # noqa: E402

INPUTS_PATH = BENCH / "bench_inputs.json"
CASE = json.loads(INPUTS_PATH.read_text(encoding="utf-8"))
SCHEMA_REFS = CASE["schema_refs"]

# schema_refs 声明的每个定义都必须在这里有对应取值路径，避免新增引用后无人校验。
TARGETS = {
    "episode": lambda case: [case["workload"]["episode"]],
    "need": lambda case: case["workload"]["needs"],
    "event": lambda case: case["workload"]["events"],
    "candidate": lambda case: case["workload"]["candidates"],
    "policy": lambda case: [case["policy"]],
}

NETWORK_MODULES = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "telnetlib",
    "xmlrpc",
    "asyncio",
    "requests",
    "aiohttp",
    "httpx",
    "websockets",
}


def _documents() -> dict:
    """按 schema_refs 载入 core/ext/config 三份文档；路径失效必须显式失败。"""
    docs = {}
    for key in ("core", "ext", "config"):
        path = (BENCH / SCHEMA_REFS[key]).resolve()
        assert path.is_file(), f"schema_refs.{key} 指向不存在的文件: {path}"
        doc = json.loads(path.read_text(encoding="utf-8"))
        docs[key] = doc
        docs[doc["$id"]] = doc
    return docs


DOCS = _documents()


def _validate(instance: dict, schema: dict, base_key: str) -> None:
    base = DOCS[base_key]
    resolver = jsonschema.RefResolver.from_schema(base, store=dict(DOCS))
    errors = sorted(jsonschema.Draft7Validator(schema, resolver=resolver).iter_errors(instance), key=str)
    assert not errors, errors[0].message


def _definition_schema(base_key: str, name: str) -> dict:
    if name == "root":
        return {"$ref": f"{DOCS[base_key]['$id']}"}
    assert name in DOCS[base_key]["definitions"], f"{base_key}.definitions.{name} 不存在"
    return {"$ref": f"{DOCS[base_key]['$id']}#/definitions/{name}"}


def _run_bench(*args: str, env: dict | None = None) -> tuple[dict, int]:
    """以子进程方式执行脚本，确认命令行路径与 stdout JSON 契约同时可用。"""
    merged = {"PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(BENCH)}
    if env:
        merged.update(env)
    proc = subprocess.run(
        [sys.executable, str(BENCH / "bench_policy.py"), *args],
        cwd=str(BENCH),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, **merged},
        timeout=180,
    )
    return json.loads(proc.stdout), proc.returncode


def test_schema_refs_and_targets_are_fully_declared() -> None:
    assert set(SCHEMA_REFS["definitions"]) == set(TARGETS), "新增 schema 引用必须同时补上校验路径"
    for name, ref in SCHEMA_REFS["definitions"].items():
        assert ref["doc"] in ("core", "ext", "config"), name
        _definition_schema(ref["doc"], ref["name"])  # 定义缺失立即失败


def test_workload_matches_declared_schemas() -> None:
    for name, ref in SCHEMA_REFS["definitions"].items():
        schema = _definition_schema(ref["doc"], ref["name"])
        for instance in TARGETS[name](CASE):
            _validate(instance, schema, ref["doc"])


def test_benchmark_block_matches_config_contract() -> None:
    """冻结负载必须与 motivation_v2_config.schema.json 的 policy_benchmark 常量一致。"""
    policy_schema = DOCS["config"]["properties"]["policy_benchmark"]["properties"]
    benchmark = CASE["benchmark"]
    assert set(benchmark) == set(policy_schema), "policy_benchmark 字段集漂移"
    for key, spec in policy_schema.items():
        expected = spec.get("const", spec.get("default"))
        assert benchmark[key] == expected, f"policy_benchmark.{key} 必须为 {expected}"
    assert benchmark["method"] == "nearest_rank"
    assert benchmark["rounds"] == 3
    assert benchmark["warmup"] == 100
    assert benchmark["iterations"] == 1000
    assert benchmark["p95_max_ms"] == 20


def test_fixed_workload_shape() -> None:
    workload = CASE["workload"]
    benchmark = CASE["benchmark"]
    assert benchmark["agents"] == 1 and benchmark["sessions"] == 1 and benchmark["episodes"] == 1
    assert set(workload) == {"agent", "episode", "needs", "events", "candidates"}
    assert len(workload["needs"]) == benchmark["needs"] == 8
    assert len(workload["events"]) == benchmark["events"] == 16
    assert len(workload["candidates"]) == benchmark["candidates"] == 4

    agent = workload["agent"]
    episode = workload["episode"]
    assert episode["episode_id"] == agent["episode_id"]
    assert episode["cxo_agent_id"] == agent["cxo_agent_id"]
    assert episode["state_version"] == agent["state_version"]
    assert episode["status"] == "active", "1 个当前 episode 必须处于 active"

    need_catalog = set(DOCS["core"]["definitions"]["need"]["properties"]["need_id"]["enum"])
    need_ids = [item["need_id"] for item in workload["needs"]]
    assert len(set(need_ids)) == 8
    assert set(need_ids) == need_catalog, "8 个 needs 必须覆盖完整目录"

    event_ids = [item["event_id"] for item in workload["events"]]
    seqs = [item["seq"] for item in workload["events"]]
    assert len(set(event_ids)) == 16
    assert seqs == sorted(set(seqs)), "16 个待评价事件必须 seq 唯一且递增"
    assert all(item["cxo_agent_id"] == agent["cxo_agent_id"] for item in workload["events"])
    assert all(item["session_id"] == agent["session_id"] for item in workload["events"])
    assert max(item["state_version"] for item in workload["events"]) <= agent["state_version"]

    dir_ids = [item["dir_id"] for item in workload["candidates"]]
    assert len(set(dir_ids)) == 4
    slots = [item["dir_slot"] for item in workload["candidates"]]
    assert len(set(slots)) == 4, "4 个候选必须占用互不相同的槽位"


def test_inputs_stay_deterministic_across_reads() -> None:
    """固定负载不得含随机量；两次解析必须字节级一致。"""
    first = INPUTS_PATH.read_text(encoding="utf-8")
    second = INPUTS_PATH.read_text(encoding="utf-8")
    assert json.dumps(json.loads(first), sort_keys=True) == json.dumps(json.loads(second), sort_keys=True)


def test_exclusions_cover_nfr2_boundaries() -> None:
    joined = " ".join(CASE["exclusions"])
    for keyword in ("网络", "JEV", "视觉", "编译", "序列化"):
        assert keyword in joined, f"排除边界缺少 {keyword}"
    assert CASE["spec_ref"]["requirement"] == "NFR-2"
    assert CASE["spec_ref"]["acceptance_criteria"] == "AC-16"
    assert "T8" in CASE["spec_ref"]["tasks"] and "T16" in CASE["spec_ref"]["tasks"]


def test_nearest_rank_known_sequence() -> None:
    """用已知序列验证 nearest_rank：取第 ceil(p/100*n) 个样本，不做插值。"""
    samples = list(range(1, 101))  # 1..100
    assert bench_policy.nearest_rank(samples, 50) == 50
    assert bench_policy.nearest_rank(samples, 95) == 95
    assert bench_policy.nearest_rank(samples, 99) == 99
    assert bench_policy.nearest_rank(samples, 100) == 100
    assert bench_policy.nearest_rank(samples, 0) == 1
    # 乱序输入必须先排序
    assert bench_policy.nearest_rank([10, 1, 2, 3, 4, 5, 6, 7, 8, 9], 95) == 10
    # 小样本：4 个点时 p95 落在第 4 个（非插值的 3.85）
    assert bench_policy.nearest_rank([1.0, 2.0, 3.0, 4.0], 95) == 4.0
    assert bench_policy.nearest_rank([4.0, 1.0, 3.0, 2.0], 50) == 2.0


def test_nearest_rank_properties() -> None:
    samples = [((index * 37) % 101) / 10.0 for index in range(1000)]
    previous = -1.0
    for pct in range(0, 101):
        value = bench_policy.nearest_rank(samples, pct)
        assert value in samples, "nearest_rank 必须返回原始样本值"
        assert value >= previous, "分位数必须随 pct 单调不减"
        previous = value
    with pytest.raises(ValueError):
        bench_policy.nearest_rank([], 95)
    with pytest.raises(ValueError):
        bench_policy.nearest_rank([1.0], 101)


def test_summarize_uses_nearest_rank() -> None:
    samples = [float(value) for value in range(1, 1001)]
    summary = bench_policy.summarize(samples)
    assert summary["count"] == 1000
    assert summary["p50_ms"] == bench_policy.nearest_rank(samples, 50) == 500.0
    assert summary["p95_ms"] == bench_policy.nearest_rank(samples, 95) == 950.0
    assert summary["min_ms"] == 1.0 and summary["max_ms"] == 1000.0


def test_stub_mode_reports_stub_not_benchmark() -> None:
    """无真实实现时，脚本必须自报 stub_not_benchmark，不得产出达标结论。"""
    report, code = _run_bench()
    assert code == 0
    assert report["status"] == "stub_not_benchmark"
    assert report["impl"] is None
    assert report["protocol_matches_frozen"] is True
    assert report["input_integrity"] == "unchanged"
    conformance = report["conformance"]
    assert conformance["measured"] is False
    assert conformance["pass"] is None, "stub 模式禁止给出达标结论"
    assert conformance["per_round_p95_ms"] is None
    assert "不得计为 P95 达标" in conformance["note"]
    assert len(report["rounds"]) == 3
    for round_report in report["rounds"]:
        assert round_report["count"] == 1000
        assert len(round_report["samples_ms"]) == 1000
        assert round_report["p95_ms"] == bench_policy.nearest_rank(round_report["samples_ms"], 95)
    assert report["machine"]["system"] and report["machine"]["cpu_count"]
    assert report["python"]["version"]


def test_impl_flag_measures_provided_callable(tmp_path: Path) -> None:
    """--impl 接入路径必须可用：这里用合成函数验证接线，不代表任何真实策略性能。"""
    module = tmp_path / "bench_synthetic_impl.py"
    module.write_text(
        "def run(case):\n"
        "    return len(case['workload']['events'])\n",
        encoding="utf-8",
    )
    report, code = _run_bench(
        "--impl",
        "bench_synthetic_impl:run",
        "--warmup",
        "2",
        "--iterations",
        "20",
        "--rounds",
        "1",
        env={"PYTHONPATH": f"{tmp_path}{os.pathsep}{BENCH}"},
    )
    assert code == 0
    assert report["status"] == "measured"
    assert report["impl"] == "bench_synthetic_impl:run"
    assert report["protocol_matches_frozen"] is False, "覆盖冻结参数必须被标记"
    assert report["conformance"]["measured"] is True
    assert report["conformance"]["pass"] is True
    assert report["rounds"][0]["count"] == 20


def test_mutating_impl_is_rejected(tmp_path: Path) -> None:
    """被测实现就地改写固定负载必须被判为 impl_error，防止不可复现的基准。"""
    module = tmp_path / "bench_mutating_impl.py"
    module.write_text(
        "def run(case):\n"
        "    case['workload']['events'].pop()\n"
        "    return None\n",
        encoding="utf-8",
    )
    report, code = _run_bench(
        "--impl",
        "bench_mutating_impl:run",
        "--warmup",
        "0",
        "--iterations",
        "2",
        "--rounds",
        "1",
        env={"PYTHONPATH": f"{tmp_path}{os.pathsep}{BENCH}"},
    )
    assert code == 2
    assert report["status"] == "impl_error"
    assert report["input_integrity"] == "mutated"
    assert report["error"]["stage"] == "input_integrity"


def test_missing_impl_module_fails_loudly() -> None:
    report, code = _run_bench("--impl", "no_such_module_bench:run")
    assert code == 2
    assert report["status"] == "impl_error"
    assert report["error"]["stage"] == "resolve_impl"


def test_bench_script_is_stdlib_only_and_offline() -> None:
    """基准脚本禁止第三方依赖与任何联网入口。"""
    tree = ast.parse((BENCH / "bench_policy.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= set(sys.stdlib_module_names), f"出现非标准库依赖: {sorted(imported - set(sys.stdlib_module_names))}"
    assert not (imported & NETWORK_MODULES), f"基准脚本不得联网: {sorted(imported & NETWORK_MODULES)}"
    source = (BENCH / "bench_policy.py").read_text(encoding="utf-8")
    for banned in ("socket.", "urllib.request", "http.client", "requests."):
        assert banned not in source, f"基准脚本出现联网痕迹: {banned}"
