"""T10 视觉接入单测（S1–S6；无引擎、无 GPU、无真实 `strata-vision`）。

用例与设计口径对齐 `.trae/specs/implement-motivation-affect-engine/contracts/design/t10_vision.md §9.1`
与 `contracts/runtime/vision_protocol.md`（draft-v2）：

| # | 用例 | 断言要点 |
|---|---|---|
| U1 | 旧字符串 content | 模板收到的 messages 与改动前逐字段相同（旧路径不引入任何新字段） |
| U2 | pad 展开 | 每图 1 个 pad → `n_rows` 个；散落 pad 保持字面量；多图按顺序 |
| U3 | 身份派生 | `handle == sha[:32]`、`key == handle[:16]`、64/32/16 hex |
| U4 | 归一化确定性 | 两个独立进程 sha256 相同；JPEG `Orientation=6` → PNG |
| U5 | 坏图 | 魔数不符 / base64 坏 → `image_invalid`，不产生 handle |
| U6 | 超大 | base64 超长 → `image_too_large` 且**未进入解码** |
| U7 | 多图 | 合并 SVE 两条 record + 2 个 `img_keys` + 6 条断言通过 |
| U8 | 超量 | 5 图 → `images_unsupported` |
| U9 | 缓存 | 同图两次 → 1 次 `ENC`、1 次命中、`encode_ms` 沿用非 0 |
| U10 | 分计 | `encode_ms` 只取 `OK` 第 5 字段；`startup_ms` 单列；冷/热态可区分 |
| U11 | `GENI` 行 | 行首/顶层 `img_keys`/单 token 路径；非法 hex、含空格路径 → `ValueError` |
| U12 | 主视觉失败码 | 编码器 `ERR` → `main_visual_unavailable`；无编码器 → 503 同码（不静默文本-only） |
| U13 | 发车前 6 条断言 | 逐条触发 `VisionError`（数量/hex/路径/pad/pad 结尾/上下文） |
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from cx_serve import vision
from cx_serve.app import _check_images, _check_messages, _collect_images, _preflight_vision
from cx_serve.backends import strata as strata_mod
from cx_serve.config import ModelConfig
from cx_serve.engine.line_protocol import encode_gen, encode_geni
from cx_serve.types import ChatMessage, GenRequest, ImageSource

from cx_steer.errors import ContractError

ROOT = Path(__file__).resolve().parents[1]

#: 模板实测形态（T2b 事实 §3.3）：每图恒 1 个 pad
_TEMPLATE_ONE_IMAGE = [151644, 872, 198, 248053, 248056, 248054, 1234, 151645, 198]
_TEMPLATE_TWO_IMAGE = [
    151644, 872, 198,
    248053, 248056, 248054, 1234,
    248053, 248056, 248054, 5678,
    151645, 198,
]


# --------------------------------------------------------------------------- 测试替身


class _FakeTokenizer:
    """记录模板入参的最小 tokenizer（不加载 transformers）。"""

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


class _FakeProc:
    """假 `strata-vision` 进程：按调用序给出 n_rows 并真的写出 SVE 文件。"""

    def __init__(
        self,
        workdir: Path,
        *,
        rows: tuple[int, ...] = (3,),
        startup_ms: float = 15000.0,
        ok_ms: float = 1786.0,
        err_cause: str = "",
    ) -> None:
        self.workdir = workdir
        self.n_embd = 2048
        self.startup_ms = startup_ms
        self.alive = True
        self.enc_calls: list[tuple[str, str]] = []
        self._rows = list(rows) or [3]
        self._ok_ms = float(ok_ms)
        self._err_cause = err_cause

    async def enc(self, image_rel: str, out_rel: str) -> tuple[int, int, int, float]:
        self.enc_calls.append((image_rel, out_rel))
        if self._err_cause:
            raise vision.vision_error(self._err_cause, "ERR cannot load the vision encoder")
        n_rows = self._rows[min(len(self.enc_calls) - 1, len(self._rows) - 1)]
        header = struct.pack("<5i", vision.SVE_MAGIC, n_rows, 1, n_rows, 2048)
        body = b"\x00" * (4 * n_rows * 2048)
        (self.workdir / out_rel).write_bytes(header + body)
        return n_rows, 1, n_rows, self._ok_ms

    async def quit(self) -> None:
        self.alive = False


def _make_png(color: tuple[int, int, int] = (10, 20, 30), size: tuple[int, int] = (2, 2)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_with_orientation(orientation: int = 6) -> bytes:
    from PIL import Image

    exif = Image.Exif()
    exif[0x0112] = orientation
    buf = io.BytesIO()
    Image.new("RGB", (6, 2), (200, 30, 30)).save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _source(data: bytes, mime: str = "image/png") -> ImageSource:
    sha = hashlib.sha256(data).hexdigest()
    return ImageSource(data=data, mime=mime, content_sha256=sha)


def _data_url(data: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _encoder(
    tmp_path: Path, proc: _FakeProc, *, ttl: float = 3600.0, lru: int = 64
) -> vision.ImageEncoder:
    cfg = vision.VisionConfig(
        workdir=str(tmp_path), cache_ttl_s=ttl, cache_lru_max=lru, warmup_on_start=False
    )

    async def spawn(_cfg: vision.VisionConfig) -> _FakeProc:
        return proc

    return vision.ImageEncoder(cfg, spawn=spawn)


def _backend(tokenizer, *, encoder=None) -> strata_mod.StrataBackend:  # noqa: ANN001
    model = ModelConfig(
        name="qwen36_test",
        tag="qwen3.6:35a3b",
        exe=Path("wsl.exe"),
        context_length=2048,
        n_streams=1,
        tokenizer="",
    )
    return strata_mod.StrataBackend(
        model, tokenizer=tokenizer, vision_encoder=encoder
    )


# --------------------------------------------------------------------------- U1


def test_u1_old_string_content_is_byte_equivalent():
    """旧字符串路径：模板收到的 messages 与改动前完全一致，且不做 pad 展开。"""
    tok = _FakeTokenizer([11, 22, 33])
    backend = _backend(tok)
    ids = backend._encode_prompt([ChatMessage(role="user", content="你好")])
    assert ids == [11, 22, 33]
    assert tok.template_calls == [[{"role": "user", "content": "你好"}]]
    # 无图请求不得引入 images 字段语义差异
    assert set(tok.template_calls[0][0]) == {"role", "content"}
    assert "images" not in tok.template_calls[0][0]


# --------------------------------------------------------------------------- U2


def test_u2_expand_image_pads_single_multi_and_stray_pad():
    """每图 1 个 pad → n_rows 个；散落 pad 保持字面量；多图按出现顺序消费。"""
    single = vision.expand_image_pads(_TEMPLATE_ONE_IMAGE, [3])
    assert single.count(vision.IMAGE_PAD) == 3
    assert len(single) == len(_TEMPLATE_ONE_IMAGE) - 1 + 3

    multi = vision.expand_image_pads(_TEMPLATE_TWO_IMAGE, [2, 4])
    assert multi.count(vision.IMAGE_PAD) == 6
    # 第一段 2 个、第二段 4 个（顺序不可错位）
    first_start = multi.index(vision.VISION_START)
    second_start = multi.index(vision.VISION_START, first_start + 1)
    assert multi[first_start + 1:first_start + 3] == [vision.IMAGE_PAD] * 2
    assert multi[second_start + 1:second_start + 5] == [vision.IMAGE_PAD] * 4

    # 散落 pad（无前置 vision_start）不被展开
    stray = [1, vision.IMAGE_PAD, 2, vision.VISION_START, vision.IMAGE_PAD, 3]
    assert vision.expand_image_pads(stray, [2]).count(vision.IMAGE_PAD) == 3


# --------------------------------------------------------------------------- U3


def test_u3_content_identity_derivation():
    """`content_sha256`(64) → `vision_handle`(32) → `engine_img_key`(16)，切法写死。"""
    payload = _make_png()
    sha, handle, key = vision.content_identity(payload)
    assert sha == hashlib.sha256(payload).hexdigest()
    assert handle == sha[:32] and key == handle[:16]
    assert vision.CONTENT_SHA256_RE.match(sha)
    assert vision.VISION_HANDLE_RE.match(handle)
    assert vision.IMG_KEY_RE.match(key)
    # 同输入两次必须完全相同（禁止用 embedding 浮点求 hash）
    assert vision.content_identity(payload) == (sha, handle, key)


# --------------------------------------------------------------------------- U4


def test_u4_normalize_is_deterministic_across_processes():
    """同 `(raw, mime)` 在独立进程得到逐字节相同输出；JPEG Orientation != 1 摆正转 PNG。"""
    raw = _jpeg_with_orientation(6)
    assert vision._jpeg_orientation(raw) == 6
    in_process, in_mime = vision.normalize_image(raw, "image/jpeg")
    assert in_mime == "image/png"

    code = (
        "import base64,hashlib,sys;"
        "from cx_serve.vision import normalize_image;"
        "raw=base64.b64decode(sys.argv[1]);"
        "b,m=normalize_image(raw,'image/jpeg');"
        "print(hashlib.sha256(b).hexdigest(), m)"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", code, base64.b64encode(raw).decode("ascii")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    other_sha, other_mime = proc.stdout.split()
    assert other_mime == in_mime
    assert other_sha == hashlib.sha256(in_process).hexdigest()

    # PNG 直通必须逐字节原样
    png = _make_png()
    assert vision.normalize_image(png, "image/png") == (png, "image/png")


# --------------------------------------------------------------------------- U5


def test_u5_bad_image_maps_to_image_invalid():
    """魔数不符 / base64 坏 / 空字节 → `image_invalid`（不产生 handle、不落 SVE）。"""
    with pytest.raises(vision.VisionError) as exc:
        vision.normalize_image(b"definitely not a png", "image/png")
    assert exc.value.code == "image_invalid" and exc.value.status == 400

    with pytest.raises(vision.VisionError) as exc2:
        vision.decode_data_url("data:image/png;base64,!!!!")
    assert exc2.value.code == "image_invalid"

    with pytest.raises(vision.VisionError) as exc3:
        vision.decode_data_url("https://example.com/a.png")
    assert exc3.value.code == "image_invalid"

    with pytest.raises(vision.VisionError) as exc4:
        vision.normalize_image(b"\x00\x01", "image/tga")
    assert exc4.value.code == "image_unsupported_type"


# --------------------------------------------------------------------------- U6


def test_u6_oversized_base64_rejected_before_decode(monkeypatch):
    """base64 长度预判：超限直接 `image_too_large`，不得先解码。"""
    assert vision.MAX_IMAGE_BYTES == 32 << 20
    assert vision.MAX_BASE64_CHARS == 44_739_244

    monkeypatch.setattr(vision, "MAX_BASE64_CHARS", 8)
    decoded: list[bytes] = []

    def _boom(*args, **kwargs):  # noqa: ANN002, ANN003
        decoded.append(b"called")
        raise AssertionError("超限时不得进入 base64 解码")

    monkeypatch.setattr(vision.base64, "b64decode", _boom)
    with pytest.raises(vision.VisionError) as exc:
        vision.decode_data_url("data:image/png;base64,AAAAAAAAAAAA")
    assert exc.value.code == "image_too_large"
    assert decoded == []


# --------------------------------------------------------------------------- U7


def test_u7_multi_image_merge_and_geni_assertions(tmp_path):
    """两张图 → 合并 SVE 两条 record、2 个 `img_keys`、6 条断言全通过。"""
    proc = _FakeProc(tmp_path, rows=(2, 5))
    encoder = _encoder(tmp_path, proc)

    async def run() -> tuple[list[vision.Encoded], Path, int]:
        encoded = await encoder.encode_many(
            [_source(_make_png((1, 2, 3))), _source(_make_png((4, 5, 6)))]
        )
        merged = await encoder.combined(encoded)
        return encoded, merged, merged.stat().st_size

    encoded, merged, total = asyncio.run(run())
    assert [e.n_rows for e in encoded] == [2, 5]
    raw = merged.read_bytes()
    first = struct.unpack("<5i", raw[:20])
    offset = 20 + 4 * 2 * 2048
    second = struct.unpack("<5i", raw[offset:offset + 20])
    assert first == (vision.SVE_MAGIC, 2, 1, 2, 2048)
    assert second == (vision.SVE_MAGIC, 5, 1, 5, 2048)
    assert total == 20 + 4 * 2 * 2048 + 20 + 4 * 5 * 2048
    assert vision.read_sve_header(encoded[0].sve_path)[1] == 2

    ids = vision.expand_image_pads(_TEMPLATE_TWO_IMAGE, [e.n_rows for e in encoded])
    stats = vision.check_geni_payload(
        ids=ids,
        img_keys=[e.img_key for e in encoded],
        n_rows=[e.n_rows for e in encoded],
        sve_path="/mnt/c/tmp/merged.sve",
        max_new=8,
        context_length=2048,
    )
    assert stats["records"] == 2 and stats["image_tokens"] == 7
    encoder.release(merged)
    assert not merged.exists()


def test_u7b_parts_order_preserved_by_app(tmp_path):
    """`_check_messages` 解析 parts 后，图顺序 = parts 顺序（决定 record / img_keys 顺序）。"""
    first, second = _make_png((7, 8, 9)), _make_png((9, 8, 7))
    body = {
        "model": "qwen3.6:35a3b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": _data_url(first)}},
                    {"type": "text", "text": "这是什么？"},
                    {"type": "image_url", "image_url": {"url": _data_url(second)}},
                ],
            }
        ],
    }
    messages = _check_messages(body)
    images = _collect_images(messages)
    assert len(images) == 2 and messages[0].content == "这是什么？"
    assert images[0].data == vision.normalize_image(first, "image/png")[0]
    assert images[1].data == vision.normalize_image(second, "image/png")[0]
    assert images[0].content_sha256 == hashlib.sha256(images[0].data).hexdigest()


# --------------------------------------------------------------------------- U8


def test_u8_too_many_images_rejected():
    """图数 > 4 → `images_unsupported`（400，生成前）；≤4 时正常返回。"""
    parts = [
        {"type": "image_url", "image_url": {"url": _data_url(_make_png((i, i, i)))}}
        for i in range(vision.IMAGES_PER_REQUEST_MAX + 1)
    ]
    with pytest.raises(ContractError) as exc:
        _check_images(parts)
    assert exc.value.code == "images_unsupported"
    assert exc.value.status == 400

    assert len(_check_images(parts[: vision.IMAGES_PER_REQUEST_MAX])) == (
        vision.IMAGES_PER_REQUEST_MAX
    )


# --------------------------------------------------------------------------- U9


def test_u9_cache_hit_does_not_re_encode(tmp_path):
    """同一张图两次 → 只下发 1 次 `ENC`；命中不计数、`encode_ms` 沿用非 0。"""
    proc = _FakeProc(tmp_path, rows=(3,), ok_ms=1786.0)
    encoder = _encoder(tmp_path, proc)
    source = _source(_make_png())

    async def run() -> tuple[vision.Encoded, vision.Encoded, bool]:
        first = await encoder.encode_one(source)
        second = await encoder.encode_one(source)
        return first, second, encoder.all_cached([source])

    first, second, cached = asyncio.run(run())
    assert len(proc.enc_calls) == 1
    assert encoder.counters["vision_encode_calls"] == 1
    assert encoder.counters["vision_cache_hits"] == 1
    assert encoder.counters["vision_encode_ok"] == 1
    assert second.handle == first.handle and second.sve_path == first.sve_path
    assert second.encode_ms == pytest.approx(1786.0)      # 命中沿用原值，不得写 0
    assert cached is True
    assert len(proc.enc_calls) == 1                       # all_cached 不唤醒


# --------------------------------------------------------------------------- U10


def test_u10_startup_and_encode_timed_separately(tmp_path):
    """`encode_ms` 只取 `OK` 第 5 字段；`startup_ms` 单列；冷/热态可区分。"""
    proc = _FakeProc(tmp_path, rows=(3,), startup_ms=15000.0, ok_ms=1786.0)
    encoder = _encoder(tmp_path, proc)

    async def run() -> tuple[vision.Encoded, vision.Encoded]:
        cold = await encoder.encode_one(_source(_make_png()))
        warm = await encoder.encode_one(_source(_make_png((1, 1, 1))))
        return cold, warm

    cold, warm = asyncio.run(run())
    assert cold.encode_ms == pytest.approx(1786.0)
    assert cold.startup_ms == pytest.approx(15000.0)
    assert cold.encoder_state == "cold"
    # 两者不得混计：encode_ms 远小于 startup_ms，且不相等
    assert cold.encode_ms != cold.startup_ms
    assert warm.startup_ms is None                        # 未重新 spawn → 无启动耗时
    assert warm.encoder_state == "warm"
    assert encoder.counters["vision_wakeups"] == 1


# --------------------------------------------------------------------------- U11


def test_u11_encode_geni_line_format():
    """`GENI <max_new> [k=v] img_keys=hex16,... <sve_path> ids`；非法项 → `ValueError`。"""
    payload = {
        "max_new": 8,
        "ids": [1, 2, 3],
        "sampling": {"temperature": 0.0, "top_p": 0.95},
        "emb": "/mnt/c/CX-S/data/vision_cache/merged.sve",
        "img_keys": ["8ce5152cfb9377dc"],
    }
    line = encode_geni(payload)
    assert line.startswith("GENI 8 ")
    words = line.split()
    assert "img_keys=8ce5152cfb9377dc" in words
    assert "/mnt/c/CX-S/data/vision_cache/merged.sve" in words
    assert words[-1] == "1,2,3"
    # `img_keys` 是顶层词，只能出现一次（禁止被塞进 sampling）
    assert line.count("img_keys=") == 1
    assert encode_geni({**payload, "sampling": {"img_keys": ["x"]}}).count("img_keys=") == 1

    # 无 emb → 直接抛（不许静默退回 GEN）
    with pytest.raises(ValueError):
        encode_geni({k: v for k, v in payload.items() if k != "emb"})
    # 非法 hex
    with pytest.raises(ValueError):
        encode_geni({**payload, "img_keys": ["XYZ"]})
    # 路径含空格
    with pytest.raises(ValueError):
        encode_geni({**payload, "emb": "/mnt/c/a b/merged.sve"})
    # 空 ids
    with pytest.raises(ValueError):
        encode_geni({**payload, "ids": []})
    # 既有 `GEN` 语义不变
    assert encode_gen({"max_new": 4, "ids": [7, 8]}).startswith("GEN 4 ")


# --------------------------------------------------------------------------- U12


def test_u12_main_visual_failure_codes(tmp_path):
    """主视觉失败：编码器 `ERR` → `main_visual_unavailable`；无编码器 → 503 同码（不静默文本-only）。"""
    proc = _FakeProc(tmp_path, err_cause="encoder_load_failed")
    encoder = _encoder(tmp_path, proc)

    async def run() -> None:
        await encoder.encode_one(_source(_make_png()))

    with pytest.raises(vision.VisionError) as exc:
        asyncio.run(run())
    assert exc.value.code == "main_visual_unavailable"
    assert exc.value.cause == "encoder_load_failed"
    assert exc.value.status == 503
    assert encoder.counters["vision_encode_errors"] == 1

    class _NoVision:
        supports_vision = False

    with pytest.raises(Exception) as exc2:
        _preflight_vision(_NoVision(), [_source(_make_png())])
    assert getattr(exc2.value, "code", "") == "main_visual_unavailable"
    assert getattr(exc2.value, "status", 0) == 503

    # 无图时 preflight 不拦
    _preflight_vision(_NoVision(), [])


# --------------------------------------------------------------------------- U13


def test_u13_six_preflight_assertions():
    """发车前 6 条断言逐条生效（任一失败即不发 `GENI`）。"""
    ids = vision.expand_image_pads(_TEMPLATE_ONE_IMAGE, [3])
    good = dict(
        ids=ids,
        img_keys=["a" * 16],
        n_rows=[3],
        sve_path="/mnt/c/x.sve",
        max_new=8,
        context_length=2048,
    )
    assert vision.check_geni_payload(**good)["image_tokens"] == 3

    cases = {
        "record_key_mismatch": {**good, "img_keys": ["a" * 16, "b" * 16]},
        "img_key_invalid": {**good, "img_keys": ["A" * 16]},
        "sve_path_invalid": {**good, "sve_path": "/mnt/c/a b.sve"},
        "pad_row_mismatch": {**good, "n_rows": [4]},
        "context_overflow": {**good, "max_new": 2048},
    }
    for cause, kwargs in cases.items():
        with pytest.raises(vision.VisionError) as exc:
            vision.check_geni_payload(**kwargs)
        assert exc.value.cause == cause, cause

    ends_with_image = list(_TEMPLATE_ONE_IMAGE)
    ends_with_image[-1] = vision.IMAGE_PAD
    with pytest.raises(vision.VisionError) as exc2:
        vision.check_geni_payload(
            **{**good, "ids": vision.expand_image_pads(ends_with_image, [3])}
        )
    assert exc2.value.cause == "prompt_ends_with_image"


# --------------------------------------------------------------------------- S5 后端分支


class _FakeProtocol:
    """假行协议：只记录发车负载并回一个 `DONE`。"""

    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def request(self, req_id, payload, on_token=None):  # noqa: ANN001
        self.payloads.append(dict(payload))
        if on_token is not None:
            await on_token(TokenChunkStub())
        return {
            "made": 1,
            "prompt_tokens": len(payload["ids"]),
            "reused": 0,
            "finish": "stop",
            "first_token_ms": 12.5,
        }


class TokenChunkStub:
    index = 0
    text = "hi"
    token_id = 5
    finish_reason = None
    steer_ack: dict = {}


def test_u14_backend_image_branch_emits_geni_and_releases_merge(tmp_path):
    """后端带图分支：发 `GENI`（含 emb/img_keys）、填 `GenResult.vision`、删合并文件；
    无图分支仍是旧 `GEN` 负载（无 `emb`）且 `vision == {}`。"""
    proc = _FakeProc(tmp_path, rows=(3,))
    encoder = _encoder(tmp_path, proc)
    tok = _FakeTokenizer(_TEMPLATE_ONE_IMAGE)
    proto = _FakeProtocol()
    model = ModelConfig(
        name="qwen36_test",
        tag="qwen3.6:35a3b",
        exe=Path("wsl.exe"),
        context_length=2048,
        n_streams=1,
    )
    backend = strata_mod.StrataBackend(
        model, tokenizer=tok, protocol=proto, vision_encoder=encoder
    )
    assert backend.supports_vision is True

    source = _source(_make_png())
    vision_req = GenRequest(
        model="qwen3.6:35a3b",
        messages=[ChatMessage(role="user", content="这是什么？", images=[source])],
        max_tokens=8,
        images=[source],
    )
    result = asyncio.run(backend.chat(vision_req))

    payload = proto.payloads[0]
    assert payload["emb"] and payload["img_keys"] and payload["img_keys"][0] == source.content_sha256[:16]
    line = encode_geni(payload)
    assert line.startswith("GENI 8 ")
    assert payload["ids"].count(vision.IMAGE_PAD) == 3          # 1 个 pad 展开为 n_rows=3
    assert result.prompt_tokens == len(payload["ids"])
    assert result.vision["images"][0]["n_rows"] == 3
    assert result.vision["images"][0]["encoder_state"] == "cold"
    assert result.vision["t1_source"] == "pp_proxy"
    assert not list(tmp_path.glob("merged-*.sve"))              # 合并文件已在 finally 删除

    plain = GenRequest(
        model="qwen3.6:35a3b",
        messages=[ChatMessage(role="user", content="你好")],
        max_tokens=8,
    )
    plain_result = asyncio.run(backend.chat(plain))
    plain_payload = proto.payloads[1]
    assert "emb" not in plain_payload and "img_keys" not in plain_payload
    assert encode_gen(plain_payload).startswith("GEN 8 ")
    assert plain_result.vision == {}
