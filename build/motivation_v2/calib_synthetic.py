#!/usr/bin/env python3
"""T10a 校准数据扩充 v2 · 合成场景族生成器（`source=synthetic_rendered`）。

只用 `numpy` + `PIL` 写 PNG（不引入任何新依赖）。设计依据：
`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
§2.2（`synthetic_rendered` = 程序生成的几何/色块/纹理图，可精确控制规则标签）
与 §2.3（`rule` / 构造标签**只对 `synthetic_rendered` 合法**）。

## 标签由构造参数显式决定（`labeling_mode=synthetic_constructed`）

| 维度 | 构造参数 | 档位 |
|---|---|---|
| `arousal_level` (0..4) | `amp` = 设计的相邻帧亮度偏移幅度（0/22/45/65/88）→ `clip(round(amp/20),0,4)` | 0..4 |
| `novelty_level` (0..4) | `delta` = 相对平滑底板的异质纹理混合权重（0/0.15/0.35/0.65/1.0） | 显式表 `NOVELTY_LEVEL_BY_DELTA` |
| `valence_direction` (-1/0/+1) | 底板色温档：暖 `mean(R-B)≈+155` / 中性 `≈0` / 冷 `≈−155` | 显式写在族定义里 |

## 为什么这样构造（三个轴互不串扰）

1. **帧间只施加对称亮度偏移** `[-amp/2, +amp/2, -amp/2]`：相邻帧亮度差都等于 `amp`、结构不变
   → `change_cos` / `temporal_ewma` 只反映 `amp`（arousal）。偏移取半幅，避免触顶裁切打折。
2. **底板统一为平滑纯色（只有色温不同）+ 异质纹理按 `delta` 混合**：
   低 `delta` 族互相贴近（只差色温与亮度），高 `delta` 族各自用**不同的**块噪声尺度，
   因此"离最近训练原型的距离"随 `delta` 增大（novelty）——高 `delta` 组内部也不互相靠近。
3. **底板色温是唯一强色相轴**：`k=3` 极性原型能对应暖/中性/冷三组（valence_direction）。

**边界声明**：`generalization_claim=false`。合成图不是真实照片，其上的校准只说明
"该特征在该合成域内与构造标签单调可复现"，**不得**外推到真实照片或宣称真实场景覆盖。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 320, 256
FRAMES_PER_FAMILY = 3
MICRO_NOISE_STD = 0.8  # 逐帧微噪声：保证帧字节不同（sha256 唯一），对亮度差贡献 <1

# 三档色温（高饱和、亮度接近 130，保证 ±amp/2 不触顶裁切）
HUE_COLORS = {
    "warm": (215, 95, 25),    # mean(R-B) = +190
    "neutral": (127, 127, 127),  # mean(R-B) = 0
    "cool": (25, 95, 215),    # mean(R-B) = -190
}
HUE_VALENCE = {"warm": 1, "neutral": 0, "cool": -1}

# 异质纹理混合权重 → novelty 档位（显式表，不做四舍五入推断）
NOVELTY_LEVEL_BY_DELTA = {0.0: 0, 0.15: 1, 0.35: 2, 0.65: 3, 1.0: 4}

# 36 个合成族：(family, 色温, delta, amp, 异质纹理块尺度, seed)
# 低 delta 族数量多且互相贴近；高 delta 族数量少且各自用不同纹理尺度（互不聚拢）。
# 色温配比 暖15 / 冷15 / 中性6：中性档本身不具备方向证据，占比过高只会稀释方向一致率。
SYNTH_SCENES = [
    # ---- novelty 0：平滑底板，无异质纹理（12 族：暖5 / 冷5 / 中性2）----
    {"family": "syn_n0_warm_a", "hue": "warm", "delta": 0.0, "amp": 0, "block": 2, "seed": 3101},
    {"family": "syn_n0_warm_b", "hue": "warm", "delta": 0.0, "amp": 45, "block": 2, "seed": 3102},
    {"family": "syn_n0_warm_c", "hue": "warm", "delta": 0.0, "amp": 88, "block": 2, "seed": 3103},
    {"family": "syn_n0_warm_d", "hue": "warm", "delta": 0.0, "amp": 22, "block": 2, "seed": 3104},
    {"family": "syn_n0_warm_e", "hue": "warm", "delta": 0.0, "amp": 65, "block": 2, "seed": 3105},
    {"family": "syn_n0_cool_a", "hue": "cool", "delta": 0.0, "amp": 22, "block": 2, "seed": 3106},
    {"family": "syn_n0_cool_b", "hue": "cool", "delta": 0.0, "amp": 65, "block": 2, "seed": 3107},
    {"family": "syn_n0_cool_c", "hue": "cool", "delta": 0.0, "amp": 0, "block": 2, "seed": 3108},
    {"family": "syn_n0_cool_d", "hue": "cool", "delta": 0.0, "amp": 88, "block": 2, "seed": 3109},
    {"family": "syn_n0_cool_e", "hue": "cool", "delta": 0.0, "amp": 45, "block": 2, "seed": 3110},
    {"family": "syn_n0_neu_a", "hue": "neutral", "delta": 0.0, "amp": 45, "block": 2, "seed": 3111},
    {"family": "syn_n0_neu_b", "hue": "neutral", "delta": 0.0, "amp": 0, "block": 2, "seed": 3112},
    # ---- novelty 1：轻微异质（8 族：暖3 / 冷3 / 中性2）----
    {"family": "syn_n1_warm_a", "hue": "warm", "delta": 0.15, "amp": 22, "block": 2, "seed": 3201},
    {"family": "syn_n1_warm_b", "hue": "warm", "delta": 0.15, "amp": 65, "block": 4, "seed": 3202},
    {"family": "syn_n1_warm_c", "hue": "warm", "delta": 0.15, "amp": 0, "block": 8, "seed": 3203},
    {"family": "syn_n1_cool_a", "hue": "cool", "delta": 0.15, "amp": 45, "block": 2, "seed": 3204},
    {"family": "syn_n1_cool_b", "hue": "cool", "delta": 0.15, "amp": 0, "block": 4, "seed": 3205},
    {"family": "syn_n1_cool_c", "hue": "cool", "delta": 0.15, "amp": 88, "block": 8, "seed": 3206},
    {"family": "syn_n1_neu_a", "hue": "neutral", "delta": 0.15, "amp": 22, "block": 4, "seed": 3207},
    {"family": "syn_n1_neu_b", "hue": "neutral", "delta": 0.15, "amp": 65, "block": 8, "seed": 3208},
    # ---- novelty 2：中度异质（6 族：暖2 / 冷3 / 中性1）----
    {"family": "syn_n2_warm_a", "hue": "warm", "delta": 0.35, "amp": 88, "block": 2, "seed": 3301},
    {"family": "syn_n2_warm_b", "hue": "warm", "delta": 0.35, "amp": 45, "block": 8, "seed": 3302},
    {"family": "syn_n2_cool_a", "hue": "cool", "delta": 0.35, "amp": 65, "block": 4, "seed": 3303},
    {"family": "syn_n2_cool_b", "hue": "cool", "delta": 0.35, "amp": 22, "block": 8, "seed": 3304},
    {"family": "syn_n2_cool_c", "hue": "cool", "delta": 0.35, "amp": 0, "block": 2, "seed": 3305},
    {"family": "syn_n2_neu_a", "hue": "neutral", "delta": 0.35, "amp": 88, "block": 8, "seed": 3306},
    # ---- novelty 3：强异质（6 族：暖3 / 冷2 / 中性1）----
    {"family": "syn_n3_warm_a", "hue": "warm", "delta": 0.65, "amp": 65, "block": 4, "seed": 3401},
    {"family": "syn_n3_warm_b", "hue": "warm", "delta": 0.65, "amp": 0, "block": 16, "seed": 3402},
    {"family": "syn_n3_warm_c", "hue": "warm", "delta": 0.65, "amp": 22, "block": 12, "seed": 3403},
    {"family": "syn_n3_cool_a", "hue": "cool", "delta": 0.65, "amp": 45, "block": 8, "seed": 3404},
    {"family": "syn_n3_cool_b", "hue": "cool", "delta": 0.65, "amp": 88, "block": 16, "seed": 3405},
    {"family": "syn_n3_neu_a", "hue": "neutral", "delta": 0.65, "amp": 22, "block": 4, "seed": 3406},
    # ---- novelty 4：纯异质纹理（4 族：暖2 / 冷2，纹理尺度互不相同，避免互相聚拢）----
    {"family": "syn_n4_warm_a", "hue": "warm", "delta": 1.0, "amp": 22, "block": 2, "seed": 3501},
    {"family": "syn_n4_warm_b", "hue": "warm", "delta": 1.0, "amp": 0, "block": 12, "seed": 3502},
    {"family": "syn_n4_cool_a", "hue": "cool", "delta": 1.0, "amp": 65, "block": 6, "seed": 3503},
    {"family": "syn_n4_cool_b", "hue": "cool", "delta": 1.0, "amp": 88, "block": 24, "seed": 3504},
]


def _alien_field(seed: int, block: int) -> np.ndarray:
    """按族 seed / 块尺度生成块噪声（值域 0..1）：同族三帧共用，族间互不相同。"""
    block = int(max(1, block))
    bh, bw = max(1, H // block), max(1, W // block)
    rng = np.random.default_rng(seed)
    small = rng.normal(0.0, 1.0, (bh, bw)).astype(np.float32)
    field = np.kron(small, np.ones((block, block), dtype=np.float32))[:H, :W]
    if field.shape != (H, W):
        pad = np.zeros((H, W), dtype=np.float32)
        pad[: field.shape[0], : field.shape[1]] = field
        field = pad
    lo, hi = float(field.min()), float(field.max())
    return (field - lo) / max(1e-6, hi - lo)


def _hue_plane(hue: str, warm_rgb: np.ndarray, cool_rgb: np.ndarray, neutral_rgb: np.ndarray) -> np.ndarray:
    """把"色温"落成 (H,W,3) 平面。

    - `warm` / `cool`：整幅取该色温；
    - `neutral`：**左半暖 / 右半冷**（`mean(R-B)≈0`）。用"半边对撞"而非常规灰色，
      是为了让中性档在特征空间里落在暖/冷两簇之间（原型投票才可能给出"无方向"），
      否则纯灰会被并入某一色温簇，中性档永远不可判定。
    """
    if hue == "warm":
        return np.broadcast_to(warm_rgb, (H, W, 3)).copy()
    if hue == "cool":
        return np.broadcast_to(cool_rgb, (H, W, 3)).copy()
    out = np.empty((H, W, 3), dtype=np.float32)
    out[:, : W // 2, :] = warm_rgb
    out[:, W // 2:, :] = cool_rgb
    return out


def _render_plane(hue: str, seed: int, block: int) -> tuple[np.ndarray, np.ndarray]:
    """返回 (平滑底板, 异质纹理)，两者都按族色温染色，中性档用左右对撞。"""
    warm = np.asarray(HUE_COLORS["warm"], dtype=np.float32)
    cool = np.asarray(HUE_COLORS["cool"], dtype=np.float32)
    base = _hue_plane(hue, warm, cool, np.asarray(HUE_COLORS["neutral"], dtype=np.float32))
    field = _alien_field(seed, block)
    lattice = (106.0 + (field - 0.5) * 84.0)[:, :, None]
    alien = np.empty((H, W, 3), dtype=np.float32)
    warm_tint = (warm - float(warm.mean())) * 0.85
    cool_tint = (cool - float(cool.mean())) * 0.85
    if hue == "warm":
        alien[:] = lattice + warm_tint[None, None, :]
    elif hue == "cool":
        alien[:] = lattice + cool_tint[None, None, :]
    else:
        alien[:, : W // 2, :] = lattice[:, : W // 2, :] + warm_tint[None, None, :]
        alien[:, W // 2:, :] = lattice[:, W // 2:, :] + cool_tint[None, None, :]
    return base, np.clip(alien, 0.0, 255.0)


def frame_offsets(amp: float) -> list[float]:
    """帧间亮度偏移序列：相邻差都等于 amp，且相对底板对称（避免触顶裁切）。"""
    half = float(amp) / 2.0
    return [-half, half, -half][:FRAMES_PER_FAMILY]


def render_family(spec: dict) -> list[np.ndarray]:
    """渲染一个族的三帧 uint8 图像：底板 + delta·异质纹理 + 亮度偏移 + 逐帧微噪声。"""
    base, alien = _render_plane(spec["hue"], spec["seed"], spec["block"])
    delta = float(spec["delta"])
    mixed = (1.0 - delta) * base + delta * alien
    frames = []
    for t, off in enumerate(frame_offsets(spec["amp"])):
        rng = np.random.default_rng((int(spec["seed"]) << 4) + t)
        noisy = mixed + off + rng.normal(0.0, MICRO_NOISE_STD, (H, W, 3)).astype(np.float32)
        frames.append(np.clip(np.rint(noisy), 0, 255).astype(np.uint8))
    return frames


def constructed_labels(spec: dict) -> dict:
    """由构造参数直接给出标签（不读像素）：三档映射见模块头部表格。"""
    return {
        "arousal_level": int(np.clip(int(round(float(spec["amp"]) / 20.0)), 0, 4)),
        "novelty_level": int(NOVELTY_LEVEL_BY_DELTA[float(spec["delta"])]),
        "valence_direction": int(HUE_VALENCE[spec["hue"]]),
    }


def materialize(out_dir: Path) -> list[dict]:
    """把全部合成族写成 PNG，返回逐图元数据（路径 / sha256 / 构造参数 / 构造标签）。"""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for spec in SYNTH_SCENES:
        frames = render_family(spec)
        labels = constructed_labels(spec)
        for t, arr in enumerate(frames):
            image_id = f"{spec['family']}_f{t}"
            path = out_dir / f"{image_id}.png"
            Image.fromarray(arr, mode="RGB").save(path, format="PNG", optimize=True)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            rows.append({
                "image_id": image_id,
                "abs_path": path,
                "rel_path": str(path.relative_to(Path(__file__).resolve().parents[2])).replace("\\", "/"),
                "family": spec["family"],
                "frame_index": t,
                "sha256": digest,
                "provenance": "synthetic_rendered",
                "content_class": "synthetic_constructed_scene",
                "labeling_mode": "synthetic_constructed",
                "generalization_claim": False,
                "constructed": {
                    "hue": spec["hue"],
                    "hue_rgb": list(HUE_COLORS[spec["hue"]]),
                    "delta": float(spec["delta"]),
                    "amp": float(spec["amp"]),
                    "alien_block": int(spec["block"]),
                    "valence": int(HUE_VALENCE[spec["hue"]]),
                    "seed": int(spec["seed"]),
                    "frame_offsets": frame_offsets(spec["amp"]),
                },
                "labels": labels,
            })
    return rows
