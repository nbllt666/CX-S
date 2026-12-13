"""F2 标记校验：T7 可加载方向表必须自我声明「仅验证用」，且生产配置零引用。

被测产物：`data/generated/emotion171/steer_vectors_loadable.json`
（生成器 `build/motivation_v2/emotion171/t7_build_loadable.py`，T7 链路验证专用）。

口径（写死）：
1. **三字段齐全**：顶层必须有 `test_only=true` / `status="draft"` /
   `warning="仅 T7 链路验证，不得用于生产注入"`，缺一即不可交付。
2. **生产配置零引用**：`configs/`（服务、模型档、系数）与 `cx_serve/` 源码里不得出现
   `steer_vectors_loadable` 字面量——该表只能被 `build/motivation_v2/emotion171/` 下的验证脚本引用。

用法::

    $env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q tests/test_steer_vectors_loadable_marker.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TABLE_PATH = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"

#: 标记字段的期望值（生成器写死，不可由参数覆盖）
EXPECTED_WARNING = "仅 T7 链路验证，不得用于生产注入"
EXPECTED_STATUS = "draft"

#: 生产侧不得引用该表的目录（相对仓库根）
PRODUCTION_DIRS = ("configs", "cx_serve")

#: 生产侧不得引用的字面量
FORBIDDEN_TOKEN = "steer_vectors_loadable"


@pytest.fixture(scope="module")
def table() -> dict:
    """读取可加载方向表；`data/` 属运行数据，缺失时跳过而不是伪造。"""
    if not TABLE_PATH.is_file():
        pytest.skip(f"缺少运行数据 {TABLE_PATH}（data/ 不作为源码依赖）")
    return json.loads(TABLE_PATH.read_text(encoding="utf-8"))


def test_table_declares_itself_test_only(table: dict) -> None:
    """三字段必须同时存在且取写死值：任一缺失都属可被误用于生产注入。"""
    assert "test_only" in table, "缺少 test_only 标记"
    assert table["test_only"] is True, f"test_only 应为 True，实际 {table['test_only']!r}"

    assert "status" in table, "缺少 status 标记"
    assert table["status"] == EXPECTED_STATUS, f"status 应为 {EXPECTED_STATUS!r}，实际 {table['status']!r}"

    assert "warning" in table, "缺少 warning 标记"
    assert table["warning"] == EXPECTED_WARNING, f"warning 应为 {EXPECTED_WARNING!r}，实际 {table['warning']!r}"


def test_production_configs_do_not_reference_the_table() -> None:
    """`configs/` 与 `cx_serve/` 下不得出现该表字面量（含注释与默认值）。"""
    hits: list[str] = []
    for dirname in PRODUCTION_DIRS:
        base = ROOT / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".yaml", ".yml", ".json", ".toml", ".ini"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if FORBIDDEN_TOKEN in text:
                hits.append(f"{path.relative_to(ROOT).as_posix()}:{text.count(FORBIDDEN_TOKEN)}")
    assert not hits, f"生产配置引用验证用方向表：{hits}"
