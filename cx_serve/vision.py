"""视觉编码适配层（唯一编码器入口：`backends/` 不直接 spawn 进程，`app.py` 不碰 SVE 字节）。

分两块：

1. **纯函数**（无 I/O、可单测）：`normalize_image` / `content_identity` /
   `expand_image_pads` / `build_geni_payload` / `check_geni_payload` / `merge_sve`。
2. **`ImageEncoder`**：持 `strata-vision` 常驻进程、SVE 落盘缓存（TTL + LRU + `in_flight`）
   与计数口径。

契约来源（只引用不改）：
- `.trae/specs/implement-motivation-affect-engine/contracts/runtime/vision_protocol.md`（draft-v2）
- `.trae/specs/implement-motivation-affect-engine/contracts/design/t10_vision.md`（S1–S6）
- `.trae/documents/20261212_模块0_动机v2_T2b真机事实.md`（F1～F5、D1～D3）

真机事实约束（写死在实现里，不得改口径）：
- 模板**每图恒 1 个 `image_pad`**（F3）→ 服务侧必须把该 pad 展开为 `n_rows` 个；
- `encode_ms` **只**取 `OK` 行第 5 字段，`startup_ms`（spawn→READY，实测 14.6–16.3 s）单列（F1）；
- `n_rows` 依赖编码器构建（D1：shapes 原图 260，240 只对 640×384 成立）→ **禁止硬编码**；
- 编码与生成必须串行：`ImageEncoder.io_lock` 由后端在「编码 → 合并 → 写 GENI」同一临界区内持有。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import logging
import re
import struct
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Sequence

from cx_steer.errors import ContractError

from .config import REPO_ROOT, resolve_path

LOG = logging.getLogger("cx_serve.vision")

# --------------------------------------------------------------------------- 常量

#: SVE 文件魔数（`"SVE1"` 小端；`q36_engine.cu` 按 int32[5] 读头）
SVE_MAGIC = 0x31455653
#: SVE 头长度（5 个 int32）
SVE_HEADER_BYTES = 20

#: Qwen3.6 模板中的图像三连 token（T2b 事实 §3.3 实测）
VISION_START = 248053
IMAGE_PAD = 248056
VISION_END = 248054

#: 单图原始字节上限（vendor `IMAGE_URL_MAX = 32 << 20`，`server.py:3305`）
MAX_IMAGE_BYTES = 32 << 20
#: 单图 base64 长度上限（`ceil(33554432/3)*4`），用于**解码前**拒绝
MAX_BASE64_CHARS = 44_739_244
#: 每请求图数上限（草案值，待冻结 U5）
IMAGES_PER_REQUEST_MAX = 4
#: 每请求 image token 上限（草案值，待冻结 U5）
TOTAL_IMAGE_TOKENS_MAX = 1024

#: 字节直通的 MIME
DIRECT_MIMES: tuple[str, ...] = ("image/png", "image/jpeg", "image/bmp", "image/gif")
#: 需要解码后转 PNG 的 MIME
CONVERT_MIMES: tuple[str, ...] = ("image/webp", "image/tiff", "image/avif")

#: `engine_img_key`（64 bit）正则
IMG_KEY_RE = re.compile(r"^[0-9a-f]{16}$")
#: `vision_handle` 正则
VISION_HANDLE_RE = re.compile(r"^[0-9a-f]{32}$")
#: `content_sha256` 正则
CONTENT_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
#: `data:` URL（本层只接受 data，见 `vision_protocol.md §1.2`）
DATA_URL_RE = re.compile(r"^data:(?P<mime>[\w.+-]+/[\w.+-]+);base64,(?P<payload>[A-Za-z0-9+/=]+)$")

#: 推理侧默认档位（`configs/models/*.yaml` 的 `vision:` 段缺失时按此补全，rules-0 §三 `auto_init`）
DEFAULT_ENCODER_EXE = "build/motivation_v2/vision-cpu/bin/strata-vision"
DEFAULT_MMPROJ = "data/models/motivation_v2/mmproj-F16.gguf"
DEFAULT_WORKDIR = "data/vision_cache"


# --------------------------------------------------------------------------- 异常


class VisionError(ContractError):
    """主视觉链失败（`main_visual_unavailable` 组）。

    `cause` 是机器可读的细分原因（审计用），`code` 是 `contracts/core/errors.md` 的码；
    上层（`app.py`）不吞异常，`ContractError` 直接按 `status` 返回。
    """

    def __init__(
        self,
        message: str,
        *,
        cause: str = "",
        code: str = "main_visual_unavailable",
        status: int = 503,
    ) -> None:
        super().__init__(message, status=status, code=code)
        self.cause = cause or code


#: `cause` → (码, HTTP 状态)。生成前可判定的走 4xx，编码器/引擎侧走 5xx。
_CAUSE_STATUS: dict[str, tuple[str, int]] = {
    "image_invalid": ("image_invalid", 400),
    "image_too_large": ("image_too_large", 400),
    "image_unsupported_type": ("image_unsupported_type", 400),
    "images_unsupported": ("images_unsupported", 400),
    "over_token_limit": ("main_visual_unavailable", 400),
    "context_overflow": ("main_visual_unavailable", 400),
    "pad_row_mismatch": ("main_visual_unavailable", 400),
    "prompt_ends_with_image": ("main_visual_unavailable", 400),
    "record_key_mismatch": ("main_visual_unavailable", 400),
    "img_key_invalid": ("main_visual_unavailable", 400),
    "sve_path_invalid": ("main_visual_unavailable", 400),
    "chat_template_failed": ("main_visual_unavailable", 503),
    "encoder_not_configured": ("main_visual_unavailable", 503),
    "encoder_load_failed": ("main_visual_unavailable", 503),
    "encoder_read_failed": ("main_visual_unavailable", 503),
    "encoder_died": ("main_visual_unavailable", 503),
    "encoder_timeout": ("main_visual_unavailable", 503),
    "encoder_error": ("main_visual_unavailable", 503),
    "encoder_output_missing": ("main_visual_unavailable", 503),
    "pillow_missing": ("image_invalid", 400),
    "handle_expired": ("vision_handle_expired", 409),
}


def vision_error(cause: str, message: str = "") -> VisionError:
    """按 `cause` 构造带稳定码/状态的 `VisionError`。"""
    code, status = _CAUSE_STATUS.get(cause, ("main_visual_unavailable", 503))
    text = message or f"主视觉不可用（{cause}）"
    return VisionError(text, cause=cause, code=code, status=status)


def _cause_from_encoder_line(line: str) -> str:
    """编码器 `ERR` 原文 → `cause`（口径见 `t10_vision.md §3.2` 错误映射表）。"""
    low = line.lower()
    if "cannot load the vision encoder" in low:
        return "encoder_load_failed"
    if "cannot read the image" in low:
        return "encoder_read_failed"
    if "over the limit" in low:
        return "over_token_limit"
    return "encoder_error"


# --------------------------------------------------------------------------- 配置


@dataclass(frozen=True)
class VisionConfig:
    """视觉编码器档位（缺段自动补全；`resolved()` 把相对路径按仓库根解析）。"""

    encoder_exe: str = DEFAULT_ENCODER_EXE
    mmproj: str = DEFAULT_MMPROJ
    workdir: str = DEFAULT_WORKDIR
    #: 启动前缀（WSL 档需 `["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--"]`）
    launcher: tuple[str, ...] = ()
    threads: int = 16
    max_tokens: int = 300
    use_gpu: bool = False
    cache_ttl_s: float = 3600.0
    cache_lru_max: int = 64
    warmup_on_start: bool = True
    images_per_request_max: int = IMAGES_PER_REQUEST_MAX
    total_image_tokens_max: int = TOTAL_IMAGE_TOKENS_MAX
    startup_timeout_s: float = 180.0
    encode_timeout_s: float = 300.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "VisionConfig":
        """`vision:` 段 → 配置；缺字段按默认值补全（**不得**因缺段崩服务）。"""
        if not data:
            return cls()
        launcher = data.get("launcher") or ()
        if isinstance(launcher, str):
            launcher = (launcher,)
        return cls(
            encoder_exe=str(data.get("encoder_exe") or DEFAULT_ENCODER_EXE),
            mmproj=str(data.get("mmproj") or DEFAULT_MMPROJ),
            workdir=str(data.get("workdir") or DEFAULT_WORKDIR),
            launcher=tuple(str(x) for x in launcher),
            threads=int(data.get("threads") or 16),
            max_tokens=int(data.get("max_tokens") or 300),
            use_gpu=bool(data.get("use_gpu", False)),
            cache_ttl_s=float(data.get("cache_ttl_s") or 3600.0),
            cache_lru_max=int(data.get("cache_lru_max") or 64),
            warmup_on_start=bool(data.get("warmup_on_start", True)),
            images_per_request_max=int(
                data.get("images_per_request_max") or IMAGES_PER_REQUEST_MAX
            ),
            total_image_tokens_max=int(
                data.get("total_image_tokens_max") or TOTAL_IMAGE_TOKENS_MAX
            ),
            startup_timeout_s=float(data.get("startup_timeout_s") or 180.0),
            encode_timeout_s=float(data.get("encode_timeout_s") or 300.0),
        )

    def resolved(self) -> "VisionConfig":
        """相对路径按仓库根解析为绝对路径；`launcher` 原样保留。"""
        return VisionConfig(
            encoder_exe=str(resolve_path(self.encoder_exe)),
            mmproj=str(resolve_path(self.mmproj)),
            workdir=str(resolve_path(self.workdir)),
            launcher=self.launcher,
            threads=int(self.threads),
            max_tokens=int(self.max_tokens),
            use_gpu=bool(self.use_gpu),
            cache_ttl_s=float(self.cache_ttl_s),
            cache_lru_max=int(self.cache_lru_max),
            warmup_on_start=bool(self.warmup_on_start),
            images_per_request_max=int(self.images_per_request_max),
            total_image_tokens_max=int(self.total_image_tokens_max),
            startup_timeout_s=float(self.startup_timeout_s),
            encode_timeout_s=float(self.encode_timeout_s),
        )

    @property
    def workdir_path(self) -> Path:
        return Path(self.workdir)


def wsl_path(path: Path | str) -> str:
    """Windows 绝对路径 → WSL 可见路径（`C:\\a\\b` → `/mnt/c/a/b`）；已是 POSIX 则原样。"""
    text = str(path)
    if text.startswith("/"):
        return text
    p = Path(text)
    drive = p.drive.rstrip(":").lower()
    if not drive:
        return text.replace("\\", "/")
    rest = p.as_posix().split(":", 1)[1].lstrip("/")
    return f"/mnt/{drive}/{rest}"


# --------------------------------------------------------------------------- 归一化


def _jpeg_orientation(raw: bytes) -> int:
    """读 JPEG 的 EXIF Orientation（缺失/解析失败 → 1）。纯 stdlib，不依赖 Pillow。"""
    if not raw.startswith(b"\xff\xd8"):
        return 1
    i, n = 2, len(raw)
    while i + 4 <= n:
        if raw[i] != 0xFF:
            return 1
        marker = raw[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xDA:                       # SOS：之后是压缩数据，不再有 IFD
            return 1
        seg_len = int.from_bytes(raw[i + 2:i + 4], "big")
        if seg_len < 2:
            return 1
        if marker == 0xE1 and raw[i + 4:i + 10] == b"Exif\x00\x00":
            return _tiff_orientation(raw[i + 10:i + 2 + seg_len])
        i += 2 + seg_len
    return 1


def _tiff_orientation(tiff: bytes) -> int:
    if len(tiff) < 8:
        return 1
    if tiff[:2] == b"II":
        order = "little"
    elif tiff[:2] == b"MM":
        order = "big"
    else:
        return 1
    ifd = int.from_bytes(tiff[4:8], order)
    if ifd + 2 > len(tiff):
        return 1
    count = int.from_bytes(tiff[ifd:ifd + 2], order)
    pos = ifd + 2
    for _ in range(count):
        if pos + 12 > len(tiff):
            return 1
        if int.from_bytes(tiff[pos:pos + 2], order) == 0x0112:
            return int.from_bytes(tiff[pos + 8:pos + 10], order) or 1
        pos += 12
    return 1


_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/bmp": (b"BM",),
}


def _check_signature(raw: bytes, mime: str) -> None:
    """直通档只验魔数（不解码）：不是该格式 → `image_invalid`。"""
    expect = _SIGNATURES.get(mime)
    if expect and not any(raw.startswith(sig) for sig in expect):
        raise vision_error("image_invalid", f"字节不是合法的 {mime}（魔数不匹配）")


def _to_png_bytes(img: Any) -> bytes:
    """把 Pillow 图像写成**确定性** PNG（RGB/RGBA、无 ICC/EXIF/时间戳/软件版本）。

    只由 `_reencode_png` 调用（那里已保证 Pillow 可导入）。
    """
    if img.mode not in ("RGB", "RGBA", "L", "LA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    clean = img.copy()
    clean.info = {}                      # strip ICC / EXIF / dpi / text：输出必须确定性
    buf = io.BytesIO()
    clean.save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def normalize_image(raw: bytes, mime: str) -> tuple[bytes, str]:
    """原始字节 + MIME → 归一化字节 + MIME（`vision_protocol.md §2`）。

    - `png/jpeg/bmp/gif` 直通（JPEG 仅在 `Orientation != 1` 时摆正并转 PNG）；
    - `webp/tiff/avif` 解码后转 PNG；
    - 输出必须**确定性**：同 `(raw, mime)` 在任意进程得到逐字节相同的结果（strip metadata）。
    """
    key = (mime or "").split(";")[0].strip().lower()
    if not raw:
        raise vision_error("image_invalid", "图片字节为空")
    if key in DIRECT_MIMES:
        _check_signature(raw, key)
        if key != "image/jpeg" or _jpeg_orientation(raw) == 1:
            return bytes(raw), key
        return _reencode_png(raw), "image/png"
    if key in CONVERT_MIMES:
        return _reencode_png(raw), "image/png"
    raise vision_error("image_unsupported_type", f"MIME 不在白名单: {mime!r}")


def _reencode_png(raw: bytes) -> bytes:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover - 部署缺 Pillow 时明确失败，不静默直通
        raise vision_error("pillow_missing", "缺少 Pillow：无法转码该图像格式") from exc
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            opened.load()
            fixed = ImageOps.exif_transpose(opened)
            return _to_png_bytes(fixed)
    except VisionError:
        raise
    except Exception as exc:  # noqa: BLE001 - 解码失败统一 image_invalid
        raise vision_error("image_invalid", f"图像解码失败: {exc}") from exc


def content_identity(normalized: bytes) -> tuple[str, str, str]:
    """归一化字节 → `(content_sha256, vision_handle, engine_img_key)`。

    长度/切法写死（`vision_protocol.md §3`）：64 hex → 32 hex → 16 hex（= 引擎 `strtoull` 的 uint64）。
    **禁止**用 embedding 浮点求 hash（那是引擎退化路径，重编码后缓存永久失效）。
    """
    content_sha256 = hashlib.sha256(normalized).hexdigest()
    vision_handle = content_sha256[:32]
    engine_img_key = vision_handle[:16]
    return content_sha256, vision_handle, engine_img_key


# --------------------------------------------------------------------------- pad / payload


def count_image_slots(ids: Sequence[int]) -> int:
    """图位数（"紧跟 `<|vision_start|>` 的那个 `<|image_pad|>`"的组数）。"""
    seq = [int(t) for t in ids]
    return sum(
        1
        for i, tok in enumerate(seq[:-1])
        if tok == VISION_START and seq[i + 1] == IMAGE_PAD
    )


def count_image_pads(ids: Sequence[int]) -> int:
    """图位 pad **token 总数**：展开前 = 图数（模板每图恒 1 个），展开后 = `Σ n_rows`。

    散落在文本里的 `<|image_pad|>`（前面没有 `<|vision_start|>`）不计入。
    """
    seq = [int(t) for t in ids]
    total = 0
    i = 0
    while i < len(seq) - 1:
        if seq[i] == VISION_START and seq[i + 1] == IMAGE_PAD:
            j = i + 1
            while j < len(seq) and seq[j] == IMAGE_PAD:
                j += 1
            total += j - (i + 1)
            i = j
            continue
        i += 1
    return total


def expand_image_pads(ids: Sequence[int], n_rows: Sequence[int]) -> list[int]:
    """把每张图的 1 个 `<|image_pad|>` 展开为 `n_rows` 个（F3：模板每图恒 1 个 pad）。

    - 只展开紧跟 `248053` 的那个 `248056`；用户文本里的散落 pad 保持字面量；
    - 多图按出现顺序消费 `n_rows`；
    - 展开数与 `n_rows` 数量不符 / `n_rows < 1` → `pad_row_mismatch`（**不做尽力而为**）。
    """
    rows = [int(n) for n in n_rows]
    seq = [int(t) for t in ids]
    out: list[int] = []
    used = 0
    i = 0
    while i < len(seq):
        tok = seq[i]
        if tok == VISION_START and i + 1 < len(seq) and seq[i + 1] == IMAGE_PAD:
            if used >= len(rows):
                raise vision_error(
                    "pad_row_mismatch",
                    f"模板有 {used + 1} 个图位，但只给了 {len(rows)} 个 n_rows",
                )
            n = rows[used]
            if n < 1:
                raise vision_error("pad_row_mismatch", f"n_rows[{used}]={n} 非正")
            out.append(tok)
            out.extend([IMAGE_PAD] * n)
            used += 1
            i += 2
            continue
        out.append(tok)
        i += 1
    if used != len(rows):
        raise vision_error(
            "pad_row_mismatch",
            f"模板只给了 {used} 个图位，但 n_rows 有 {len(rows)} 个（展开数必须相等）",
        )
    return out


def build_geni_payload(
    req: Any,
    ids: Sequence[int],
    *,
    sve_path: Path | str,
    img_keys: Sequence[str],
) -> dict[str, Any]:
    """带图请求的 `GENI` 负载（`img_keys` 是**顶层**字段，禁止进 `sampling`）。"""
    return {
        "max_new": int(getattr(req, "max_tokens", 0) or 0),
        "ids": [int(t) for t in ids],
        "sampling": {
            "temperature": float(getattr(req, "temperature", 0.0) or 0.0),
            "top_p": float(getattr(req, "top_p", 1.0) or 1.0),
        },
        "emb": str(sve_path),
        "img_keys": [str(k) for k in img_keys],
    }


def check_geni_payload(
    *,
    ids: Sequence[int],
    img_keys: Sequence[str],
    n_rows: Sequence[int],
    sve_path: Path | str,
    max_new: int,
    context_length: int = 0,
    total_image_tokens_max: int = TOTAL_IMAGE_TOKENS_MAX,
) -> dict[str, int]:
    """发 `GENI` 前的 6 条硬校验（任一失败即不发车，抛 `VisionError`）。

    1. `len(img_keys) == record 数（= len(n_rows)）`；
    2. `img_keys` 全为 16 位小写 hex；
    3. `sve_path` 非空且不含空白（引擎按空格切分）；
    4. `Σ n_rows == 展开后 pad 数`；
    5. 提示不以图结尾（`q36_engine.cu:5082`）；
    6. `len(ids) + max_new ≤ context_length`，且 `Σ n_rows ≤ total_image_tokens_max`。
    """
    rows = [int(n) for n in n_rows]
    keys = [str(k) for k in img_keys]
    if len(keys) != len(rows):
        raise vision_error(
            "record_key_mismatch",
            f"img_keys {len(keys)} 个 ≠ SVE record {len(rows)} 个",
        )
    for key in keys:
        if not IMG_KEY_RE.match(key):
            raise vision_error("img_key_invalid", f"img_key 非法（需 16 位小写 hex）: {key!r}")
    path_text = str(sve_path)
    if not path_text or any(ch.isspace() for ch in path_text):
        raise vision_error("sve_path_invalid", f"SVE 路径为空或含空白: {path_text!r}")
    pads = count_image_pads(ids)
    image_tokens = sum(rows)
    if pads != image_tokens:
        raise vision_error(
            "pad_row_mismatch",
            f"展开后 pad 数 {pads} ≠ Σ n_rows {image_tokens}",
        )
    seq = [int(t) for t in ids]
    if seq and seq[-1] in (IMAGE_PAD, VISION_END):
        raise vision_error("prompt_ends_with_image", "提示不得以图结尾")
    prompt_tokens = len(seq)
    if total_image_tokens_max and image_tokens > int(total_image_tokens_max):
        raise vision_error(
            "over_token_limit",
            f"本轮 image token {image_tokens} 超过上限 {total_image_tokens_max}（禁止截断）",
        )
    if context_length and prompt_tokens + int(max_new) > int(context_length):
        raise vision_error(
            "context_overflow",
            f"prompt {prompt_tokens} + max_new {int(max_new)} 超过 context_length {context_length}",
        )
    return {
        "prompt_tokens": prompt_tokens,
        "image_tokens": image_tokens,
        "pad_tokens": pads,
        "records": len(rows),
    }


# --------------------------------------------------------------------------- SVE 文件


def read_sve_header(path: Path | str) -> tuple[int, int, int, int, int]:
    """读 SVE 头 `(magic, n_rows, nx, ny, n_embd)`；长度不足即报错。"""
    data = Path(path).read_bytes()
    if len(data) < SVE_HEADER_BYTES:
        raise vision_error("encoder_output_missing", f"SVE 文件过短: {path}")
    return struct.unpack("<5i", data[:SVE_HEADER_BYTES])


def merge_sve(parts: Sequence[Path | str], out: Path | str) -> int:
    """按 parts 顺序**原样拼接**各图 SVE（每条自带 5-int32 头）；返回总字节数。"""
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with target.open("wb") as fh:
        for part in parts:
            data = Path(part).read_bytes()
            if len(data) < SVE_HEADER_BYTES:
                raise vision_error("encoder_output_missing", f"SVE 文件过短: {part}")
            fh.write(data)
            total += len(data)
    return total


# --------------------------------------------------------------------------- 编码器进程


class _VisionProc:
    """一个 `strata-vision` 子进程（`ENC` 严格一问一答，不流水线并发）。"""

    def __init__(self, proc: asyncio.subprocess.Process, cfg: VisionConfig) -> None:
        self._proc = proc
        self.cfg = cfg
        self.n_embd = 0
        self.startup_ms = 0.0
        self._lock = asyncio.Lock()
        self._stderr_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def alive(self) -> bool:
        return self._proc.returncode is None and not self._closed

    async def wait_ready(self, spawn_started: float) -> None:
        """等 `READY <n_embd> own`；超时/EOF 抛 `VisionError`。"""
        try:
            while True:
                raw = await asyncio.wait_for(
                    self._proc.stdout.readline() if self._proc.stdout else _eof(),
                    timeout=self.cfg.startup_timeout_s,
                )
                if not raw:
                    raise vision_error("encoder_load_failed", "编码器未 READY 就退出")
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("READY"):
                    words = line.split()
                    self.n_embd = int(words[1]) if len(words) > 1 and words[1].isdigit() else 0
                    self.startup_ms = round((time.perf_counter() - spawn_started) * 1000.0, 3)
                    self._stderr_task = asyncio.get_running_loop().create_task(
                        self._drain_stderr()
                    )
                    return
                if line.startswith("ERR"):
                    raise vision_error(_cause_from_encoder_line(line), line)
                LOG.debug("strata-vision: %s", line)
        except asyncio.TimeoutError:
            raise vision_error(
                "encoder_timeout",
                f"编码器 {self.cfg.startup_timeout_s:.0f}s 内未 READY",
            ) from None

    async def enc(self, image_rel: str, out_rel: str) -> tuple[int, int, int, float]:
        """`ENC <image_rel> <out_rel>` → `(n_rows, nx, ny, encode_ms)`。"""
        async with self._lock:
            if not self.alive or self._proc.stdin is None or self._proc.stdout is None:
                raise vision_error("encoder_died", "编码器进程不可写")
            line = f"ENC {image_rel} {out_rel}\n"
            try:
                self._proc.stdin.write(line.encode("utf-8"))
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise vision_error("encoder_died", f"写编码器管道失败: {exc}") from exc
            try:
                raw = await asyncio.wait_for(
                    self._proc.stdout.readline(), timeout=self.cfg.encode_timeout_s
                )
            except asyncio.TimeoutError:
                raise vision_error(
                    "encoder_timeout",
                    f"编码 {image_rel} 超过 {self.cfg.encode_timeout_s:.0f}s",
                ) from None
            if not raw:
                raise vision_error("encoder_died", "编码器在 ENC 期间退出")
            text = raw.decode("utf-8", "replace").strip()
            words = text.split()
            if words and words[0] == "OK" and len(words) >= 5:
                return int(words[1]), int(words[2]), int(words[3]), float(words[4])
            if words and words[0] == "ERR":
                raise vision_error(_cause_from_encoder_line(text), text)
            raise vision_error("encoder_error", f"无法解析编码器应答: {text!r}")

    async def _drain_stderr(self) -> None:
        proc = self._proc
        if proc.stderr is None:
            return
        while True:
            try:
                raw = await proc.stderr.readline()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                break
            if not raw:
                break
            LOG.debug("strata-vision[stderr]: %s", raw.decode("utf-8", "replace").rstrip())

    async def quit(self, grace_s: float = 3.0) -> None:
        if self._closed:
            return
        self._closed = True
        task = self._stderr_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self._proc.returncode is None:
            with contextlib.suppress(Exception):
                if self._proc.stdin is not None:
                    self._proc.stdin.write(b"QUIT\n")
                    await self._proc.stdin.drain()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._proc.wait(), timeout=grace_s)
        if self._proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._proc.terminate()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)


async def _eof() -> bytes:  # pragma: no cover - 仅在 stdout 缺失时兜底
    return b""


def _cmd_path(value: str, launcher: Sequence[str]) -> str:
    """把配置里的编码器/mmproj 路径转成启动参数形态（WSL 档转 `/mnt/x/...`）。"""
    text = str(value)
    is_posix = text.startswith("/")
    uses_wsl = bool(launcher) and str(launcher[0]).lower().endswith("wsl.exe")
    if uses_wsl:
        return text if is_posix else wsl_path(resolve_path(text))
    return text if is_posix else str(resolve_path(text))


async def spawn_vision_process(cfg: VisionConfig) -> _VisionProc:
    """spawn `strata-vision` 并等 `READY`（不发 `ENC`）。"""
    cfg = cfg.resolved()
    workdir = cfg.workdir_path
    workdir.mkdir(parents=True, exist_ok=True)
    argv = [*[str(x) for x in cfg.launcher]]
    argv += [
        _cmd_path(cfg.encoder_exe, cfg.launcher),
        "--mmproj",
        _cmd_path(cfg.mmproj, cfg.launcher),
        "--threads",
        str(int(cfg.threads)),
        "--max-tokens",
        str(int(cfg.max_tokens)),
    ]
    if cfg.use_gpu:
        argv.append("--gpu")
    started = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(workdir),
        )
    except (OSError, ValueError) as exc:
        raise vision_error("encoder_load_failed", f"无法启动 strata-vision: {exc}") from exc
    handle = _VisionProc(proc, cfg)
    try:
        await handle.wait_ready(started)
    except Exception:
        await handle.quit()
        raise
    return handle


# --------------------------------------------------------------------------- 编码结果


@dataclass(frozen=True)
class Encoded:
    """单图编码结果（`GenResult.vision.images[i]` 的真相源）。"""

    handle: str                    # vision_handle（32 hex）
    content_sha256: str            # 64 hex
    img_key: str                   # engine_img_key（16 hex）
    sve_path: Path                 # 单图 SVE（引擎可见路径由 `ImageEncoder.engine_path` 给出）
    n_rows: int
    nx: int
    ny: int
    sve_bytes: int
    encode_ms: float               # 只含编码（`OK` 第 5 字段）
    startup_ms: float | None = None  # 仅本次 spawn 时有值
    encoder_state: str = "warm"    # "warm" | "cold"

    def as_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "content_sha256": self.content_sha256,
            "img_key": self.img_key,
            "n_rows": int(self.n_rows),
            "nx": int(self.nx),
            "ny": int(self.ny),
            "sve_bytes": int(self.sve_bytes),
            "encode_ms": float(self.encode_ms),
            "encoder_state": self.encoder_state,
        }


@dataclass
class _Entry:
    handle: str
    content_sha256: str
    img_key: str
    sve_path: Path
    n_rows: int
    nx: int
    ny: int
    sve_bytes: int
    encode_ms: float
    created_at: float
    last_used: float = field(default=0.0)

    def to_encoded(self, *, startup_ms: float | None, encoder_state: str) -> Encoded:
        return Encoded(
            handle=self.handle,
            content_sha256=self.content_sha256,
            img_key=self.img_key,
            sve_path=self.sve_path,
            n_rows=self.n_rows,
            nx=self.nx,
            ny=self.ny,
            sve_bytes=self.sve_bytes,
            encode_ms=self.encode_ms,
            startup_ms=startup_ms,
            encoder_state=encoder_state,
        )


# --------------------------------------------------------------------------- 编码器


class ImageEncoder:
    """`strata-vision` 常驻编码器 + SVE 缓存（TTL/LRU/`in_flight`）。

    计数口径（`vision_protocol.md §8.2`）：
    `vision_encode_calls` 只在真正下发 `ENC` 时自增；缓存命中**不得**计数，
    也不得为计数而"假唤醒"。
    """

    def __init__(
        self,
        cfg: VisionConfig | None = None,
        *,
        spawn: Callable[[VisionConfig], Awaitable[Any]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cfg = (cfg or VisionConfig()).resolved()
        self._spawn = spawn or spawn_vision_process
        self._clock = clock
        self._proc: _VisionProc | None = None
        self._proc_ready = False
        self._spawn_lock = asyncio.Lock()
        self._cache: dict[str, _Entry] = {}
        self._in_flight: set[str] = set()
        self._temp_files: set[Path] = set()
        self._last_startup_ms: float | None = None
        self._counters: dict[str, int] = {
            "vision_encode_calls": 0,
            "vision_encode_ok": 0,
            "vision_encode_errors": 0,
            "vision_cache_hits": 0,
            "vision_wakeups": 0,
        }
        #: 编码与"写 GENI 行"必须在同一临界区（并发会把在途请求永久卡在 reading the prompt）
        self.io_lock = asyncio.Lock()

    # ---- 生命周期 -------------------------------------------------------
    async def start(self) -> None:
        """预热：spawn 并等 `READY`（**不发 `ENC`**）；失败只记日志，不阻塞服务启动。"""
        if not self.cfg.warmup_on_start:
            return
        try:
            await self._ensure_ready()
        except VisionError as exc:
            LOG.warning("视觉编码器预热失败（按需 spawn 兜底）: %s", exc)

    async def stop(self) -> None:
        """发 `QUIT` 并回收；幂等。"""
        proc = self._proc
        self._proc = None
        self._proc_ready = False
        if proc is not None:
            await proc.quit()

    def is_warm(self) -> bool:
        return self._proc is not None and self._proc_ready and bool(
            getattr(self._proc, "alive", True)
        )

    @property
    def counters(self) -> dict[str, int]:
        return dict(self._counters)

    @property
    def last_startup_ms(self) -> float | None:
        return self._last_startup_ms

    def engine_path(self, path: Path | str) -> str:
        """SVE 的引擎可见路径（WSL 档转 `/mnt/c/...`；路径不得含空格）。"""
        text = str(path)
        if self.cfg.launcher and str(self.cfg.launcher[0]).lower().endswith("wsl.exe"):
            return wsl_path(text)
        return text

    async def _ensure_ready(self) -> Any:
        if self.is_warm():
            return self._proc
        async with self._spawn_lock:
            if self.is_warm():
                return self._proc
            old, self._proc, self._proc_ready = self._proc, None, False
            if old is not None:
                await old.quit()
            proc = await self._spawn(self.cfg)
            self._proc = proc
            self._proc_ready = True
            self._counters["vision_wakeups"] += 1
            self._last_startup_ms = float(getattr(proc, "startup_ms", 0.0) or 0.0)
            LOG.info(
                "视觉编码器就绪：n_embd=%s startup_ms=%.1f",
                getattr(proc, "n_embd", 0),
                self._last_startup_ms,
            )
            return proc

    # ---- 缓存 -----------------------------------------------------------
    def _expired(self, entry: _Entry) -> bool:
        ttl = float(self.cfg.cache_ttl_s)
        return ttl > 0 and (self._clock() - entry.created_at) > ttl

    def _cached(self, handle: str) -> _Entry | None:
        entry = self._cache.get(handle)
        if entry is None:
            return None
        if self._expired(entry) or not entry.sve_path.is_file():
            self._drop(handle)
            return None
        entry.last_used = self._clock()
        return entry

    def _drop(self, handle: str) -> None:
        entry = self._cache.pop(handle, None)
        if entry is not None and handle not in self._in_flight:
            with contextlib.suppress(OSError):
                entry.sve_path.unlink(missing_ok=True)

    def _evict(self) -> None:
        """TTL / LRU 先到先删；`in_flight` 内的文件禁止淘汰。"""
        for handle in [h for h, e in self._cache.items() if self._expired(e)]:
            if handle not in self._in_flight:
                self._drop(handle)
        limit = int(self.cfg.cache_lru_max)
        if limit <= 0 or len(self._cache) <= limit:
            return
        candidates = sorted(
            (e for h, e in self._cache.items() if h not in self._in_flight),
            key=lambda e: e.last_used or e.created_at,
        )
        for entry in candidates[: max(0, len(self._cache) - limit)]:
            self._drop(entry.handle)

    def all_cached(self, sources: Sequence[Any]) -> bool:
        """缓存的四道闸之闸 2：全命中 → 不 spawn、不唤醒。"""
        return all(self._cached(self._handle_of(src)) is not None for src in sources)

    def _handle_of(self, source: Any) -> str:
        normalized = bytes(getattr(source, "data", b"") or b"")
        return content_identity(normalized)[1]

    # ---- 单图编码 -------------------------------------------------------
    async def encode_one(self, source: Any) -> Encoded:
        """归一化字节 → SVE；命中缓存直接返回（`vision_encode_calls` 不自增）。"""
        normalized = bytes(getattr(source, "data", b"") or b"")
        if not normalized:
            raise vision_error("image_invalid", "图片字节为空")
        content_sha256, handle, img_key = content_identity(normalized)
        cached = self._cached(handle)
        if cached is not None:
            self._counters["vision_cache_hits"] += 1
            return cached.to_encoded(startup_ms=None, encoder_state="warm")

        workdir = self.cfg.workdir_path
        workdir.mkdir(parents=True, exist_ok=True)
        was_warm = self.is_warm()
        proc = await self._ensure_ready()
        startup_ms = None if was_warm else self._last_startup_ms
        encoder_state = "warm" if was_warm else "cold"

        image_rel = f"{handle}.img"
        out_rel = f"{handle}.sve"
        await asyncio.to_thread((workdir / image_rel).write_bytes, normalized)
        self._counters["vision_encode_calls"] += 1
        try:
            n_rows, nx, ny, encode_ms = await proc.enc(image_rel, out_rel)
        except VisionError:
            self._counters["vision_encode_errors"] += 1
            raise
        self._counters["vision_encode_ok"] += 1
        sve_path = workdir / out_rel
        if not sve_path.is_file():
            raise vision_error("encoder_output_missing", f"编码器未写出 {sve_path}")
        if int(nx) * int(ny) != int(n_rows):
            raise vision_error(
                "encoder_output_missing", f"SVE 几何不一致: {nx}×{ny} ≠ {n_rows}"
            )
        entry = _Entry(
            handle=handle,
            content_sha256=content_sha256,
            img_key=img_key,
            sve_path=sve_path,
            n_rows=int(n_rows),
            nx=int(nx),
            ny=int(ny),
            sve_bytes=sve_path.stat().st_size,
            encode_ms=float(encode_ms),
            created_at=self._clock(),
            last_used=self._clock(),
        )
        self._cache[handle] = entry
        self._evict()
        return entry.to_encoded(startup_ms=startup_ms, encoder_state=encoder_state)

    async def encode_many(self, sources: Sequence[Any]) -> list[Encoded]:
        """按 parts 顺序**串行**编码（编码器协议不允许多行流水线）。"""
        out: list[Encoded] = []
        for src in sources:
            out.append(await self.encode_one(src))
        return out

    # ---- TTL / in_flight ------------------------------------------------
    def check_handles(self, items: Sequence[Encoded]) -> None:
        """发 `GENI` **之前**的过期判定；命中过期 handle → 409 `vision_handle_expired`。"""
        for item in items:
            entry = self._cache.get(item.handle)
            if entry is None or self._expired(entry) or not entry.sve_path.is_file():
                raise vision_error(
                    "handle_expired",
                    f"vision_handle {item.handle} 已过期或缺失，必须重新编码",
                )

    def mark_in_flight(self, handles: Sequence[str]) -> None:
        self._in_flight.update(str(h) for h in handles)

    def release_in_flight(self, handles: Sequence[str]) -> None:
        for handle in handles:
            self._in_flight.discard(str(handle))

    # ---- 合并文件 -------------------------------------------------------
    async def combined(self, items: Sequence[Encoded]) -> Path:
        """每请求一份合并 SVE（多图按顺序拼接，每段自带头）；`finally` 必须 `release`。"""
        workdir = self.cfg.workdir_path
        workdir.mkdir(parents=True, exist_ok=True)
        target = workdir / f"merged-{uuid.uuid4().hex}.sve"
        await asyncio.to_thread(merge_sve, [item.sve_path for item in items], target)
        self._temp_files.add(target)
        return target

    def release(self, path: Path | str) -> None:
        """删除合并文件（幂等）；单图 SVE 按 TTL/LRU 保留，不在此删除。"""
        target = Path(path)
        with contextlib.suppress(OSError):
            target.unlink(missing_ok=True)
        self._temp_files.discard(target)

    # ---- 元数据 ---------------------------------------------------------
    def vision_meta(
        self,
        items: Sequence[Encoded],
        *,
        image_tokens: int,
        done: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`GenResult.vision`：有图请求不得为空对象（空 = 实现缺陷）。"""
        startup = next((i.startup_ms for i in items if i.startup_ms is not None), None)
        done = dict(done or {})
        counters = self.counters
        return {
            "images": [item.as_dict() for item in items],
            "encode_calls": int(counters["vision_encode_calls"]),
            "cache_hits": int(counters["vision_cache_hits"]),
            "wakeups": int(counters["vision_wakeups"]),
            "image_tokens": int(image_tokens),
            # 引擎 serve 模式无可观测 t1 标记（D3）：只能给代理点，不得宣称精确
            "t1_source": "pp_proxy",
            "encoder_startup_ms": startup,
            "steer_ack_lag_ms": None,
            "done_reused": int(done.get("reused") or 0),
        }


