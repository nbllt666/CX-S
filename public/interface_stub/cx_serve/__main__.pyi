"""CX-S 公共接口契约：`cx_serve.__main__`（零实现）。"""

from __future__ import annotations

from pathlib import Path

from cx_serve.config import ModelConfig

def _align_steer_vectors(model_config: ModelConfig, steer_dir: Path | None) -> None: ...
def main(argv: list[str] | None = None) -> int: ...
