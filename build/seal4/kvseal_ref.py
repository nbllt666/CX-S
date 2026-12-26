#!/usr/bin/env python3
"""KVSeal 式无损页格式（seal4_lossless）Python 参考实现。

格式定义（以 `.trae/documents/20261220_模块0_seal4_KV压缩设计.md` §2.1.1 为准，v1）：
  * 输入值域：BF16 位型（uint16：1 sign + 8 exponent + 7 mantissa）。codec 对 BF16 位型逐 bit 无损；
    fp16->bf16 / fp32->bf16 输入转换不属于无损承诺（单列报告）。
  * 页：每 16 token 一页，K/V 各自成页；每页 16 * 2 * 256 = 8192 值，顺序 [kvh][cell_in_page][head_dim]。
  * 12-bit 主码：code12 = (sign << 11) | (mantissa << 4) | exp_code；按小端位流打包（每 2 值 3 字节）；
    exp_code 0..14 = EXP_TABLE=[120..134]，15 = 逃逸（完整 BF16 存逃逸表，按出现顺序）。
  * 有界逃逸表：ESC_CAP=512；n_esc > 512 或 n_cells < 16 或 force_raw -> 整页 RAW（原 BF16 u16 序列）。
  * 页头 32 B（小端）：magic 'S4L1' / version / flags / layer / kv / reserved0 / token_start /
    n_cells / n_esc / payload_len / crc32(payload) / pad / reserved1。页独立可解，无跨页依赖。
  * 页头字段合计 30 B，设计文档声明固定 32 B -> 末尾补 reserved1(u16=0) 补齐 32 B（见 kvseal_tables.json）。

本模块提供：
  * 页编码/解码：encode_page / decode_page / decode_page_at / validate_page / parse_header；
  * 序列级辅助：encode_sequence / decode_sequence / analyze_pages / combine_kv_stats；
  * fp16/fp32 -> bf16 位型转换（RNE）与 bf16 -> f32 辅助；
  * 错误路径使用明确异常类型（KvSealArgumentError / PageTruncatedError / PageCorruptionError /
    PageFormatError / PageBoundsError）。
"""
from __future__ import annotations

import hashlib
import json
import platform
import struct
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
TABLES_PATH = Path(__file__).resolve().parent / "kvseal_tables.json"

# ---------------------------------------------------------------- 格式常量（与设计文档 / kvseal_tables.json 一致）
MAGIC_BYTES = b"S4L1"
MAGIC = 0x314C3453  # little-endian u32 of b"S4L1"
VERSION = 1
FLAG_RAW = 0x01

KV_HEADS = 2
HEAD_DIM = 256
VALUES_PER_CELL = KV_HEADS * HEAD_DIM  # 512
PAGE_CELLS = 16
VALUES_PER_FULL_PAGE = PAGE_CELLS * VALUES_PER_CELL  # 8192
N_KV = 2  # K 和 V 各自成页

EXP_TABLE = tuple(range(120, 135))  # 15 项：120..134
ESCAPE_CODE = 15
ESC_CAP = 512

HEADER_BYTES = 32
MAIN_STREAM_BYTES = 12288  # ceil(12 * 8192 / 8)
RAW_FULL_PAYLOAD_BYTES = VALUES_PER_FULL_PAGE * 2  # 16384
COMPRESSED_MAX_PAYLOAD_BYTES = MAIN_STREAM_BYTES + 2 * ESC_CAP  # 13312
COMPRESSED_MAX_PAGE_BYTES = HEADER_BYTES + COMPRESSED_MAX_PAYLOAD_BYTES  # 13344
RAW_FULL_PAGE_BYTES = HEADER_BYTES + RAW_FULL_PAYLOAD_BYTES  # 16416

REF_BYTES_PER_TOKEN_PART = KV_HEADS * HEAD_DIM * 2  # 1024 (K 或 V 单边)
REF_BYTES_PER_TOKEN_LAYER = REF_BYTES_PER_TOKEN_PART * 2  # 2048 (K+V)

HEADER_STRUCT = struct.Struct("<IBBHBBIHHIIIH")  # 32 B，见 kvseal_tables.json header.fields
assert HEADER_STRUCT.size == HEADER_BYTES

_EXP_LUT = np.full(256, ESCAPE_CODE, dtype=np.uint16)
_EXP_LUT[np.array(EXP_TABLE, dtype=np.uint16)] = np.arange(len(EXP_TABLE), dtype=np.uint16)
_DECODE_EXP_LUT = np.zeros(16, dtype=np.uint32)
_DECODE_EXP_LUT[: len(EXP_TABLE)] = np.array(EXP_TABLE, dtype=np.uint32)


# ---------------------------------------------------------------- 异常类型
class KvSealError(ValueError):
    """KVSeal 编解码错误基类。"""


class KvSealArgumentError(KvSealError):
    """编码参数或输入数组非法。"""


class KvSealPageError(KvSealError):
    """页级错误基类。"""


class PageTruncatedError(KvSealPageError):
    """页头或 payload 被截断。"""


