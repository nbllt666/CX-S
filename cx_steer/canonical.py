"""规范化序列化与哈希工具（哈希链唯一口径）。

规则：
- dict 键排序；tuple 视为 list；
- float 一律按 **binary32** 语义编码为 "f32:<8位小写hex>"（先 round 到 float32 再取字节，
  避免 Python double 序列化格式漂移导致误触发重标）；
- int / bool / None / str 原样；
- sha256 一律小写 hex。

禁止在哈希路径使用 json.dumps(default=...) 之外的平台相关格式。
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from typing import Any, Iterable, Sequence

_F32 = struct.Struct("<f")


def f32_bits(x: float) -> str:
    """float → binary32 原始 4 字节（小端）hex（round-to-nearest-even）。"""
    return _F32.pack(float(x)).hex()


def f32_bytes(x: float) -> bytes:
    return _F32.pack(float(x))


def f32_hex(x: float) -> str:
    """binary32 原始 4 字节（小端）的 hex。"""
    return f32_bytes(x).hex()


def is_nan(x: Any) -> bool:
    return isinstance(x, float) and math.isnan(x)


def canonicalize(obj: Any) -> Any:
    """递归规范化：float→"f32:hex"；NaN→"f32:nan"；容器排序。"""
    if isinstance(obj, float):
        if math.isnan(obj):
            return "f32:nan"
        if math.isinf(obj):
            return "f32:+inf" if obj > 0 else "f32:-inf"
        return "f32:" + f32_hex(obj)
    if isinstance(obj, dict):
        return {str(k): canonicalize(obj[k]) for k in sorted(obj, key=lambda z: str(z))}
    if isinstance(obj, (list, tuple)):
        return [canonicalize(v) for v in obj]
    if isinstance(obj, (bool, int, str)) or obj is None:
        return obj
    raise TypeError(f"canonicalize 不支持类型: {type(obj)!r}")


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(
        canonicalize(obj), ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def sha256_hex(*parts: bytes) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.hexdigest()


def hash_canonical(obj: Any) -> str:
    return sha256_hex(canonical_json_bytes(obj))


def hash_tensors(rows: Iterable[Sequence[float]]) -> str:
    """二维张量 [n][d]（按行序）小端 float32 拼接哈希。"""
    h = hashlib.sha256()
    for row in rows:
        for v in row:
            h.update(f32_bytes(v))
    return h.hexdigest()


def tensor_sha256(values: Iterable[float]) -> str:
    h = hashlib.sha256()
    for v in values:
        h.update(f32_bytes(v))
    return h.hexdigest()


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
