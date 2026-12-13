"""pytest 基座：把项目根加入 sys.path，并提供两档模型档案 fixture。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def profiles():
    from cx_steer.profiles import get_profile

    return {
        "qwen36": get_profile("qwen3.6-35b-a3b"),
        "qwen4": get_profile("qwen4-35b-a3b"),
        "legacy": get_profile("qwen3.8-flash-next"),
    }


@pytest.fixture(scope="session")
def qwen36(profiles):
    return profiles["qwen36"]


@pytest.fixture(scope="session")
def qwen4(profiles):
    return profiles["qwen4"]
