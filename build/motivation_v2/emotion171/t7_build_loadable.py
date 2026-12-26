"""T7-a：把 T5 的 draft 方向表补成引擎可加载的整表（layers 1..39）。

背景：T5 的 `steer_vectors.json` 已统一为 **engine layer 19** 行（源 HF hidden_states[20]，
`engine_loadable=false`）。引擎的 JSON 方向表加载器
（`vendor/strata/engine/src/steer/steer_tables.cpp`）要求：
  * 每个出现的 slot 必须带满 layer 1..num_layers-1；
  * `assistant_axis` 必须带满 layer 1..num_layers-1，且每行单位化（|‖â‖-1| ≤ 1e-4）；
  * layer 0 若出现必须是零行。

层约定（T4e 2026-12-18 实测 + 人类裁决）：
  * T3 方向来自 HF `hidden_states[20]`；跨精度探针实测它与引擎 dump **layer 19** 严格对齐
    （方向余弦 0.9986），引擎 layer 20 与它只有 0.964（差 1 层）；
  * T5 已把源行映射为 engine layer 19；本表直接把 T5 的 layer 19 行写入引擎整表（其余层零向量），
    T7 注入也改为请求引擎 layer 19（QSA 组，见 t7_inject.py）。

本脚本按上述形状补表：
  * 方向：引擎 layer 19 写 T3 真实提取行（源 HF hidden_states[20]）；其余层填零向量；
  * assistant_axis：逐层沿用 `data/generated/calib_qwen36/steer_vectors.json` 的真实标定轴
    （同一模型 qwen3.6:35a3b 的真实残差标定，layer 1..39 单位化）；**不是本 12 词的方向证据**；
  * 不调用编译器：不触碰 T5 原产物。

输出：`data/generated/emotion171/steer_vectors_loadable.json`

产物固定带三个标记字段（本脚本写死，不可由参数覆盖）：`test_only=true` / `status="draft"` /
`warning="仅 T7 链路验证，不得用于生产注入"`——本表只服务 T7 链路验证，生产注入必须拒绝它。
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
T5_TABLE = GEN / "steer_vectors.json"
CALIB_TABLE = ROOT / "data" / "generated" / "calib_qwen36" / "steer_vectors.json"
OUT = GEN / "steer_vectors_loadable.json"

HIDDEN = 2048
NUM_LAYERS = 40
MAX_DIRS = 256
ACTIVE_LAYER = 19            # 引擎层号：HF hidden_states[20] == 引擎 dump layer 19（T4e 实测）
T5_ROW_LAYER = 19            # T5 steer_vectors.json 已统一为 engine layer 19 行
SOURCE_DIRECTION_LAYER = 20  # 源证据层号（HF hidden_states[20]）
AXIS_NORM_TOL = 1e-4

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} (elapsed {time.time() - T0:.1f}s)", flush=True)


def fail(msg: str) -> None:
    """错误输出并退出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} (elapsed {time.time() - T0:.1f}s)", flush=True)
    sys.exit(1)


def mirror_check(doc: dict) -> dict:
    """按 steer_tables.cpp::load_json 的规则做本地镜像校验（不给引擎前先自证形状）。"""
    if doc["hidden"] != HIDDEN or doc["num_layers"] != NUM_LAYERS or doc["max_dirs"] != MAX_DIRS:
        fail("header 与常量不符")
    axis = doc["assistant_axis"]
    for layer in range(1, NUM_LAYERS):
        row = np.asarray(axis[str(layer)], dtype=np.float64)
        if row.shape != (HIDDEN,):
            fail(f"axis[{layer}] 形状 {row.shape}")
        norm = float(np.sqrt((row * row).sum()))
        if abs(norm - 1.0) > AXIS_NORM_TOL:
            fail(f"axis[{layer}] 非单位化：|norm-1|={abs(norm - 1.0):.3e}")
    slots = sorted(int(k) for k in doc["directions"])
    if max(slots) >= MAX_DIRS:
        fail("slot 越界")
    nonzero_layers: dict[str, list[int]] = {}
    for slot in slots:
        layers_obj = doc["directions"][str(slot)]
        missing = [l for l in range(1, NUM_LAYERS) if str(l) not in layers_obj]
        if missing:
            fail(f"slot {slot} 缺层 {missing[:5]}")
        nz = []
        for l in range(1, NUM_LAYERS):
            row = np.asarray(layers_obj[str(l)], dtype=np.float32)
            if row.shape != (HIDDEN,):
                fail(f"slot {slot} layer {l} 形状 {row.shape}")
            if not np.isfinite(row).all():
                fail(f"slot {slot} layer {l} 含非有限值")
            if np.abs(row).max() > 0.0:
                nz.append(l)
        nonzero_layers[str(slot)] = nz
    return {"slots": len(slots), "nonzero_layers": nonzero_layers}