class PageCorruptionError(KvSealPageError):
    """页头 magic/version/flags/reserved/pad 或 CRC32 校验失败。"""


class PageFormatError(KvSealPageError):
    """页头字段组合/长度/逃逸计数/填充不符合格式。"""


class PageBoundsError(KvSealPageError):
    """读取偏移越界。"""


# ---------------------------------------------------------------- 位型转换
def f32_to_bf16_bits(x: np.ndarray) -> np.ndarray:
    """float32 -> BF16 原始位型（uint16，round-to-nearest-even；NaN 保持 NaN）。

    有限值/Inf 使用与 T1 `gen_golden.py` 相同的 RNE 规则：((u + 0x7FFF + ((u>>16)&1)) >> 16)；
    NaN（exp=255 且 mantissa!=0）显式保留为 quiet NaN（符号保留），避免 payload 进位变成 Inf/0。
    """
    f = np.ascontiguousarray(x, dtype=np.float32)
    u = f.view(np.uint32)
    u64 = u.astype(np.uint64)
    rounded = ((u64 + np.uint64(0x7FFF) + ((u64 >> np.uint64(16)) & np.uint64(1))) >> np.uint64(16)).astype(np.uint32)
    is_nan = ((u & np.uint32(0x7F800000)) == np.uint32(0x7F800000)) & ((u & np.uint32(0x007FFFFF)) != 0)
    if np.any(is_nan):
        nan_bits = ((u64 >> np.uint64(16)) & np.uint64(0x8000)) | np.uint64(0x7FC0)
        rounded = np.where(is_nan, nan_bits.astype(np.uint32), rounded)
    return rounded.astype(np.uint16)


def bf16_bits_to_f32(u16: np.ndarray) -> np.ndarray:
    """BF16 原始位型（uint16） -> float32（低 16 位补零）。"""
    arr = np.ascontiguousarray(u16, dtype=np.uint16).astype(np.uint32) << np.uint32(16)
    return arr.view(np.float32)


def fp16_bits_to_bf16_bits(fp16_u16: np.ndarray) -> np.ndarray:
    """FP16 原始位型（uint16） -> BF16 原始位型（uint16），经 float32 精确转换 + RNE。

    注意：该转换有损（FP16 10-bit 尾数 -> BF16 7-bit 尾数），不属于 codec 无损承诺。
    """
    arr = np.asarray(fp16_u16)
    if arr.dtype != np.uint16:
        raise KvSealArgumentError(f"fp16 bits must be uint16, got {arr.dtype}")
    u = np.ascontiguousarray(arr, dtype=np.uint16)
    f = u.view(np.float16).astype(np.float32)
    return f32_to_bf16_bits(f)


def fp16_array_to_bf16_bits(x_f16: np.ndarray) -> np.ndarray:
    """float16 数值数组 -> BF16 原始位型（uint16）。"""
    f = np.ascontiguousarray(x_f16, dtype=np.float16)
    return f32_to_bf16_bits(f.astype(np.float32))


# ---------------------------------------------------------------- CRC / 页头
def crc32_bytes(data: bytes | bytearray | memoryview) -> int:
    """标准 IEEE 802.3 CRC32（zlib），init 0xFFFFFFFF，xorout 0xFFFFFFFF。"""
    return int(zlib.crc32(data) & 0xFFFFFFFF)


@dataclass(frozen=True)
class PageHeader:
    """KVSeal 页头（32 B，小端）。"""

    magic: int
    version: int
    flags: int
    layer: int
    kv: int
    reserved0: int
    token_start: int
    n_cells: int
    n_esc: int
    payload_len: int
    crc32: int
    pad: int
    reserved1: int

    @property
    def is_raw(self) -> bool:
        """是否 RAW 页。"""
        return bool(self.flags & FLAG_RAW)

    @property
    def total_bytes(self) -> int:
        """整页字节数（页头 + payload）。"""
        return HEADER_BYTES + self.payload_len

    @property
    def n_values(self) -> int:
        """本页值数 = n_cells * HKV * HD。"""
        return self.n_cells * VALUES_PER_CELL

    def to_dict(self) -> dict:
        """转为可 JSON 序列化 dict（附派生字段）。"""
        d = asdict(self)
        d["is_raw"] = self.is_raw
        d["total_bytes"] = self.total_bytes
        d["n_values"] = self.n_values
        return d


def pack_header(hdr: PageHeader) -> bytes:
    """页头结构体 -> 32 B 小端字节。"""
    return HEADER_STRUCT.pack(
        hdr.magic, hdr.version, hdr.flags, hdr.layer, hdr.kv, hdr.reserved0,
        hdr.token_start, hdr.n_cells, hdr.n_esc, hdr.payload_len, hdr.crc32,
        hdr.pad, hdr.reserved1,
    )


