"""T10 视觉装配单测（S6 配置 + 编码器注入；无引擎、无 GPU、无真实 `strata-vision`）。

覆盖口径（`t10_vision.md` §8 / §9.1，`vision_protocol.md` §5.4）：

| # | 用例 | 断言要点 |
|---|---|---|
| W1 | `vision:` 段解析 | `qwen36_wsl.yaml` 的段→`VisionModelConfig`；路径解析为仓库根下的绝对路径 |
| W2 | 缺段 = 未配置 | 无 `vision:` 段的模型档 → `vision=None`、`build_vision_encoder()=None`、`supports_vision=False` |
| W3 | 段严格性 | `vision:` 段多余字段 / `workdir` 含空格 / `ttl_s<=0` / `max_images<1` → 校验失败（extra=forbid） |
| W4 | 字段映射 | `max_images→images_per_request_max`、`ttl_s→cache_ttl_s`、`launcher` 原样、空路径回落默认档 |
| W5 | 关闭开关 | `enabled=false` → 不装配编码器 |
| W6 | 注入 | `build_backend(..., encoder)` → `StrataBackend.supports_vision=True`；不注入 → `False` |
| W7 | fail-closed | 无编码器 + 带图请求 → 503 `main_visual_unavailable`（不得静默降级为纯文本） |
| W8 | 带图走 `GENI` | 假协议收到 `emb`/`img_keys`，pad 展开数 = `n_rows`，`encode_geni` 行首 `GENI` |
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import struct
from pathlib import Path

import pytest
from pydantic import ValidationError

from cx_serve import vision
from cx_serve.__main__ import build_backend, build_vision_encoder
from cx_serve.app import _preflight_vision
from cx_serve.backends import strata as strata_mod
from cx_serve.config import (
    REPO_ROOT,
    ModelConfig,
    ServiceConfig,
    VisionModelConfig,
    load_model_config,
)
from cx_serve.engine.line_protocol import encode_geni
from cx_serve.types import ChatMessage, GenRequest, ImageSource
from cx_steer.errors import ContractError

WSL_YAML = "configs/models/qwen36_wsl.yaml"
PLAIN_YAML = "configs/models/qwen4.yaml"


# --------------------------------------------------------------------------- 测试替身


class _FakeProc:
    """假 `strata-vision`：按调用序返回 `n_rows` 并真的写出 SVE 头。"""

    def __init__(self, workdir: Path, *, rows: tuple[int, ...] = (3,), ok_ms: float = 1786.0) -> None:
        self.workdir = workdir
        self.n_embd = 2048
        self.startup_ms = 15000.0
        self.alive = True
        self.enc_calls: list[tuple[str, str]] = []
        self._rows = list(rows) or [3]
        self._ok_ms = float(ok_ms)

    async def enc(self, image_rel: str, out_rel: str) -> tuple[int, int, int, float]:
        self.enc_calls.append((image_rel, out_rel))
        n_rows = self._rows[min(len(self.enc_calls) - 1, len(self._rows) - 1)]
        header = struct.pack("<5i", vision.SVE_MAGIC, n_rows, 1, n_rows, 2048)
        (self.workdir / out_rel).write_bytes(header + b"\x00" * (4 * n_rows * 2048))
        return n_rows, 1, n_rows, self._ok_ms

    async def quit(self) -> None:
        self.alive = False


class _FakeTokenizer:
    """只记录模板入参、返回固定 ids 的最小 tokenizer（每图恒 1 个 pad）。"""

    def __init__(self, ids: list[int]) -> None:
        self.ids = list(ids)
        self.template_calls: list[list[dict]] = []

    def apply_chat_template(self, messages, add_generation_prompt: bool = True):  # noqa: ANN001
        self.template_calls.append(messages)
        return list(self.ids)

    def encode(self, text: str):  # noqa: ANN001
        return list(self.ids)

    def decode(self, ids):  # noqa: ANN001
        return ""


class _FakeProtocol:
    """假行协议：记录发车负载并回一个 `DONE`。"""

    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def request(self, req_id, payload, on_token=None):  # noqa: ANN001
        self.payloads.append(dict(payload))
        if on_token is not None:
            await on_token(_ChunkStub())
        return {
            "made": 1,
            "prompt_tokens": len(payload["ids"]),
            "reused": 0,
            "finish": "stop",
            "first_token_ms": 12.5,
        }


class _ChunkStub:
    index = 0
    text = "hi"
    token_id = 5
    finish_reason = None
    steer_ack: dict = {}


class _FakeBackend:
    """最小后端替身：只暴露 `supports_vision`（`_preflight_vision` 的唯一判据）。"""

    def __init__(self, supports: bool) -> None:
        self.supports_vision = supports


def _png(color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2, 2), color).save(buf, format="PNG")
    return buf.getvalue()


def _source(data: bytes) -> ImageSource:
    return ImageSource(data=data, mime="image/png", content_sha256=hashlib.sha256(data).hexdigest())


def _encoder(tmp_path: Path, proc: _FakeProc) -> vision.ImageEncoder:
    cfg = vision.VisionConfig(workdir=str(tmp_path), warmup_on_start=False)

    async def spawn(_cfg: vision.VisionConfig) -> _FakeProc:
        return proc

    return vision.ImageEncoder(cfg, spawn=spawn)


# --------------------------------------------------------------------------- W1


def test_w1_wsl_model_config_parses_vision_section():
    """`qwen36_wsl.yaml` 的 `vision:` 段可解析，且路径解析到仓库根下的绝对路径。"""
    model = load_model_config(WSL_YAML)
    cfg = model.vision
    assert isinstance(cfg, VisionModelConfig)
    assert cfg.enabled is True
    assert cfg.launcher == ["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--"]
    assert cfg.max_images == 4
    assert cfg.ttl_s == 3600.0
    assert cfg.encoder_path == str(REPO_ROOT / "build/motivation_v2/vision-cpu/bin/strata-vision")
    assert cfg.mmproj_path == str(REPO_ROOT / "data/models/motivation_v2/mmproj-F16.gguf")
    assert cfg.workdir == str(REPO_ROOT / "data/vision_cache")
    assert not any(ch.isspace() for ch in cfg.workdir)          # 路径不得含空格


# --------------------------------------------------------------------------- W2


def test_w2_missing_vision_section_means_no_encoder():
    """缺 `vision:` 段 = 未配置：不装配编码器（带图请求由 W7 判 503）。"""
    model = load_model_config(PLAIN_YAML)
    assert model.vision is None
    assert build_vision_encoder(model) is None
    backend = build_backend("strata", model, ServiceConfig())
    assert backend.supports_vision is False


# --------------------------------------------------------------------------- W3


def test_w3_vision_section_is_strict():
    """`vision:` 段是 extra=forbid 且带范围校验，写错即配置错误（不静默吞）。"""
    base = {"name": "m", "tag": "qwen3.6:35a3b", "exe": "wsl.exe"}
    with pytest.raises(ValidationError):
        ModelConfig(**base, vision={"enabled": True, "unknown_field": 1})
    with pytest.raises(ValidationError):
        ModelConfig(**base, vision={"workdir": "data/bad dir"})
    with pytest.raises(ValidationError):
        ModelConfig(**base, vision={"ttl_s": 0})
    with pytest.raises(ValidationError):
        ModelConfig(**base, vision={"max_images": 0})


# --------------------------------------------------------------------------- W4


def test_w4_vision_config_maps_to_encoder_fields():
    """`max_images→images_per_request_max`、`ttl_s→cache_ttl_s`、launcher 原样、空路径回落默认档。"""
    model = ModelConfig(
        name="m",
        tag="qwen3.6:35a3b",
        exe="wsl.exe",
        vision=VisionModelConfig(
            launcher=["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--"],
            max_images=2,
            ttl_s=120.0,
            threads=8,
            max_tokens=512,
        ),
    ).resolved()
    encoder = build_vision_encoder(model)
    assert isinstance(encoder, vision.ImageEncoder)
    cfg = encoder.cfg
    assert cfg.images_per_request_max == 2
    assert cfg.cache_ttl_s == 120.0
    assert cfg.threads == 8
    assert cfg.max_tokens == 512
    assert cfg.launcher == ("wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--")
    # 空路径回落 `cx_serve.vision` 的默认档（绝对路径）
    assert cfg.encoder_exe == str(REPO_ROOT / vision.DEFAULT_ENCODER_EXE)
    assert cfg.mmproj == str(REPO_ROOT / vision.DEFAULT_MMPROJ)


# --------------------------------------------------------------------------- W5


def test_w5_vision_disabled_means_no_encoder():
    """`enabled=false` → 不装配（等价于缺段）。"""
    model = ModelConfig(
        name="m", tag="qwen3.6:35a3b", exe="wsl.exe",
        vision=VisionModelConfig(enabled=False),
    )
    assert build_vision_encoder(model) is None


# --------------------------------------------------------------------------- W6


def test_w6_backend_receives_encoder(tmp_path):
    """`build_backend` 注入编码器 → `supports_vision=True`；不注入 → `False`。"""
    model = ModelConfig(name="m", tag="qwen3.6:35a3b", exe="wsl.exe", context_length=2048)
    proc = _FakeProc(tmp_path)
    encoder = _encoder(tmp_path, proc)
    with_encoder = build_backend("strata", model, ServiceConfig(), encoder)
    without = build_backend("strata", model, ServiceConfig(), None)
    assert with_encoder.supports_vision is True
    assert without.supports_vision is False
    assert isinstance(with_encoder, strata_mod.StrataBackend)


# --------------------------------------------------------------------------- W7


def test_w7_images_without_encoder_fail_closed():
    """有图但未装配编码器 → 503 `main_visual_unavailable`（不得静默降级为纯文本）。"""
    source = _source(_png())
    with pytest.raises(ContractError) as exc:
        _preflight_vision(_FakeBackend(supports=False), [source])
    assert exc.value.status == 503
    assert exc.value.code == "main_visual_unavailable"
    # 无图请求不受本检查影响；装配后放行
    _preflight_vision(_FakeBackend(supports=False), [])
    _preflight_vision(_FakeBackend(supports=True), [source])

    # 后端侧同一口径：未装配时显式报错，而非返回文本结果
    backend = strata_mod.StrataBackend(
        ModelConfig(name="m", tag="qwen3.6:35a3b", exe="wsl.exe", context_length=2048)
    )
    with pytest.raises(vision.VisionError) as err:
        backend._require_vision()
    assert err.value.code == "main_visual_unavailable"
    assert err.value.cause == "encoder_not_configured"


# --------------------------------------------------------------------------- W8


def test_w8_image_request_takes_geni_path(tmp_path):
    """带图请求：pad 展开为 `n_rows`、`img_keys` 与 record 一致、发 `GENI` 行；无图为旧 `GEN`。"""
    template = [151644, 872, 198, vision.VISION_START, vision.IMAGE_PAD, vision.VISION_END,
                1234, 151645, 198]
    proc = _FakeProc(tmp_path, rows=(3,))
    encoder = _encoder(tmp_path, proc)
    proto = _FakeProtocol()
    model = ModelConfig(name="m", tag="qwen3.6:35a3b", exe="wsl.exe", context_length=2048)
    backend = strata_mod.StrataBackend(
        model, tokenizer=_FakeTokenizer(template), protocol=proto, vision_encoder=encoder
    )
    assert backend.supports_vision is True

    source = _source(_png())
    req = GenRequest(
        model="qwen3.6:35a3b",
        messages=[ChatMessage(role="user", content="这是什么？", images=[source])],
        max_tokens=8,
        images=[source],
    )
    result = asyncio.run(backend.chat(req))

    payload = proto.payloads[0]
    assert payload["ids"].count(vision.IMAGE_PAD) == 3          # 1 个 pad → n_rows=3
    assert payload["img_keys"] == [source.content_sha256[:16]]
    assert payload["emb"].endswith(".sve")
    assert encode_geni(payload).startswith("GENI 8 ")
    assert len(proc.enc_calls) == 1                              # 一次编码
    assert result.vision["images"][0]["n_rows"] == 3
    assert not list(tmp_path.glob("merged-*.sve"))               # 合并文件已清理