def main() -> None:
    """构造并落盘可加载方向表。"""
    t5 = json.loads(T5_TABLE.read_text(encoding="utf-8"))
    calib = json.loads(CALIB_TABLE.read_text(encoding="utf-8"))
    log(f"T5 slot={len(t5['directions'])} t5_row_layer={T5_ROW_LAYER} -> engine_layer={ACTIVE_LAYER}；"
        f"source_direction_layer={SOURCE_DIRECTION_LAYER}；calib axis 层数={len(calib['assistant_axis'])}")

    directions: dict[str, dict[str, list[float]]] = {}
    for slot_key, layers_obj in t5["directions"].items():
        if str(T5_ROW_LAYER) not in layers_obj:
            fail(f"slot {slot_key} 在 T5 表里没有 layer {T5_ROW_LAYER}")
        real = np.asarray(layers_obj[str(T5_ROW_LAYER)], dtype=np.float32)
        if real.shape != (HIDDEN,):
            fail(f"slot {slot_key} layer {T5_ROW_LAYER} 形状 {real.shape}")
        if abs(float(np.linalg.norm(real)) - 1.0) > 1e-4:
            fail(f"slot {slot_key} layer {T5_ROW_LAYER} 非单位向量")
        zero = [0.0] * HIDDEN
        row_map: dict[str, list[float]] = {}
        for layer in range(1, NUM_LAYERS):
            row_map[str(layer)] = real.tolist() if layer == ACTIVE_LAYER else zero
        directions[slot_key] = row_map

    axis: dict[str, list[float]] = {}
    for layer in range(1, NUM_LAYERS):
        row = np.asarray(calib["assistant_axis"][str(layer)], dtype=np.float64)
        axis[str(layer)] = [float(x) for x in row]

    doc = {
        "hidden": HIDDEN,
        "num_layers": NUM_LAYERS,
        "max_dirs": MAX_DIRS,
        "model": "qwen3.6:35a3b",
        "source": (
            "T5 steer_vectors.json (engine layer 19 row, source HF hidden_states[20] per T4e) "
            "+ zero rows elsewhere; assistant_axis borrowed from the real calib_qwen36 calibration"
        ),
        "layer": ACTIVE_LAYER,
        "source_direction_layer": SOURCE_DIRECTION_LAYER,
        "layer_mapping_note": (
            "T4e 2026-12-18: HF hidden_states[20] aligns with engine residual dump layer 19 "
            "(direction cosine 0.9986); engine layer 20 is one block later (0.964). "
            "T5 already stores the mapped engine layer 19 row."
        ),
        "calibrated_layers": [ACTIVE_LAYER],
        "zero_filled_layers": [l for l in range(1, NUM_LAYERS) if l != ACTIVE_LAYER],
        "engine_loadable": True,
        "engine_loadable_note": (
            "Shape follows steer_tables.cpp JSON loader (every slot carries layers 1..39, assistant_axis is unit "
            "length per layer). Rows outside layer 19 are all zeros, so those layers inject nothing and are never "
            "requested. NOTE: the engine's minimal JSON reader supports no unicode escapes, so this file is "
            "written as raw UTF-8 (never escape sequences); only the `warning` metadata field carries non-ASCII "
            "text."
        ),
        "status": "draft",
        "test_only": True,
        "warning": "仅 T7 链路验证，不得用于生产注入",
        "residual_norm_typical": t5.get("residual_norm_typical", 3.7017),
        "injection_scale": "h_t += c * h_norm(layer19) * v_hat (c = injection strength, h_norm from calib.json layer 19)",
        "directions": directions,
        "assistant_axis": axis,
    }

    report = mirror_check(doc)
    log(f"镜像校验 PASS：slots={report['slots']}，非零层={report['nonzero_layers']}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # 引擎的最小 JSON 读取器不支持 \uXXXX 转义：必须 ensure_ascii=False（UTF-8 原样写）
    text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False)
    if "\\u" in text:
        fail("产物含 \\u 转义，引擎读取器会报 bad escape")
    # 引擎的 JSON 字符串读取器按字节收集、只拒绝 <0x20 的原始控制字符（steer_tables.cpp::string），
    # 故 UTF-8 中文可被解析；但方向 / axis 载荷仍必须纯 ASCII，仅 `warning` 元数据允许非 ASCII。
    for key, value in doc.items():
        if key == "warning":
            continue
        chunk = json.dumps(value, ensure_ascii=False)
        if any(ord(ch) > 127 for ch in chunk):
            fail(f"字段 {key} 含非 ASCII 字符（方向 / axis 载荷必须纯 ASCII）")
    OUT.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    log(f"写入 {OUT}（{OUT.stat().st_size / 1e6:.1f} MB，sha256={digest[:16]}…）")


if __name__ == "__main__":
    main()
