"""HF `config.json` → 模型档案快照 + 与 `profiles.py` 逐项对账（Task 8 / spec D1）。

口径（写死）：
- 只处理 `profiles.PRODUCTION_KEYS`（生产档案）；legacy 基线不参与对账。
- 在线模式：`urllib.request` 拉 `https://huggingface.co/{model_id}/raw/main/config.json`
  （超时 30s、User-Agent 标注 `cx-steer-meta`），把原文 sha256、来源 URL、拉取时间与
  抽取出的 `text_config` 架构字段一并落 `{out}/{key}.json`；
- 离线模式：读已存在的快照（不重写）；缺失则用 `profiles.py` 内置值合成快照并标注
  `_source="embedded"`（`_sha256` 为合成 config 的规范化 UTF-8 字节哈希）；
- 每个档案都与 `profiles.py` 逐项对账并打印「一致 / 不一致」；**任一项不一致 → exit 1**
  （禁止静默漂移；profiles.py 的修改必须先过本工具）。
- `layer_types` 允许 config 给 `full`/`linear` 字符串列表，或只给 `full_attention_interval`
  区间整数；两种形态统一换算成 `("full"|"linear", ...)` 元组后与 profile 比对。

用法::

    python tools/fetch_model_meta.py            # 在线拉取 + 落盘 + 对账
    python tools/fetch_model_meta.py --offline  # 读本地快照（缺失则用内置值合成）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `python tools/fetch_model_meta.py` 时保证可 import cx_steer
    sys.path.insert(0, str(ROOT))

from cx_steer.profiles import PRODUCTION_KEYS, get_profile  # noqa: E402
from cx_steer.types import ModelProfile  # noqa: E402

SNAPSHOT_SCHEMA_VERSION = 1
HF_RAW_URL = "https://huggingface.co/{model_id}/raw/main/config.json"
USER_AGENT = "cx-steer-meta/1.0 (CX-S model meta fetch tool)"
TIMEOUT_S = 30.0
DEFAULT_OUT = "data/model_meta"

#: 从 `text_config` 抽取的架构字段（顺序即快照字段顺序）
ARCH_FIELDS: tuple[str, ...] = (
    "num_hidden_layers",
    "hidden_size",
    "hc_count",
    "hc_lowrank",
    "layer_types",
    "full_attention_interval",
    "num_experts",
    "num_experts_per_tok",
    "moe_intermediate_size",
    "shared_expert_intermediate_size",
    "num_attention_heads",
    "num_key_value_heads",
    "head_dim",
    "linear_num_key_heads",
    "linear_num_value_heads",
    "linear_key_head_dim",
    "linear_value_head_dim",
    "linear_conv_kernel_dim",
    "vocab_size",
    "max_position_embeddings",
    "ple_embed_dim",
    "ple_layer_ids",
    "ple_conv_kernel_size",
    "ngram_size",
    "ngram_vocab_size_base",
    "ngram_heads_per_ngram",
    "ngram_split_parts",
    "ngram_vocab_divisible_by",
    "indexer_budget",
    "indexer_compress_ratio",
    "indexer_head_dim",
    "indexer_kv_heads",
    "indexer_n_heads",
    "mtp_num_hidden_layers",
)

#: config 键 → `ModelProfile` 字段（整数字段）
_SCALAR_FIELDS: tuple[tuple[str, str], ...] = (
    ("num_hidden_layers", "num_layers"),
    ("hidden_size", "hidden_size"),
    ("num_experts", "num_experts"),
    ("num_experts_per_tok", "experts_per_tok"),
    ("moe_intermediate_size", "moe_intermediate_size"),
    ("shared_expert_intermediate_size", "shared_expert_intermediate_size"),
    ("num_attention_heads", "num_attention_heads"),
    ("num_key_value_heads", "num_key_value_heads"),
    ("head_dim", "head_dim"),
    ("linear_num_key_heads", "linear_num_key_heads"),
    ("linear_num_value_heads", "linear_num_value_heads"),
    ("linear_key_head_dim", "linear_key_head_dim"),
    ("linear_value_head_dim", "linear_value_head_dim"),
    ("linear_conv_kernel_dim", "linear_conv_kernel_dim"),
    ("vocab_size", "vocab_size"),
    ("max_position_embeddings", "max_position_embeddings"),
    ("mtp_num_hidden_layers", "mtp_num_hidden_layers"),
)

#: 可选子规格（PLE / n-gram / indexer）：config 键 → spec 字段
_PLE_FIELDS: tuple[tuple[str, str], ...] = (
    ("ple_embed_dim", "embed_dim"),
    ("ple_layer_ids", "layer_ids"),
    ("ple_conv_kernel_size", "conv_kernel_size"),
)
_NGRAM_FIELDS: tuple[tuple[str, str], ...] = (
    ("ngram_size", "ngram_size"),
    ("ngram_vocab_size_base", "vocab_size_base"),
    ("ngram_heads_per_ngram", "heads_per_ngram"),
    ("ngram_split_parts", "split_parts"),
    ("ngram_vocab_divisible_by", "vocab_divisible_by"),
)
_INDEXER_FIELDS: tuple[tuple[str, str], ...] = (
    ("indexer_budget", "budget"),
    ("indexer_compress_ratio", "compress_ratio"),
    ("indexer_head_dim", "head_dim"),
    ("indexer_kv_heads", "kv_heads"),
    ("indexer_n_heads", "n_heads"),
)

_LAYER_TYPE_ALIASES: dict[str, str] = {
    "full": "full",
    "full_attention": "full",
    "qsa": "full",
    "linear": "linear",
    "linear_attention": "linear",
    "gdn": "linear",
}

#: 同一架构字段在 HF config 里的多种键名（首个为当前真实 config 用名，其余为兼容别名）。
#: 快照 `text_config` 统一落到 `ARCH_FIELDS` 的规范键名，`raw_config` 保留原文。
_CONFIG_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "ngram_heads_per_ngram": ("heads_per_ngram", "ngram_heads_per_ngram"),
    "ngram_split_parts": ("split_ngram_parts", "ngram_split_parts"),
    "ngram_vocab_divisible_by": (
        "make_ngram_vocab_size_divisible_by",
        "ngram_vocab_divisible_by",
    ),
}

_MISSING = object()


def _config_keys(key: str) -> tuple[str, ...]:
    """规范字段名 → config 里的候选键名（按优先级）。"""
    return _CONFIG_KEY_ALIASES.get(key, (key,))


def _lookup(cfg: Mapping[str, Any], key: str) -> tuple[Any, bool]:
    """按别名优先级取 config 字段：返回 `(值, 是否存在)`。"""
    for candidate in _config_keys(key):
        if candidate in cfg:
            return cfg[candidate], True
    return None, False


# --------------------------------------------------------------------------
# config 解析
# --------------------------------------------------------------------------
def _text_config_of(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """取 `text_config` 内层（HF MoE config 把架构字段放这一层）；无则原样返回。"""
    if isinstance(raw, Mapping):
        inner = raw.get("text_config")
        if isinstance(inner, Mapping):
            return inner
    return raw


def extract_text_config(raw_config: Mapping[str, Any]) -> dict[str, Any]:
    """抽取 `text_config` 的架构字段（规范键名；只保留 config 里真实存在的字段）。"""
    cfg = _text_config_of(raw_config)
    out: dict[str, Any] = {}
    for key in ARCH_FIELDS:
        value, found = _lookup(cfg, key)
        if found:
            out[key] = value
    return out


def normalize_layer_types(
    value: Any, *, num_layers: int | None = None, interval: int | None = None
) -> tuple[str, ...] | None:
    """把 `layer_types` 统一换算成 `("full"|"linear", ...)` 元组。

    接受三种形态：
    - `["linear", "full", ...]`（字符串列表，长度自由，与 profile 逐层比）；
    - 区间整数 `n`（每 n 层一个 full attention，即 `(i+1) % n == 0`）；
    - `None` + `full_attention_interval=n`（同上）。
    无法识别 / 长度不足时返回 `None`（由调用方报「格式非法」）。
    """
    if value is None:
        value = interval
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        step = int(value)
        if step <= 0 or num_layers is None or num_layers <= 0:
            return None
        return tuple("full" if (i + 1) % step == 0 else "linear" for i in range(num_layers))
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            mapped = _LAYER_TYPE_ALIASES.get(str(item).strip().lower())
            if mapped is None:
                return None
            out.append(mapped)
        return tuple(out)
    return None


def profile_full_attention_interval(profile: ModelProfile) -> int | None:
    """从 profile 的 full attention 索引反推区间整数（非均匀 → None）。"""
    full = profile.full_attention_indices
    if not full:
        return None
    interval = int(full[0]) + 1
    if tuple(range(interval - 1, profile.num_layers, interval)) != tuple(full):
        return None
    return interval


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int_eq(got: Any, want: Any) -> bool:
    if want is None:
        return False
    if _is_int(got):
        return int(got) == int(want)
    if isinstance(got, float) and float(got).is_integer():
        return int(got) == int(want)
    return False


def _layer_types_diff(profile: ModelProfile, norm: Sequence[str]) -> str:
    if len(norm) != len(profile.layer_types):
        return (
            f"layer_types: config 长度 {len(norm)} != profile.num_layers "
            f"{profile.num_layers}"
        )
    bad = [i for i, (a, b) in enumerate(zip(norm, profile.layer_types)) if a != b]
    return (
        f"layer_types: {len(bad)} 层不一致（首个 {bad[:5]}；"
        f"profile full@ {list(profile.full_attention_indices)}）"
    )


def _check_optional_spec(
    cfg: Mapping[str, Any],
    name: str,
    fields: Sequence[tuple[str, str]],
    spec: Any,
    add,
) -> None:
    present = [key for key, _ in fields if _lookup(cfg, key)[1]]
    if spec is None:
        add(
            name,
            None
            if not present
            else f"{name}: config 含 {present} 但 profile.{name} 为 None",
        )
        return
    if not present:
        add(name, f"{name}: config 缺字段 {[k for k, _ in fields]}（profile.{name} 非 None）")
        return

    diffs: list[str] = []
    for key, attr in fields:
        want = getattr(spec, attr)
        got, found = _lookup(cfg, key)
        if not found:
            diffs.append(f"{key} 缺字段（profile={want!r}）")
            continue
        if isinstance(want, (tuple, list)):
            got_norm = tuple(int(x) for x in got) if isinstance(got, (list, tuple)) else got
            if tuple(int(x) for x in want) != got_norm:
                diffs.append(f"{key}: profile={list(want)} config={got!r}")
        elif not _int_eq(got, want):
            diffs.append(f"{key}: profile={want!r} config={got!r}")
    add(name, None if not diffs else f"{name}: " + "；".join(diffs))


def check_profile_against_config(
    profile: ModelProfile, text_config: Mapping[str, Any]
) -> list[tuple[str, str | None]]:
    """逐项对账：返回 `[(字段标签, 差异描述或 None)]`（None = 一致）。"""
    if not isinstance(text_config, Mapping):
        raise TypeError(f"text_config 必须是映射，实际 {type(text_config)!r}")
    cfg = _text_config_of(text_config)
    checks: list[tuple[str, str | None]] = []

    def add(label: str, diff: str | None) -> None:
        checks.append((label, diff))

    for key, attr in _SCALAR_FIELDS:
        want = getattr(profile, attr)
        got = cfg.get(key, _MISSING)
        if got is _MISSING:
            add(key, f"{key}: config 缺字段（profile={want!r}）")
        elif not _int_eq(got, want):
            add(key, f"{key}: profile={want!r} config={got!r}")
        else:
            add(key, None)

    # hc（hc_count 缺省 = 无 hc → 单残差流）
    got_hc = cfg.get("hc_count", _MISSING)
    if got_hc is _MISSING:
        add(
            "hc_count",
            None
            if profile.n_streams == 1
            else f"hc_count: config 缺字段（profile.n_streams={profile.n_streams}）",
        )
    elif not _int_eq(got_hc, profile.n_streams):
        add("hc_count", f"hc_count: profile={profile.n_streams} config={got_hc!r}")
    else:
        add("hc_count", None)

    got_lr = cfg.get("hc_lowrank", _MISSING)
    want_lr = profile.hc_lowrank
    if got_lr is _MISSING:
        add(
            "hc_lowrank",
            None if want_lr is None else f"hc_lowrank: config 缺字段（profile={want_lr!r}）",
        )
    elif want_lr is None or not _int_eq(got_lr, want_lr):
        add("hc_lowrank", f"hc_lowrank: profile={want_lr!r} config={got_lr!r}")
    else:
        add("hc_lowrank", None)

    # layer_types（字符串列表 / interval 整数 / 仅 interval 字段）
    raw_lt = cfg.get("layer_types", _MISSING)
    raw_interval = cfg.get("full_attention_interval", _MISSING)
    norm = normalize_layer_types(
        None if raw_lt is _MISSING else raw_lt,
        num_layers=profile.num_layers,
        interval=None if raw_interval is _MISSING else raw_interval,
    )
    if norm is None:
        add(
            "layer_types",
            "layer_types: config 缺字段或格式非法"
            "（需 full/linear 字符串列表，或 full_attention_interval 正整数）",
        )
    elif tuple(norm) != tuple(profile.layer_types):
        add("layer_types", _layer_types_diff(profile, norm))
    else:
        add("layer_types", None)

    derived_interval = profile_full_attention_interval(profile)
    if raw_interval is _MISSING:
        add("full_attention_interval", None)
    elif not _int_eq(raw_interval, derived_interval):
        add(
            "full_attention_interval",
            f"full_attention_interval: profile 推导={derived_interval!r} config={raw_interval!r}",
        )
    else:
        add("full_attention_interval", None)

    _check_optional_spec(cfg, "ple", _PLE_FIELDS, profile.ple, add)
    _check_optional_spec(cfg, "ngram", _NGRAM_FIELDS, profile.ngram, add)
    _check_optional_spec(cfg, "indexer", _INDEXER_FIELDS, profile.indexer, add)
    return checks


def compare_profile_with_config(
    profile: ModelProfile, text_config: Mapping[str, Any]
) -> list[str]:
    """返回 profile 与 config 的差异列表（空列表 = 完全一致）。"""
    return [diff for _, diff in check_profile_against_config(profile, text_config) if diff]


# --------------------------------------------------------------------------
# 快照构造
# --------------------------------------------------------------------------
def config_from_profile(profile: ModelProfile) -> dict[str, Any]:
    """用 profiles 内置值合成等价 `config.json`（离线兜底，`_source="embedded"`）。"""
    cfg: dict[str, Any] = {
        "architectures": [profile.architecture],
        "model_type": profile.base_model_type,
        "layer_types": list(profile.layer_types),
    }
    interval = profile_full_attention_interval(profile)
    if interval is not None:
        cfg["full_attention_interval"] = interval
    for key, attr in _SCALAR_FIELDS:
        cfg[key] = getattr(profile, attr)
    if profile.n_streams > 1:
        cfg["hc_count"] = int(profile.n_streams)
    if profile.hc_lowrank is not None:
        cfg["hc_lowrank"] = int(profile.hc_lowrank)
    for name, fields, spec in (
        ("ple", _PLE_FIELDS, profile.ple),
        ("ngram", _NGRAM_FIELDS, profile.ngram),
        ("indexer", _INDEXER_FIELDS, profile.indexer),
    ):
        if spec is None:
            continue
        for key, attr in fields:
            value = getattr(spec, attr)
            cfg[_config_keys(key)[0]] = (
                list(value) if isinstance(value, (tuple, list)) else value
            )
    return {"text_config": cfg}


def _canonical_text_sha256(payload: Mapping[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_snapshot(
    profile: ModelProfile,
    *,
    raw_config: Mapping[str, Any],
    source: str,
    source_url: str,
    raw_sha256: str | None = None,
) -> dict[str, Any]:
    """组装快照负载（`_source="hf"` 时 `raw_sha256` 取原文响应字节哈希）。"""
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "key": profile.key,
        "model_id": profile.model_id,
        "model_tag": profile.model_tag,
        "architecture": profile.architecture,
        "_source": str(source),
        "_source_url": str(source_url),
        "_fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "_sha256": str(raw_sha256) if raw_sha256 else _canonical_text_sha256(raw_config),
        "text_config": extract_text_config(raw_config),
        "raw_config": dict(raw_config),
    }


def snapshot_text_config(snapshot: Mapping[str, Any]) -> Mapping[str, Any]:
    """取快照里的 `text_config`（兼容只有 `raw_config` 的旧快照）。"""
    inner = snapshot.get("text_config")
    if isinstance(inner, Mapping) and inner:
        return inner
    raw = snapshot.get("raw_config")
    if isinstance(raw, Mapping):
        return extract_text_config(raw)
    raise ValueError(f"快照缺 text_config / raw_config: {snapshot.get('key')!r}")


def write_snapshot(path: Path, snapshot: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(dict(snapshot), ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


def read_snapshot(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"快照顶层必须是对象: {path}")
    return payload


# --------------------------------------------------------------------------
# 在线拉取
# --------------------------------------------------------------------------
def fetch_raw_config(model_id: str) -> tuple[str, str]:
    """拉 HF `config.json`：返回 `(原文文本, 来源 URL)`。"""
    url = HF_RAW_URL.format(model_id=model_id)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:  # noqa: S310
        raw = resp.read()
    return raw.decode("utf-8"), url


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fetch_model_meta",
        description="HF config.json → 模型档案快照，并与 profiles.py 逐项对账（漂移即 exit 1）",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="离线模式：读本地快照；缺失则用 profiles.py 内置值合成（_source=embedded）",
    )
    parser.add_argument(
        "--out",
        default=DEFAULT_OUT,
        help=f"快照输出目录（默认 {DEFAULT_OUT}）",
    )
    return parser


def _resolve_snapshot(
    profile: ModelProfile, path: Path, *, offline: bool
) -> tuple[dict[str, Any], str]:
    """返回 `(snapshot, source)`；在线模式必定重写快照。"""
    if offline:
        if path.exists():
            snap = read_snapshot(path)
            return snap, str(snap.get("_source") or "snapshot")
        raw_config = config_from_profile(profile)
        snap = build_snapshot(
            profile,
            raw_config=raw_config,
            source="embedded",
            source_url=HF_RAW_URL.format(model_id=profile.model_id),
        )
        write_snapshot(path, snap)
        return snap, "embedded"

    text, url = fetch_raw_config(profile.model_id)
    try:
        raw_config = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{profile.model_id} config.json 非法 JSON: {exc}") from exc
    if not isinstance(raw_config, Mapping):
        raise ValueError(f"{profile.model_id} config.json 顶层必须是对象")
    snap = build_snapshot(
        profile,
        raw_config=raw_config,
        source="hf",
        source_url=url,
        raw_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    write_snapshot(path, snap)
    return snap, "hf"


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    total_bad = 0
    for key in PRODUCTION_KEYS:
        profile = get_profile(key)
        path = out_dir / f"{key}.json"
        try:
            snapshot, source = _resolve_snapshot(profile, path, offline=bool(args.offline))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(
                f"[失败] {profile.model_id}: 拉取 config.json 失败（{exc}）；"
                "可改用 --offline 读本地快照",
                file=sys.stderr,
            )
            return 2
        except ValueError as exc:
            print(f"[失败] {profile.model_id}: {exc}", file=sys.stderr)
            return 2

        checks = check_profile_against_config(profile, snapshot_text_config(snapshot))
        bad = [diff for _, diff in checks if diff]
        total_bad += len(bad)

        print(f"[{profile.model_id}] {path.as_posix()}（_source={source}）")
        for label, diff in checks:
            if diff is None:
                print(f"  [一致] {label}")
            else:
                print(f"  [不一致] {diff}")
        print(
            f"  → {len(checks) - len(bad)}/{len(checks)} 项一致"
            + (f"，{len(bad)} 项不一致" if bad else "")
        )

    if total_bad:
        print(
            f"[exit 1] 共 {total_bad} 项与 profiles.py 不一致："
            "先确认 config.json 是否真变更，再同步 profiles.py（禁止静默漂移）",
            file=sys.stderr,
        )
        return 1
    print(f"[ok] {len(PRODUCTION_KEYS)} 个生产档案与 profiles.py 完全一致")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
