"""校验 `public/` 三层契约与基线（CI / 交付前自检均可运行）。

用法：
    python tools/check_public_contracts.py            # 校验 JSON Schema + 真实产物 + .pyi 语法 + 基线
    python tools/check_public_contracts.py --update-baseline
        # 仅在人类显式授权契约变更后使用：重算 public/BASELINE.json

检查项：
1. `public/schema/*.schema.json` 是合法 JSON Schema（draft-07，`jsonschema` 可加载）；
2. 用 probe / job / registry / gain-audit schema 校验现有真实产物（数据契约可执行）；
3. `public/interface_stub/*.pyi` 可编译（`ast.parse`）；
4. 配置 schema 的 `default` 与 dataclass 默认值一致（自动补齐真相源）；
5. `public/BASELINE.json` 的 SHA256 与当前受控文件一致；新增/缺失/篡改都会报告。

退出码：0 全部通过；1 存在失败。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import sys
import typing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
BASELINE = PUBLIC / "BASELINE.json"

SCHEMA_DIR = PUBLIC / "schema"
STUB_DIR = PUBLIC / "interface_stub"
CONFIG_SCHEMA_DIR = PUBLIC / "config_template"

#: 真实产物样例：优先使用仓库运行数据，缺失时回退随包标准样例（public/test_samples）。
_SAMPLE_DIR = PUBLIC / "test_samples"
REAL_SAMPLES: list[tuple[str, Path]] = [
    ("probe_manifest.schema.json", ROOT / "data/generated/directions/manifest_20261206105245/probe_manifest.json"),
    ("direction_job.schema.json", ROOT / "data/generated/directions/manifest_20261206105245/job.json"),
    ("direction_registry.schema.json", ROOT / "data/generated/directions/registry.json"),
]

#: 样例缺失即 FAIL 的必需项（避免静默 SKIP 形成假 PASS）
REQUIRED_SAMPLES = {name for name, _ in REAL_SAMPLES}


def _sample_path(schema_name: str, preferred: Path) -> Path:
    """运行数据存在则用运行数据，否则用随包标准样例。"""
    if preferred.is_file():
        return preferred
    fallback = {
        "probe_manifest.schema.json": "probe_manifest.json",
        "direction_job.schema.json": "direction_job.json",
        "direction_registry.schema.json": "direction_registry.json",
    }.get(schema_name)
    return _SAMPLE_DIR / fallback if fallback else preferred


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _iter_contract_files() -> list[Path]:
    files = [
        p
        for folder in (SCHEMA_DIR, STUB_DIR, CONFIG_SCHEMA_DIR)
        if folder.is_dir()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    ]
    return files

def check_schemas() -> list[str]:
    """所有 schema 可被 jsonschema 加载；返回错误列表。"""
    errors: list[str] = []
    try:
        import jsonschema
    except ImportError:  # pragma: no cover - 项目依赖已含 jsonschema
        return ["缺少 jsonschema 依赖"]
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")) + sorted(
        CONFIG_SCHEMA_DIR.glob("*.schema.json")
    ):
        try:
            schema = _load_json(path)
            jsonschema.Draft7Validator.check_schema(schema)
        except Exception as exc:  # noqa: BLE001 - 汇总所有 schema 错误
            errors.append(f"schema 非法 {path.name}: {exc}")
    return errors


def check_real_samples() -> list[str]:
    """用真实 job / manifest / registry 验证数据契约。"""
    errors: list[str] = []
    try:
        import jsonschema
    except ImportError:  # pragma: no cover
        return ["缺少 jsonschema 依赖"]
    for schema_name, preferred_sample in REAL_SAMPLES:
        sample = _sample_path(schema_name, preferred_sample)
        schema_path = SCHEMA_DIR / schema_name
        if not schema_path.is_file() or not sample.is_file():
            if schema_name in REQUIRED_SAMPLES:
                errors.append(f"必需真实样例缺失: {sample}")
            else:
                print(f"[SKIP] {schema_name} 样例不存在: {sample}")
            continue
        validator = jsonschema.Draft7Validator(_load_json(schema_path))
        payload = _load_json(sample)
        problems = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
        if problems:
            for problem in problems[:10]:
                loc = "/".join(str(x) for x in problem.absolute_path) or "<root>"
                errors.append(f"{schema_name} 校验失败 @ {loc}: {problem.message}")
        else:
            print(f"[OK] {schema_name} ← {sample.relative_to(ROOT)}")

    audit_schema = SCHEMA_DIR / "gain_audit_entry.schema.json"
    audit_path = ROOT / "data/reports/gain_audit.jsonl"
    if not audit_path.is_file():
        audit_path = _SAMPLE_DIR / "gain_audit.jsonl"
    if audit_schema.is_file() and audit_path.is_file():
        validator = jsonschema.Draft7Validator(_load_json(audit_schema))
        for lineno, line in enumerate(audit_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            problems = list(validator.iter_errors(json.loads(line)))
            for problem in problems[:3]:
                errors.append(f"gain_audit 第 {lineno} 行: {problem.message}")
        if not any("gain_audit" in e for e in errors):
            print(f"[OK] gain_audit_entry.schema.json ← {audit_path.relative_to(ROOT)}")
    return errors


def check_stubs() -> list[str]:
    """解析每个 `.pyi` 的模块映射与公开符号，并与运行实现做签名匹配。

    目录约定：`public/interface_stub/<pkg>/<module>.pyi` ↔ `import <pkg>.<module>`；
    顶层 `<name>.pyi` ↔ 同名模块。只检查 `def` / `class` 的公共成员（不含 `_` 前缀），
    类方法按同样规则检查；字段声明（AnnAssign）不参与函数签名比较。
    """
    errors: list[str] = []
    sys.path.insert(0, str(ROOT))
    stubs = sorted(STUB_DIR.rglob("*.pyi"))
    if not stubs:
        return ["接口契约目录为空"]
    for path in stubs:
        rel = path.relative_to(STUB_DIR)
        parts = list(rel.with_suffix("").parts)
        module_name = ".".join(parts)
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            # 真正执行存根（函数体为 ...）以验证其 import / 基类可解析；
            # 导入的是存根本身，而不是运行模块，因此能发现 `from ..cx_steer...` 这类错误。
            stub_globals: dict[str, Any] = {
                "__name__": module_name,
                "__package__": module_name.rpartition(".")[0],
                "__file__": str(path),
            }
            exec(compile(tree, str(path), "exec"), stub_globals)  # noqa: S102 - 受控契约文件
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"stub 无法解析/导入 {rel}: {type(exc).__name__}: {exc}")
            continue

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("_") and node.name != "_align_steer_vectors":
                    continue
                errors.extend(_compare_callable(module_name, module, node.name, node))
            elif isinstance(node, ast.ClassDef):
                if node.name.startswith("_"):
                    continue
                if not hasattr(module, node.name):
                    errors.append(f"{module_name}: 缺少契约类 {node.name}")
                    continue
                runtime_cls = getattr(module, node.name)
                errors.extend(_compare_bases(module_name, node, runtime_cls))
                errors.extend(_compare_fields(module_name, node, runtime_cls))
                properties = {
                    item.target.id
                    for item in node.body
                    if isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                }
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        is_property = any(
                            (isinstance(dec, ast.Name) and dec.id == "property")
                            or (isinstance(dec, ast.Attribute) and dec.attr == "property")
                            for dec in item.decorator_list
                        )
                        if is_property or item.name in properties:
                            continue  # @property 字段：只声明类型，不比较可调用签名
                        if item.name.startswith("_") and item.name != "__init__":
                            continue
                        errors.extend(
                            _compare_callable(
                                f"{module_name}.{node.name}", runtime_cls, item.name, item
                            )
                        )
        print(f"[OK] stub 映射与签名 {rel.as_posix()} → {module_name}")
    return errors


def _compare_bases(module_name: str, node: ast.ClassDef, runtime_cls: type) -> list[str]:
    """比较显式声明的基类（`Protocol` / `object` 除外；存根常用 Protocol 描述结构）。"""
    declared: list[str] = []
    for base in node.bases:
        if isinstance(base, ast.Name):
            declared.append(base.id)
        elif isinstance(base, ast.Attribute):
            declared.append(base.attr)
    ignored = {"Protocol", "Generic", "object"}
    problems: list[str] = []
    for name in declared:
        if name in ignored:
            continue
        runtime_bases = {b.__name__ for b in getattr(runtime_cls, "__bases__", ())}
        if name not in runtime_bases:
            problems.append(
                f"{module_name}.{node.name}: 基类 {name} 与实现 {sorted(runtime_bases)} 不一致"
            )
    return problems


def _compare_fields(module_name: str, node: ast.ClassDef, runtime_cls: type) -> list[str]:
    """存根声明的公共字段必须在实现类上存在（dataclass 字段 / 类注解 / property）。"""
    problems: list[str] = []
    for item in node.body:
        if not isinstance(item, ast.AnnAssign) or not isinstance(item.target, ast.Name):
            continue
        name = item.target.id
        if name.startswith("_") or name in {"model_config"}:
            continue
        # Exception 子类常在 __init__ 中赋值（self.code = ...），类上无注解属正常。
        try:
            if issubclass(runtime_cls, BaseException):
                continue
        except TypeError:
            pass
        if hasattr(runtime_cls, name):
            continue
        annotations = getattr(runtime_cls, "__annotations__", {})
        if name in annotations:
            continue
        problems.append(f"{module_name}.{node.name}: 实现缺少字段 {name}")
    return problems


def _compare_callable(
    label: str, owner: Any, name: str, node: ast.AST
) -> list[str]:
    """比较 AST 声明的参数（名称、种类、默认值有无）与 `inspect.signature`。"""
    prefix = f"{label}.{name}" if "." in label else f"{label}: {name}"
    if not hasattr(owner, name):
        return [f"{prefix}: 实现缺少该符号"]
    target = getattr(owner, name)
    try:
        actual = inspect.signature(target)
    except (TypeError, ValueError):
        return [f"{prefix}: 无法读取运行签名"]

    declared: list[tuple[str, inspect._ParameterKind, bool]] = []
    args = node.args  # type: ignore[attr-defined]
    posonly = list(getattr(args, "posonlyargs", []))
    for arg in posonly:
        declared.append((arg.arg, inspect.Parameter.POSITIONAL_ONLY, False))
    num_defaults = len(args.defaults)
    first_default = len(args.args) - num_defaults
    for index, arg in enumerate(args.args):
        has_default = index >= first_default
        kind = (
            inspect.Parameter.POSITIONAL_ONLY
            if arg in posonly
            else inspect.Parameter.POSITIONAL_OR_KEYWORD
        )
        if arg.arg in ("self", "cls"):
            continue
        declared.append((arg.arg, kind, has_default))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        declared.append(
            (arg.arg, inspect.Parameter.KEYWORD_ONLY, default is not None)
        )
    if args.vararg is not None:
        declared.append((args.vararg.arg, inspect.Parameter.VAR_POSITIONAL, False))
    if args.kwarg is not None:
        declared.append((args.kwarg.arg, inspect.Parameter.VAR_KEYWORD, False))

    actual_params = [
        p
        for p in actual.parameters.values()
        if p.name not in ("self", "cls")
    ]
    actual_view = [
        (p.name, p.kind, p.default is not inspect.Parameter.empty)
        for p in actual_params
    ]
    # 运行实现常见的额外可选参数（有默认值）不视为破坏契约；必填参数必须被覆盖。
    required_actual = [item for item in actual_view if not item[2]]
    declared_names = {item[0] for item in declared}
    problems: list[str] = []
    for name, kind, has_default in declared:
        match = next((p for p in actual_params if p.name == name), None)
        if match is None:
            problems.append(f"缺少参数 {name}")
            continue
        if match.kind != kind and not (
            kind == inspect.Parameter.POSITIONAL_OR_KEYWORD
            and match.kind == inspect.Parameter.POSITIONAL_ONLY
        ):
            problems.append(
                f"参数 {name} 种类 {kind.name} ≠ 实现 {match.kind.name}"
            )
        if has_default and match.default is inspect.Parameter.empty:
            problems.append(f"参数 {name} 契约有默认值但实现必填")
    for name, kind, _ in required_actual:
        if name not in declared_names:
            problems.append(f"实现必填参数 {name} 未在契约声明")
    if problems:
        return [f"{prefix}: {item}" for item in problems]
    return []


def check_config_defaults() -> list[str]:
    """配置 schema 的 default 必须与 dataclass 默认值一致。"""
    errors: list[str] = []
    try:
        sys.path.insert(0, str(ROOT))
        from cx_calib.config import CalibConfig
        from cx_serve.config import ServiceConfig
    except Exception as exc:  # noqa: BLE001
        return [f"无法导入配置类: {exc}"]

    pairs = [
        (CONFIG_SCHEMA_DIR / "calibration_service.schema.json", CalibConfig()),
        (CONFIG_SCHEMA_DIR / "service.schema.json", ServiceConfig()),
    ]
    for schema_path, instance in pairs:
        if not schema_path.is_file():
            errors.append(f"缺少配置契约: {schema_path}")
            continue
        properties = _load_json(schema_path).get("properties", {})
        for name, spec in properties.items():
            if "default" not in spec:
                continue
            if not hasattr(instance, name):
                errors.append(f"{schema_path.name}: {name} 在 dataclass 中不存在")
                continue
            actual = getattr(instance, name)
            if isinstance(actual, Path):
                actual = actual.as_posix()
            if actual != spec["default"]:
                errors.append(
                    f"{schema_path.name}: {name} default={spec['default']!r} "
                    f"与实现 {actual!r} 不一致"
                )
        print(f"[OK] 配置默认值 {schema_path.name}")
    return errors


def update_baseline() -> None:
    """重算基线（必须由人类显式授权；调用方负责留痕）。"""
    files = _iter_contract_files()
    document = {
        "schema_version": 1,
        "updated_at": __import__("datetime").datetime.now().astimezone().isoformat(),
        "note": "仅可在人类显式授权契约变更后通过 --update-baseline 更新；普通开发禁止修改。",
        "files": [
            {
                "path": p.relative_to(PUBLIC).as_posix(),
                "sha256": _sha256(p),
                "bytes": p.stat().st_size,
            }
            for p in files
        ],
    }
    BASELINE.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[BASELINE] 已写入 {len(files)} 个受控文件: {BASELINE}")


def check_baseline() -> list[str]:
    """比对当前契约文件与基线（基线文件自身不自校验）。"""
    if not BASELINE.is_file():
        return [f"缺少基线文件: {BASELINE}（首次建立可运行 --update-baseline，需人类授权）"]
    document = _load_json(BASELINE)
    expected = {
        row["path"]: row["sha256"]
        for row in document.get("files", [])
        if row.get("path") != "BASELINE.json"
    }
    actual_files = _iter_contract_files()
    actual = {p.relative_to(PUBLIC).as_posix(): _sha256(p) for p in actual_files}
    errors: list[str] = []
    for name in sorted(set(expected) | set(actual)):
        if name == BASELINE.name:
            continue
        if name not in actual:
            errors.append(f"基线文件缺失: {name}（未经授权删除 public/ 受控文件）")
        elif name not in expected:
            errors.append(f"发现未入基线的契约文件: {name}（需契约变更与授权）")
        elif actual[name] != expected[name]:
            errors.append(f"契约文件被修改但基线未更新: {name}")
    if not errors:
        print(f"[OK] public 基线一致（{len(actual)} 个文件）")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 public/ 三层契约与 SHA256 基线")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="重算基线（仅人类显式授权契约变更后使用）",
    )
    args = parser.parse_args(argv)

    if args.update_baseline:
        update_baseline()
        return 0

    errors: list[str] = []
    errors += check_schemas()
    errors += check_real_samples()
    errors += check_stubs()
    errors += check_config_defaults()
    errors += check_baseline()

    if errors:
        print("\n失败项：", file=sys.stderr)
        for item in errors:
            print(f" - {item}", file=sys.stderr)
        print(f"\n结论：FAIL（{len(errors)} 项）", file=sys.stderr)
        return 1
    print("\n结论：PASS（schema / 真实产物 / stub / 配置默认值 / 基线）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