def parse_header_bytes(raw: bytes | bytearray | memoryview) -> PageHeader:
    """解析 32 B 页头并校验所有静态字段（不校验 CRC / payload 长度对缓冲区）。"""
    if len(raw) < HEADER_BYTES:
        raise PageTruncatedError(f"page header truncated: {len(raw)} < {HEADER_BYTES} bytes")
    hdr = PageHeader(*HEADER_STRUCT.unpack(bytes(raw[:HEADER_BYTES])))
    if hdr.magic != MAGIC:
        raise PageCorruptionError(f"bad magic: 0x{hdr.magic:08X} (expect 0x{MAGIC:08X} 'S4L1')")
    if hdr.version != VERSION:
        raise PageCorruptionError(f"unsupported version: {hdr.version} (expect {VERSION})")
    if hdr.flags & ~FLAG_RAW:
        raise PageCorruptionError(f"bad flags: 0x{hdr.flags:02X} (unknown bits set)")
    if hdr.reserved0 != 0 or hdr.pad != 0 or hdr.reserved1 != 0:
        raise PageCorruptionError(
            f"nonzero reserved/pad fields: reserved0={hdr.reserved0} pad={hdr.pad} reserved1={hdr.reserved1}")
    if hdr.kv not in (0, 1):
        raise PageFormatError(f"invalid kv flag: {hdr.kv} (expect 0=K, 1=V)")
    if not (1 <= hdr.n_cells <= PAGE_CELLS):
        raise PageFormatError(f"invalid n_cells: {hdr.n_cells} (expect 1..{PAGE_CELLS})")
    if hdr.is_raw:
        if hdr.n_esc != 0:
            raise PageFormatError(f"RAW page must have n_esc=0, got {hdr.n_esc}")
        expected = hdr.n_cells * VALUES_PER_CELL * 2
        if hdr.payload_len != expected:
            raise PageFormatError(f"RAW payload_len mismatch: {hdr.payload_len} != {expected}")
    else:
        if hdr.n_cells != PAGE_CELLS:
            raise PageFormatError(
                f"compressed page must have n_cells={PAGE_CELLS} (partial pages are RAW), got {hdr.n_cells}")
        if hdr.n_esc > ESC_CAP:
            raise PageFormatError(f"escape count exceeds cap: n_esc={hdr.n_esc} > ESC_CAP={ESC_CAP}")
        expected = compressed_payload_bytes(hdr.n_esc)
        if hdr.payload_len != expected:
            raise PageFormatError(f"compressed payload_len mismatch: {hdr.payload_len} != {expected}")
    return hdr


# ---------------------------------------------------------------- 尺寸辅助
def _align4(n: int) -> int:
    """向上 4 字节对齐。"""
    return (n + 3) & ~3


def compressed_pad_bytes(n_esc: int) -> int:
    """压缩页 payload 的 4 B 对齐零填充字节数。"""
    if not (0 <= n_esc <= ESC_CAP):
        raise KvSealArgumentError(f"n_esc out of range: {n_esc}")
    return _align4(MAIN_STREAM_BYTES + 2 * n_esc) - (MAIN_STREAM_BYTES + 2 * n_esc)


def compressed_payload_bytes(n_esc: int) -> int:
    """压缩页 payload 字节数 = 12288 + 2*n_esc + align4。"""
    if not (0 <= n_esc <= ESC_CAP):
        raise KvSealArgumentError(f"n_esc out of range: {n_esc}")
    return MAIN_STREAM_BYTES + 2 * n_esc + compressed_pad_bytes(n_esc)


def compressed_page_bytes(n_esc: int) -> int:
    """压缩页整页字节数 = 32 + payload。"""
    return HEADER_BYTES + compressed_payload_bytes(n_esc)


def raw_payload_bytes(n_cells: int) -> int:
    """RAW 页 payload 字节数 = n_cells * 512 * 2。"""
    if not (1 <= n_cells <= PAGE_CELLS):
        raise KvSealArgumentError(f"n_cells out of range: {n_cells}")
    return n_cells * VALUES_PER_CELL * 2


def raw_page_bytes(n_cells: int) -> int:
    """RAW 页整页字节数 = 32 + payload。"""
    return HEADER_BYTES + raw_payload_bytes(n_cells)


def bf16_bytes_per_token_part() -> float:
    """单边（K 或 V）BF16 基线字节/token = HKV*HD*2 = 1024。"""
    return float(REF_BYTES_PER_TOKEN_PART)


def bf16_bytes_per_token_layer() -> float:
    """K+V 合计 BF16 基线字节/token/层 = 2048。"""
    return float(REF_BYTES_PER_TOKEN_LAYER)


def bytes_per_token(total_page_bytes: int, n_tokens: int) -> float:
    """实际串行化页字节 -> 每 token 字节（K 或 V 单边或 K+V 取决于 totals）。"""
    if n_tokens <= 0:
        raise KvSealArgumentError(f"n_tokens must be > 0, got {n_tokens}")
    return float(total_page_bytes) / float(n_tokens)


def compression_ratio(total_page_bytes: int, n_tokens: int, ref_bytes_per_token: float = REF_BYTES_PER_TOKEN_PART) -> float:
    """压缩率 = 参考字节/token / 实际字节/token（>1 表示更小）。"""
    return float(ref_bytes_per_token) / bytes_per_token(total_page_bytes, n_tokens)