# --------------------------------------------------------------------------- data URL


def decode_data_url(url: Any, *, where: str = "image_url") -> tuple[bytes, str]:
    """`data:<mime>;base64,<payload>` → `(raw_bytes, mime)`；只接受 `data:`。

    顺序写死为"**先按长度预判，再解码**"（禁止"先 200 后 ERR"）。
    """
    if not isinstance(url, str) or not url:
        raise vision_error("image_invalid", f"{where}.url 必须是非空字符串")
    if not url.startswith("data:"):
        raise vision_error(
            "image_invalid", f"{where}.url 只接受 data: URL（不接受 http(s) / 本地路径）"
        )
    match = DATA_URL_RE.match(url)
    if match is None:
        raise vision_error("image_invalid", f"{where}.url 不是合法的 data URL")
    mime = match.group("mime")
    payload = match.group("payload")
    if len(payload) > MAX_BASE64_CHARS:
        raise vision_error(
            "image_too_large",
            f"base64 长度 {len(payload)} 超过上限 {MAX_BASE64_CHARS}（未解码即拒）",
        )
    try:
        raw = base64.b64decode(payload, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise vision_error("image_invalid", f"{where}.url base64 解码失败: {exc}") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise vision_error(
            "image_too_large", f"原始字节 {len(raw)} 超过上限 {MAX_IMAGE_BYTES}"
        )
    return raw, mime


def to_data_url(data: bytes, mime: str) -> str:
    """归一化字节 → data URL（编码器侧需要回头重建 parts 时使用）。"""
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


__all__ = [
    "CONVERT_MIMES",
    "DEFAULT_ENCODER_EXE",
    "DEFAULT_MMPROJ",
    "DEFAULT_WORKDIR",
    "DIRECT_MIMES",
    "Encoded",
    "IMAGE_PAD",
    "IMAGES_PER_REQUEST_MAX",
    "ImageEncoder",
    "MAX_BASE64_CHARS",
    "MAX_IMAGE_BYTES",
    "REPO_ROOT",
    "SVE_HEADER_BYTES",
    "SVE_MAGIC",
    "TOTAL_IMAGE_TOKENS_MAX",
    "VISION_END",
    "VISION_START",
    "VisionConfig",
    "VisionError",
    "build_geni_payload",
    "check_geni_payload",
    "content_identity",
    "count_image_pads",
    "count_image_slots",
    "decode_data_url",
    "expand_image_pads",
    "merge_sve",
    "normalize_image",
    "read_sve_header",
    "spawn_vision_process",
    "to_data_url",
    "vision_error",
    "wsl_path",
]