# ---------------------------------------------------------------- 页编码 / 解码
def encode_page(
    bf16_values: np.ndarray,
    layer: int = 0,
    kv: int = 0,
    token_start: int = 0,
    n_cells: int = PAGE_CELLS,
    force_raw: bool = False,
) -> bytes:
    """编码一页 BF16 位型值 -> 完整页字节（32 B 页头 + payload）。

    参数：
      bf16_values: uint16 一维数组，长度 = n_cells * 512，顺序 [kvh][cell_in_page][head_dim]；
      layer: 0..65535；kv: 0=K,1=V；token_start: 0..2^32-1；n_cells: 1..16；
      force_raw: 强制 RAW 页（用于测试/特殊场景）。
    规则：n_cells < 16 或 force_raw 或 n_esc > ESC_CAP -> RAW；否则 COMPRESSED。
    """
    arr = np.asarray(bf16_values)
    if arr.dtype != np.uint16:
        raise KvSealArgumentError(f"bf16_values must be uint16, got dtype={arr.dtype}")
    if arr.ndim != 1:
        raise KvSealArgumentError(f"bf16_values must be 1-D canonical page values, got shape={arr.shape}")
    if not isinstance(n_cells, (int, np.integer)) or not (1 <= int(n_cells) <= PAGE_CELLS):
        raise KvSealArgumentError(f"invalid n_cells: {n_cells}")
    n_cells = int(n_cells)
    expected_len = n_cells * VALUES_PER_CELL
    if arr.size != expected_len:
        raise KvSealArgumentError(f"bf16_values length {arr.size} != n_cells*{VALUES_PER_CELL} = {expected_len}")
    if not isinstance(layer, (int, np.integer)) or not (0 <= int(layer) <= 0xFFFF):
        raise KvSealArgumentError(f"invalid layer: {layer}")
    layer = int(layer)
    if not isinstance(kv, (int, np.integer)) or int(kv) not in (0, 1):
        raise KvSealArgumentError(f"invalid kv: {kv} (expect 0=K, 1=V)")
    kv = int(kv)
    if not isinstance(token_start, (int, np.integer)) or not (0 <= int(token_start) <= 0xFFFFFFFF):
        raise KvSealArgumentError(f"invalid token_start: {token_start}")
    token_start = int(token_start)
    force_raw = bool(force_raw)

    vals = np.ascontiguousarray(arr, dtype=np.uint16)
    raw = force_raw or (n_cells < PAGE_CELLS)
    n_esc = 0
    payload: bytes

    if not raw:
        exp = (vals >> np.uint16(7)) & np.uint16(0xFF)
        exp_code = _EXP_LUT[exp]
        esc_mask = exp_code == np.uint16(ESCAPE_CODE)
        n_esc = int(np.count_nonzero(esc_mask))
        if n_esc > ESC_CAP:
            raw = True
        else:
            sign = (vals >> np.uint16(15)) & np.uint16(1)
            mant = vals & np.uint16(0x7F)
            code = ((sign.astype(np.uint32) << np.uint32(11))
                    | (mant.astype(np.uint32) << np.uint32(4))
                    | exp_code.astype(np.uint32)).astype(np.uint16)
            pairs = code.reshape(-1, 2)
            p0 = pairs[:, 0].astype(np.uint32)
            p1 = pairs[:, 1].astype(np.uint32)
            packed = np.empty((pairs.shape[0], 3), dtype=np.uint8)
            packed[:, 0] = (p0 & 0xFF).astype(np.uint8)
            packed[:, 1] = (((p0 >> 8) & 0x0F) | ((p1 & 0x0F) << 4)).astype(np.uint8)
            packed[:, 2] = ((p1 >> 4) & 0xFF).astype(np.uint8)
            main = packed.tobytes()
            assert len(main) == MAIN_STREAM_BYTES
            esc = vals[esc_mask].astype("<u2", copy=False).tobytes()
            pad = b"\x00" * compressed_pad_bytes(n_esc)
            payload = main + esc + pad
    if raw:
        n_esc = 0
        payload = vals.astype("<u2", copy=False).tobytes()

    flags = FLAG_RAW if raw else 0
    hdr = PageHeader(
        magic=MAGIC,
        version=VERSION,
        flags=flags,
        layer=layer,
        kv=kv,
        reserved0=0,
        token_start=token_start,
        n_cells=n_cells,
        n_esc=n_esc,
        payload_len=len(payload),
        crc32=crc32_bytes(payload),
        pad=0,
        reserved1=0,
    )
    return pack_header(hdr) + payload


def validate_page(page: bytes | bytearray | memoryview) -> PageHeader:
    """校验完整单页（长度精确匹配、页头静态字段、填充零、CRC32）并返回 PageHeader。"""
    buf = memoryview(page).cast("B")
    if len(buf) < HEADER_BYTES:
        raise PageTruncatedError(f"page truncated: {len(buf)} < {HEADER_BYTES} bytes")
    hdr = parse_header_bytes(buf[:HEADER_BYTES])
    total = HEADER_BYTES + hdr.payload_len
    if len(buf) < total:
        raise PageTruncatedError(f"page payload truncated: have {len(buf)} bytes, need {total}")
    if len(buf) > total:
        raise PageFormatError(f"trailing bytes after page: have {len(buf)} bytes, page total {total}")
    payload = buf[HEADER_BYTES:total]
    if hdr.is_raw:
        pass
    else:
        pad_n = compressed_pad_bytes(hdr.n_esc)
        if pad_n and any(b != 0 for b in payload[-pad_n:]):
            raise PageFormatError("nonzero padding bytes in compressed page payload")
    crc = crc32_bytes(payload)
    if crc != hdr.crc32:
        raise PageCorruptionError(f"crc32 mismatch: stored 0x{hdr.crc32:08X}, computed 0x{crc:08X}")
    return hdr


def _decode_page_slice(
    buf: memoryview, offset: int, require_exact: bool
) -> tuple[np.ndarray, PageHeader, int]:
    """从缓冲区 offset 处解码一页；require_exact 时要求缓冲区恰为一页。返回 (values, header, consumed)。"""
    if offset < 0 or offset > len(buf):
        raise PageBoundsError(f"offset {offset} out of bounds for buffer length {len(buf)}")
    if len(buf) - offset < HEADER_BYTES:
        raise PageTruncatedError(f"page header truncated at offset {offset}: {len(buf) - offset} < {HEADER_BYTES}")
    hdr = parse_header_bytes(buf[offset:offset + HEADER_BYTES])
    total = HEADER_BYTES + hdr.payload_len
    if len(buf) - offset < total:
        raise PageTruncatedError(
            f"page payload truncated at offset {offset}: have {len(buf) - offset} bytes, need {total}")
    if require_exact and len(buf) - offset > total:
        raise PageFormatError(
            f"trailing bytes after page at offset {offset}: have {len(buf) - offset}, page total {total}")
    page_view = buf[offset:offset + total]
    payload = page_view[HEADER_BYTES:total]
    if not hdr.is_raw:
        pad_n = compressed_pad_bytes(hdr.n_esc)
        if pad_n and any(b != 0 for b in payload[-pad_n:]):
            raise PageFormatError("nonzero padding bytes in compressed page payload")
    crc = crc32_bytes(payload)
    if crc != hdr.crc32:
        raise PageCorruptionError(f"crc32 mismatch: stored 0x{hdr.crc32:08X}, computed 0x{crc:08X}")

    if hdr.is_raw:
        values = np.frombuffer(payload, dtype="<u2").astype(np.uint16, copy=True)
    else:
        main = np.frombuffer(payload[:MAIN_STREAM_BYTES], dtype=np.uint8).reshape(-1, 3)
        b0 = main[:, 0].astype(np.uint32)
        b1 = main[:, 1].astype(np.uint32)
        b2 = main[:, 2].astype(np.uint32)
        c0 = (b0 | ((b1 & 0x0F) << 8)).astype(np.uint16)
        c1 = ((b1 >> 4) | (b2 << 4)).astype(np.uint16)
        codes = np.empty(VALUES_PER_FULL_PAGE, dtype=np.uint16)
        codes[0::2] = c0
        codes[1::2] = c1
        exp_code = (codes & np.uint16(0x0F)).astype(np.uint32)
        mant = ((codes >> np.uint16(4)) & np.uint16(0x7F)).astype(np.uint32)
        sign = ((codes >> np.uint16(11)) & np.uint16(0x01)).astype(np.uint32)
        exp_val = _DECODE_EXP_LUT[exp_code]
        values32 = (sign << np.uint32(15)) | (exp_val << np.uint32(7)) | mant
        esc_mask = exp_code == np.uint32(ESCAPE_CODE)
        n_found = int(np.count_nonzero(esc_mask))
        if n_found != hdr.n_esc:
            raise PageFormatError(f"escape count mismatch: header n_esc={hdr.n_esc}, codes contain {n_found} escapes")
        values = values32.astype(np.uint16)
        if n_found:
            esc_bytes = payload[MAIN_STREAM_BYTES:MAIN_STREAM_BYTES + 2 * n_found]
            esc_vals = np.frombuffer(esc_bytes, dtype="<u2").astype(np.uint16, copy=True)
            values[esc_mask] = esc_vals
    expected_values = hdr.n_values
    if values.size != expected_values:
        raise PageFormatError(f"decoded value count {values.size} != expected {expected_values}")
    return values, hdr, total


def decode_page(page: bytes | bytearray | memoryview) -> tuple[np.ndarray, PageHeader]:
    """解码完整单页（要求字节数精确等于页总长）；返回 (uint16 values, PageHeader)。"""
    buf = memoryview(page).cast("B")
    values, hdr, _ = _decode_page_slice(buf, 0, require_exact=True)
    return values, hdr


def decode_page_at(
    buffer: bytes | bytearray | memoryview, offset: int = 0
) -> tuple[np.ndarray, PageHeader, int]:
    """从连续缓冲区 offset 处解码一页（允许尾部还有其他页）；返回 (values, header, next_offset)。"""
    if not isinstance(offset, (int, np.integer)):
        raise PageBoundsError(f"offset must be int, got {type(offset).__name__}")
    buf = memoryview(buffer).cast("B")
    offset = int(offset)
    if offset < 0 or offset >= len(buf):
        raise PageBoundsError(f"offset {offset} out of bounds for buffer length {len(buf)}")
    values, hdr, consumed = _decode_page_slice(buf, offset, require_exact=False)
    return values, hdr, offset + consumed


# ---------------------------------------------------------------- 序列级辅助
def token_slice_to_page_values(tokens_u16: np.ndarray) -> np.ndarray:
    """token-major [n_cells, HKV, HD] uint16 -> 页规范顺序 [kvh][cell][HD] 一维 uint16。"""
    arr = np.asarray(tokens_u16)
    if arr.dtype != np.uint16:
        raise KvSealArgumentError(f"tokens must be uint16, got {arr.dtype}")
    if arr.ndim != 3 or arr.shape[1] != KV_HEADS or arr.shape[2] != HEAD_DIM:
        raise KvSealArgumentError(f"tokens must have shape [n_cells,{KV_HEADS},{HEAD_DIM}], got {arr.shape}")
    if not (1 <= arr.shape[0] <= PAGE_CELLS):
        raise KvSealArgumentError(f"n_cells out of range: {arr.shape[0]}")
    return np.ascontiguousarray(arr.transpose(1, 0, 2)).reshape(-1)


def page_values_to_token_slice(values_u16: np.ndarray, n_cells: int) -> np.ndarray:
    """页规范顺序一维 uint16 -> token-major [n_cells, HKV, HD] uint16。"""
    arr = np.asarray(values_u16, dtype=np.uint16)
    if arr.size != n_cells * VALUES_PER_CELL:
        raise KvSealArgumentError(f"values size {arr.size} != {n_cells}*{VALUES_PER_CELL}")
    return np.ascontiguousarray(arr.reshape(KV_HEADS, n_cells, HEAD_DIM).transpose(1, 0, 2))


def encode_sequence(
    tokens_u16: np.ndarray,
    layer: int,
    kv: int,
    token_start_base: int = 0,
    force_raw: bool = False,
) -> list[bytes]:
    """把 token-major [T, HKV, HD] BF16 位型序列逐页编码为页字节列表（每 16 token 一页，尾部 RAW）。"""
    arr = np.asarray(tokens_u16)
    if arr.dtype != np.uint16:
        raise KvSealArgumentError(f"tokens must be uint16, got {arr.dtype}")
    if arr.ndim != 3 or arr.shape[1] != KV_HEADS or arr.shape[2] != HEAD_DIM:
        raise KvSealArgumentError(f"tokens must have shape [T,{KV_HEADS},{HEAD_DIM}], got {arr.shape}")
    pages: list[bytes] = []
    T = arr.shape[0]
    for t0 in range(0, T, PAGE_CELLS):
        n = min(PAGE_CELLS, T - t0)
        vals = token_slice_to_page_values(arr[t0:t0 + n])
        pages.append(encode_page(
            vals, layer=layer, kv=kv, token_start=token_start_base + t0, n_cells=n, force_raw=force_raw))
    return pages


def decode_sequence(pages: Iterable[bytes], expect_token_start: int | None = None) -> tuple[np.ndarray, list[PageHeader]]:
    """解码页序列并还原 token-major [T, HKV, HD] uint16；校验 token_start 连续。"""
    headers: list[PageHeader] = []
    chunks: list[np.ndarray] = []
    next_start: int | None = expect_token_start
    for page in pages:
        vals, hdr = decode_page(page)
        if next_start is None:
            next_start = hdr.token_start
        if hdr.token_start != next_start:
            raise PageFormatError(f"non-contiguous page token_start: got {hdr.token_start}, expect {next_start}")
        chunks.append(page_values_to_token_slice(vals, hdr.n_cells))
        headers.append(hdr)
        next_start += hdr.n_cells
    if not chunks:
        return np.zeros((0, KV_HEADS, HEAD_DIM), dtype=np.uint16), headers
    return np.ascontiguousarray(np.concatenate(chunks, axis=0)), headers


# ---------------------------------------------------------------- 压缩率统计
def _page_size_summary(sizes: list[int]) -> dict:
    """页字节大小 min/mean/max（空列表返回 null）。"""
    if not sizes:
        return {"n": 0, "min": None, "mean": None, "max": None}
    return {
        "n": len(sizes),
        "min": int(min(sizes)),
        "mean": float(sum(sizes)) / float(len(sizes)),
        "max": int(max(sizes)),
    }


def analyze_pages(
    pages: list[bytes],
    n_tokens: int,
    ref_bytes_per_token: float = REF_BYTES_PER_TOKEN_PART,
) -> dict:
    """统计单边（K 或 V）页序列的字节/压缩率/逃逸/RAW 回退/页大小比例。"""
    if n_tokens <= 0:
        raise KvSealArgumentError(f"n_tokens must be > 0, got {n_tokens}")
    headers: list[PageHeader] = []
    sizes: list[int] = []
    for page in pages:
        hdr = validate_page(page)
        headers.append(hdr)
        sizes.append(len(page))
    total_bytes = int(sum(sizes))
    n_pages = len(pages)
    n_full_pages = sum(1 for h in headers if h.n_cells == PAGE_CELLS)
    n_partial_pages = n_pages - n_full_pages
    n_compressed = sum(1 for h in headers if not h.is_raw)
    n_raw_full = sum(1 for h in headers if h.is_raw and h.n_cells == PAGE_CELLS)
    n_raw_partial = sum(1 for h in headers if h.is_raw and h.n_cells < PAGE_CELLS)
    n_raw_total = n_raw_full + n_raw_partial
    raw_bytes = sum(len(p) for p, h in zip(pages, headers) if h.is_raw)
    total_esc = sum(h.n_esc for h in headers)
    n_values = int(n_tokens) * VALUES_PER_CELL
    bpt = bytes_per_token(total_bytes, n_tokens)
    ratio = float(ref_bytes_per_token) / bpt
    comp_sizes = [len(p) for p, h in zip(pages, headers) if not h.is_raw]
    raw_sizes = [len(p) for p, h in zip(pages, headers) if h.is_raw]
    partial_sizes = [len(p) for p, h in zip(pages, headers) if h.n_cells < PAGE_CELLS]
    esc_per_page = [h.n_esc for h in headers]
    return {
        "n_tokens": int(n_tokens),
        "n_values": n_values,
        "n_pages": n_pages,
        "n_pages_full": n_full_pages,
        "n_pages_partial": n_partial_pages,
        "n_pages_compressed": n_compressed,
        "n_pages_raw": n_raw_total,
        "n_pages_raw_full": n_raw_full,
        "n_pages_raw_partial": n_raw_partial,
        "page_count_ratio_compressed": float(n_compressed) / n_pages if n_pages else 0.0,
        "page_count_ratio_raw": float(n_raw_total) / n_pages if n_pages else 0.0,
        "raw_page_ratio_full_only": float(n_raw_full) / n_full_pages if n_full_pages else 0.0,
        "total_bytes": total_bytes,
        "total_escapes": int(total_esc),
        "escape_ratio_per_value": float(total_esc) / float(n_values) if n_values else 0.0,
        "escapes_per_page_mean": float(sum(esc_per_page)) / n_pages if n_pages else 0.0,
        "escapes_per_page_max": int(max(esc_per_page)) if esc_per_page else 0,
        "bytes_per_token": bpt,
        "ref_bytes_per_token": float(ref_bytes_per_token),
        "compression_ratio": ratio,
        "raw_bytes": int(raw_bytes),
        "raw_bytes_ratio": float(raw_bytes) / total_bytes if total_bytes else 0.0,
        "page_bytes": _page_size_summary(sizes),
        "compressed_page_bytes": _page_size_summary(comp_sizes),
        "raw_page_bytes": _page_size_summary(raw_sizes),
        "partial_page_bytes": _page_size_summary(partial_sizes),
    }


def combine_kv_stats(k_stats: dict, v_stats: dict) -> dict:
    """合并 K、V 单边统计为每层 K+V 汇总（参考基线 2048 B/token/layer）。"""
    for key in ("n_tokens", "n_values", "n_pages", "n_pages_full", "n_pages_partial", "n_pages_compressed",
                "n_pages_raw", "n_pages_raw_full", "n_pages_raw_partial", "total_bytes", "total_escapes"):
        if key in ("n_tokens", "n_values") and k_stats[key] != v_stats[key]:
            raise KvSealArgumentError(f"K/V {key} mismatch: {k_stats[key]} vs {v_stats[key]}")
    n_tokens = int(k_stats["n_tokens"])
    total_bytes = int(k_stats["total_bytes"]) + int(v_stats["total_bytes"])
    n_pages = int(k_stats["n_pages"]) + int(v_stats["n_pages"])
    n_comp = int(k_stats["n_pages_compressed"]) + int(v_stats["n_pages_compressed"])
    n_raw = int(k_stats["n_pages_raw"]) + int(v_stats["n_pages_raw"])
    n_raw_full = int(k_stats["n_pages_raw_full"]) + int(v_stats["n_pages_raw_full"])
    n_full = int(k_stats["n_pages_full"]) + int(v_stats["n_pages_full"])
    n_values = int(k_stats["n_values"]) + int(v_stats["n_values"])
    total_esc = int(k_stats["total_escapes"]) + int(v_stats["total_escapes"])
    bpt = bytes_per_token(total_bytes, n_tokens)
    ref = float(REF_BYTES_PER_TOKEN_LAYER)
    combo_summary = {
        "min": min(x for x in (k_stats["page_bytes"]["min"], v_stats["page_bytes"]["min"]) if x is not None)
        if (k_stats["page_bytes"]["min"] is not None or v_stats["page_bytes"]["min"] is not None) else None,
        "max": max(x for x in (k_stats["page_bytes"]["max"], v_stats["page_bytes"]["max"]) if x is not None)
        if (k_stats["page_bytes"]["max"] is not None or v_stats["page_bytes"]["max"] is not None) else None,
        "mean": float(total_bytes) / n_pages if n_pages else None,
        "n": n_pages,
    }
    raw_bytes = int(k_stats["raw_bytes"]) + int(v_stats["raw_bytes"])
    return {
        "n_tokens": n_tokens,
        "n_values": n_values,
        "n_pages": n_pages,
        "n_pages_full": n_full,
        "n_pages_partial": int(k_stats["n_pages_partial"]) + int(v_stats["n_pages_partial"]),
        "n_pages_compressed": n_comp,
        "n_pages_raw": n_raw,
        "n_pages_raw_full": n_raw_full,
        "n_pages_raw_partial": int(k_stats["n_pages_raw_partial"]) + int(v_stats["n_pages_raw_partial"]),
        "page_count_ratio_compressed": float(n_comp) / n_pages if n_pages else 0.0,
        "page_count_ratio_raw": float(n_raw) / n_pages if n_pages else 0.0,
        "raw_page_ratio_full_only": float(n_raw_full) / n_full if n_full else 0.0,
        "total_bytes": total_bytes,
        "total_escapes": total_esc,
        "escape_ratio_per_value": float(total_esc) / float(n_values) if n_values else 0.0,
        "escapes_per_page_mean": float(total_esc) / n_pages if n_pages else 0.0,
        "escapes_per_page_max": max(int(k_stats["escapes_per_page_max"]), int(v_stats["escapes_per_page_max"])),
        "bytes_per_token": bpt,
        "ref_bytes_per_token": ref,
        "compression_ratio": ref / bpt,
        "raw_bytes": raw_bytes,
        "raw_bytes_ratio": float(raw_bytes) / float(total_bytes) if total_bytes else 0.0,
        "page_bytes": combo_summary,
    }


def analyze_kv_sequences(
    k_pages: list[bytes], v_pages: list[bytes], n_tokens: int
) -> dict:
    """合并 K/V 页序列统计（K+V 合计，参考基线 2048 B/token/层）。"""
    ks = analyze_pages(k_pages, n_tokens, ref_bytes_per_token=REF_BYTES_PER_TOKEN_PART)
    vs = analyze_pages(v_pages, n_tokens, ref_bytes_per_token=REF_BYTES_PER_TOKEN_PART)
    return {
        "k": ks,
        "v": vs,
        "kv": combine_kv_stats(ks, vs),
    }


# ---------------------------------------------------------------- 辅助元数据
def tables_info() -> dict:
    """读取/校验 kvseal_tables.json 并与模块常量交叉核对。"""
    if not TABLES_PATH.is_file():
        return {"present": False, "path": str(TABLES_PATH)}
    raw = TABLES_PATH.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    checks = {
        "magic_u32_le": doc["header"]["magic_u32_le"] == MAGIC,
        "exp_table": tuple(doc["exp_table"]) == EXP_TABLE,
        "escape_code": doc["escape_code"] == ESCAPE_CODE,
        "esc_cap": doc["esc_cap"] == ESC_CAP,
        "page_cells": doc["page"]["page_cells"] == PAGE_CELLS,
        "header_bytes": doc["header"]["bytes"] == HEADER_BYTES,
        "geometry": (doc["geometry"]["n_kv_heads"] == KV_HEADS and doc["geometry"]["head_dim"] == HEAD_DIM),
        "compressed_max_page_bytes": doc["payload"]["compressed"]["max_page_bytes"] == COMPRESSED_MAX_PAGE_BYTES,
        "raw_full_page_bytes": doc["payload"]["raw"]["full_page_bytes"] == RAW_FULL_PAGE_BYTES,
    }
    return {
        "present": True,
        "path": str(TABLES_PATH),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "consistent": all(checks.values()),
        "checks": checks,
    }


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    """简单自检打印（完整测试见 test_kvseal.py）。"""
    t0 = time.time()
    info = tables_info()
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] kvseal_ref tables={info.get('consistent')} sha={str(info.get('sha256'))[:16]}")
    rng = np.random.default_rng(20261220)
    vals = rng.integers(0, 65536, size=VALUES_PER_FULL_PAGE, dtype=np.uint16)
    page = encode_page(vals, layer=3, kv=0, token_start=0, n_cells=PAGE_CELLS)
    dec, hdr = decode_page(page)
    exact = bool(np.array_equal(dec, vals))
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] roundtrip_exact={exact} page_bytes={len(page)} raw={hdr.is_raw} "
          f"n_esc={hdr.n_esc} py={platform.python_version()} numpy={np.__version__} elapsed={time.time() - t0:.3f}s")
    if not (info.get("consistent") and exact):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
