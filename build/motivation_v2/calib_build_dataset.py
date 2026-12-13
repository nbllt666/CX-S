#!/usr/bin/env python3
"""T10a 视觉校准 · 数据集构建 v2（扩充：真实图 + synthetic_rendered 合成场景）+ C1/C2/C3 特征抽取。

口径来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
§1.2 特征→维度绑定表、§2.1 场景定义、§2.2 来源与授权、§2.3 标注口径、§2.4 按场景分组划分。

v2 相对 v1 的改动（只动本文件与 `data/reports/motivation_v2/` 产出）：
1. 真实图从 20 张扩到全仓 `vendor/` 内全部可用图（png/jpg/webp/bmp/gif），**按 sha256 去重**，
   逐个记录来源路径与授权状态（仓内 vendor 全部记 `internal_fixture`）；GIF 动图抽帧得到唯一
   具备真实时间推进的族。
2. 真实图不足 30 场景，按设计 §2.2 允许的 `synthetic_rendered` 引入合成场景族
   （见 `calib_synthetic.py`），标签由构造参数显式决定（`labeling_mode=synthetic_constructed`），
   并显式标注 `generalization_claim=false`。
3. 场景按族内 2~3 帧非重叠切分（v1 只取相邻两帧）；**划分改为按族整组**（`group_by_scene` 的
   族级强化），防止同族相邻帧跨 train/holdout 泄漏。v1 的 `assign_split` 存在"划分列表与场景顺序
   错位"的缺陷（返回顺序为 hash 序、却按 scenes 顺序 zip），v2 一并修正。
4. 输出仍只落 `data/reports/motivation_v2/`；合成图落 `build/motivation_v2/synthetic_v2/`。

终端输出格式：`<timestamp> [INFO|ERROR] <msg> elapsed=<s>`
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calib_synthetic import SYNTH_SCENES, materialize as materialize_synthetic  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports" / "motivation_v2"
MODELS = ROOT / "data" / "models" / "motivation_v2"
SHARDS = MODELS / "native-bf16"
NATIVE_INDEX = REPORTS / "qwen36_native_index.json"
SYNTH_DIR = ROOT / "build" / "motivation_v2" / "synthetic_v2"
GIF_FRAME_DIR = ROOT / "build" / "motivation_v2" / "real_derived"

OUT_DATASET = REPORTS / "t10a_calibration_dataset.jsonl"
OUT_META = REPORTS / "t10a_calibration_dataset_meta.json"
OUT_EMB = REPORTS / "t10a_calibration_embeddings.npz"

# C3/C4 超参（设计 §3.3 / §3.4 草案值，不改动）
K_LEVEL = 5
K_POLARITY = 3
KMEANS_MAX_ITER = 20
KMEANS_TOL = 1e-4
Q_LOW = 5.0
Q_HIGH = 95.0
HALF_LIFE_S = 12.0
FRAME_DT_S = 1.0  # 场景内无采集时间戳，统一按 1.0 s 间隔（合成口径，非实测）
SPLIT_SEED = 20261212
PROTOTYPE_VALENCE_EPS = 1e-6
MIN_HOLDOUT_SCENES = 10

# 真实图清单：(image_id, 仓库相对路径, family, content_class)
# 只读，不复制不改动原文件；provenance 一律 internal_fixture。
# family 决定场景切分与划分分组（同族整组落在同一侧）。
REAL_IMAGES = [
    # ---- v1 已在用的 20 张（截图 / 示意图 / 测试图）----
    ("pic_shapes", "vendor/strata/terminal/tools/qwen35/pictures/shapes.png", "pictures", "test_picture"),
    ("pic_code4217", "vendor/strata/terminal/tools/qwen35/pictures/code4217.png", "pictures", "test_picture"),
    ("pic_big1024", "vendor/strata/terminal/tools/qwen35/pictures/big1024.png", "pictures", "test_picture"),
    ("pre_requests80_detail", "vendor/strata/docs/terminal-previews/requests-80-detail.png", "terminal_previews", "screenshot"),
    ("pre_serving110_batch", "vendor/strata/docs/terminal-previews/serving-110-batch-sample.png", "terminal_previews", "screenshot"),
    ("pre_serving110_color", "vendor/strata/docs/terminal-previews/serving-110-color.png", "terminal_previews", "screenshot"),
    ("pre_serving110_inflight", "vendor/strata/docs/terminal-previews/serving-110-stage-inflight.png", "terminal_previews", "screenshot"),
    ("pre_serving110_stages", "vendor/strata/docs/terminal-previews/serving-110-stages.png", "terminal_previews", "screenshot"),
    ("pre_serving80_light", "vendor/strata/docs/terminal-previews/serving-80-light.png", "terminal_previews", "screenshot"),
    ("pre_serving80_slot", "vendor/strata/docs/terminal-previews/serving-80-slot-detail.png", "terminal_previews", "screenshot"),
    ("media_app_chat", "vendor/strata/docs/media/app-chat.png", "media", "screenshot"),
    ("media_terminal_monitor", "vendor/strata/docs/media/terminal-monitor.png", "media", "screenshot"),
    ("media_runpagoda", "vendor/strata/docs/media/runpagoda.png", "media", "screenshot"),
    ("media_pagoda_preview", "vendor/strata/docs/media/pagoda-preview.webp", "media", "screenshot"),
    ("bench_monitor_decode", "vendor/strata/docs/bench-results/2026-10-08-community-2x-rtx3080-20gb-ud-q4-k-xl-512k-pool/images/monitor-decode-109.png", "bench", "chart"),
    ("bench_monitor_prefill", "vendor/strata/docs/bench-results/2026-10-08-community-2x-rtx3080-20gb-ud-q4-k-xl-512k-pool/images/monitor-prefill-3124.png", "bench", "chart"),
    ("bench_p4_roofline", "vendor/strata/docs/bench-results/2026-10-09-community-p4-prefill-roofline/p4-prefill-roofline.png", "bench", "chart"),
    ("bench_overview", "vendor/strata/docs/bench-results/2026-10-09-rope-yarn-long-context/overview.png", "bench", "chart"),
    ("engine_pic448", "vendor/strata/engine/tests/qwen4/data/pic_448.png", "engine_tests", "test_picture"),
    ("host_poster", "vendor/strata/app/host/public/examples/fieldnotes-motion-poster.png", "host_poster", "poster"),
    # ---- v2 新增：favicon 浅色 / 深色族 ----
    ("fav_l16", "vendor/strata/app/host/public/favicon-16.png", "favicon_light", "app_asset"),
    ("fav_l32", "vendor/strata/app/host/public/favicon-32.png", "favicon_light", "app_asset"),
    ("fav_l48", "vendor/strata/app/host/public/favicon-48.png", "favicon_light", "app_asset"),
    ("apple_touch_icon", "vendor/strata/app/host/public/apple-touch-icon.png", "favicon_light", "app_asset"),
    ("fav_d16", "vendor/strata/app/host/public/favicon-dark-16.png", "favicon_dark", "app_asset"),
    ("fav_d32", "vendor/strata/app/host/public/favicon-dark-32.png", "favicon_dark", "app_asset"),
    ("fav_d48", "vendor/strata/app/host/public/favicon-dark-48.png", "favicon_dark", "app_asset"),
    # ---- v2 新增：品牌 logo（浅/深两版）----
    ("brand_tm", "vendor/strata/docs/media/models/thinking-machines.png", "brand_logo", "logo"),
    ("brand_tm_white", "vendor/strata/docs/media/models/thinking-machines-white.png", "brand_logo", "logo"),
    # ---- v2 新增：安装包美术 ----
    ("nsis_sidebar", "vendor/strata/app/desktop/src-tauri/nsis/sidebar.bmp", "installer_art", "app_asset"),
    ("nsis_header", "vendor/strata/app/desktop/src-tauri/nsis/header.bmp", "installer_art", "app_asset"),
    # ---- v2 新增：桌面前端图标（同一美术的多尺寸变体）----
    ("ico_desktop_32", "vendor/strata/app/desktop/src-tauri/icons/32x32.png", "app_icon_scale", "app_asset"),
    ("ico_desktop_64", "vendor/strata/app/desktop/src-tauri/icons/64x64.png", "app_icon_scale", "app_asset"),
    ("ico_desktop_128", "vendor/strata/app/desktop/src-tauri/icons/128x128.png", "app_icon_scale", "app_asset"),
    ("ico_desktop_128_2x", "vendor/strata/app/desktop/src-tauri/icons/128x128@2x.png", "app_icon_scale", "app_asset"),
    ("ico_desktop_main", "vendor/strata/app/desktop/src-tauri/icons/icon.png", "app_icon_scale", "app_asset"),
    ("ico_host_192", "vendor/strata/app/host/public/icon-192.png", "app_icon_scale", "app_asset"),
    ("ico_host_512", "vendor/strata/app/host/public/icon-512.png", "app_icon_scale", "app_asset"),
    # ---- v2 新增：Windows 商店方形图 ----
    ("sq_logo_30", "vendor/strata/app/desktop/src-tauri/icons/Square30x30Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_44", "vendor/strata/app/desktop/src-tauri/icons/Square44x44Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_71", "vendor/strata/app/desktop/src-tauri/icons/Square71x71Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_89", "vendor/strata/app/desktop/src-tauri/icons/Square89x89Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_107", "vendor/strata/app/desktop/src-tauri/icons/Square107x107Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_142", "vendor/strata/app/desktop/src-tauri/icons/Square142x142Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_150", "vendor/strata/app/desktop/src-tauri/icons/Square150x150Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_284", "vendor/strata/app/desktop/src-tauri/icons/Square284x284Logo.png", "desktop_square_logo", "app_asset"),
    ("sq_logo_310", "vendor/strata/app/desktop/src-tauri/icons/Square310x310Logo.png", "desktop_square_logo", "app_asset"),
    # ---- v2 新增：Android 启动图标（前景 / 圆角 / 常规，各密度）----
    ("and_l_mdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-mdpi/ic_launcher.png", "android_launcher", "app_asset"),
    ("and_l_hdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-hdpi/ic_launcher.png", "android_launcher", "app_asset"),
    ("and_l_xhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xhdpi/ic_launcher.png", "android_launcher", "app_asset"),
    ("and_l_xxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxhdpi/ic_launcher.png", "android_launcher", "app_asset"),
    ("and_l_xxxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxxhdpi/ic_launcher.png", "android_launcher", "app_asset"),
    ("and_f_mdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-mdpi/ic_launcher_foreground.png", "android_foreground", "app_asset"),
    ("and_f_hdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-hdpi/ic_launcher_foreground.png", "android_foreground", "app_asset"),
    ("and_f_xhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xhdpi/ic_launcher_foreground.png", "android_foreground", "app_asset"),
    ("and_f_xxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxhdpi/ic_launcher_foreground.png", "android_foreground", "app_asset"),
    ("and_f_xxxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxxhdpi/ic_launcher_foreground.png", "android_foreground", "app_asset"),
    ("and_r_mdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-mdpi/ic_launcher_round.png", "android_launcher_round", "app_asset"),
    ("and_r_hdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-hdpi/ic_launcher_round.png", "android_launcher_round", "app_asset"),
    ("and_r_xhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xhdpi/ic_launcher_round.png", "android_launcher_round", "app_asset"),
    ("and_r_xxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxhdpi/ic_launcher_round.png", "android_launcher_round", "app_asset"),
    ("and_r_xxxhdpi", "vendor/strata/app/desktop/src-tauri/icons/android/mipmap-xxxhdpi/ic_launcher_round.png", "android_launcher_round", "app_asset"),
    # ---- v2 新增：iOS AppIcon 全尺寸 ----
    ("ios_20_1x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-20x20@1x.png", "ios_appicon", "app_asset"),
    ("ios_20_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-20x20@2x.png", "ios_appicon", "app_asset"),
    ("ios_20_3x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-20x20@3x.png", "ios_appicon", "app_asset"),
    ("ios_29_1x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-29x29@1x.png", "ios_appicon", "app_asset"),
    ("ios_29_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-29x29@2x.png", "ios_appicon", "app_asset"),
    ("ios_29_3x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-29x29@3x.png", "ios_appicon", "app_asset"),
    ("ios_40_1x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-40x40@1x.png", "ios_appicon", "app_asset"),
    ("ios_40_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-40x40@2x.png", "ios_appicon", "app_asset"),
    ("ios_40_3x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-40x40@3x.png", "ios_appicon", "app_asset"),
    ("ios_60_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-60x60@2x.png", "ios_appicon", "app_asset"),
    ("ios_60_3x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-60x60@3x.png", "ios_appicon", "app_asset"),
    ("ios_76_1x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-76x76@1x.png", "ios_appicon", "app_asset"),
    ("ios_76_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-76x76@2x.png", "ios_appicon", "app_asset"),
    ("ios_835_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-83.5x83.5@2x.png", "ios_appicon", "app_asset"),
    ("ios_512_2x", "vendor/strata/app/desktop/src-tauri/icons/ios/AppIcon-512@2x.png", "ios_appicon", "app_asset"),
]

# GIF 抽帧：仓内唯一带真实时间推进的素材（36 帧动效）；抽 6 帧构成 2 个真实时序场景。
GIF_SOURCE = "vendor/strata/app/host/public/examples/fieldnotes-ideas.gif"
GIF_FRAME_INDICES = [0, 6, 12, 18, 24, 30]
GIF_FAMILY = "motion_graphic_frames"


def _ts() -> str:
    """返回本地时间戳字符串（终端日志用）。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(level: str, msg: str, t0: float | None = None) -> None:
    """按 rules-0 终端格式打印一行日志。"""
    elapsed = "" if t0 is None else f" elapsed={time.perf_counter() - t0:.2f}s"
    print(f"{_ts()} [{level}] {msg}{elapsed}", flush=True)


def sha256_file(path: Path) -> str:
    """分块计算文件 sha256。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json_bytes(obj) -> bytes:
    """canonical bytes：键排序 / UTF-8 / 无空格分隔符 / float 归一（对齐 canonicalization §4 口径）。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def content_sha256(path: Path) -> str:
    """图像内容指纹（字节级 sha256）。"""
    return sha256_file(path)


def image_stats(path: Path) -> dict:
    """像素统计：只用于真实图的 `rule` 标签与合成图的"设计值 vs 实测值"核对。"""
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        arr = np.asarray(rgb, dtype=np.float32)
    step = max(1, int(max(w, h) // 256))
    small = arr[::step, ::step, :]
    lum = 0.299 * small[:, :, 0] + 0.587 * small[:, :, 1] + 0.114 * small[:, :, 2]
    gy, gx = np.gradient(lum)
    grad = np.hypot(gx, gy)
    warmth = float(small[:, :, 0].mean() - small[:, :, 2].mean())
    return {
        "width": int(w),
        "height": int(h),
        "luminance_mean": float(lum.mean()),
        "gradient_mean": float(grad.mean()),
        "warmth_r_minus_b": warmth,
        "downsample_step": int(step),
    }


def rule_labels(images: list[dict]) -> dict:
    """真实图规则标签（绝对阈值、场景内局部计算、与划分无关）。

    - arousal_level(0..4)：帧间平均亮度绝对差 → clip(int(dL/20), 0, 4)
    - novelty_level(0..4)：图像梯度均值（纹理复杂度）→ clip(int(g/4), 0, 4)
    - valence_direction(-1/0/+1)：暖色偏移 → >+8 记 +1，<-8 记 -1，其余 0
    这三个标签来自像素统计，非人工标注，只用于链路冒烟，不得据此宣称任何准确率。
    """
    lums = [im["stats"]["luminance_mean"] for im in images]
    dl = float(np.mean([abs(lums[i] - lums[i - 1]) for i in range(1, len(lums))])) if len(lums) >= 2 else None
    grads = [im["stats"]["gradient_mean"] for im in images]
    warmth = float(np.mean([im["stats"]["warmth_r_minus_b"] for im in images]))
    arousal = None if dl is None else int(np.clip(int(dl / 20.0), 0, 4))
    novelty = int(np.clip(int(np.mean(grads) / 4.0), 0, 4))
    if warmth > 8.0:
        pol = 1
    elif warmth < -8.0:
        pol = -1
    else:
        pol = 0
    return {
        "arousal_level": arousal,
        "novelty_level": novelty,
        "valence_direction": pol,
        "label_rule": {
            "arousal_level": "clip(int(mean|lum_t - lum_{t-1}| / 20), 0, 4)",
            "novelty_level": "clip(int(mean_gradient / 4), 0, 4)",
            "valence_direction": "warmth>+8 -> +1; warmth<-8 -> -1; else 0",
        },
        "label_inputs": {
            "mean_abs_luminance_delta": dl,
            "mean_gradient": float(np.mean(grads)),
            "warmth_r_minus_b": warmth,
        },
    }


def partition_frames(n: int) -> list[tuple[int, int]]:
    """把族内 n 帧切成非重叠的 2~3 帧场景窗口（优先 3 帧，均衡分配）。

    n<2 返回空（单帧无法计算帧间变化，按设计 §2.1 显式排除，不补 0）。
    """
    if n < 2:
        return []
    k = max(1, min(int(math.ceil(n / 3.0)), n // 2))
    base, rem = divmod(n, k)
    spans, start = [], 0
    for i in range(k):
        size = base + (1 if i < rem else 0)
        spans.append((start, start + size))
        start += size
    return spans


def inventory_real_scenes(images: list[dict]) -> list[dict]:
    """真实图的场景清单（只登记，不进带标签的评估集）。

    设计 §2.3 明确 `rule` 标签**只对 `synthetic_rendered` 合法**；真实图既无人工标注、
    也无构造真值，因此其场景只作为"可用素材清点"记录，不参与任何指标计算。
    """
    by_family: dict[str, list[dict]] = {}
    for im in images:
        by_family.setdefault(im["family"], []).append(im)
    rows = []
    for family in sorted(by_family):
        frames = sorted(by_family[family], key=lambda x: x.get("frame_index", 0))
        spans = partition_frames(len(frames))
        for i, (s, e) in enumerate(spans):
            sel = frames[s:e]
            rows.append({
                "scene_id": f"{family}-{i:02d}",
                "family": family,
                "content_class": sel[0].get("content_class"),
                "frame_image_ids": [p["image_id"] for p in sel],
                "frame_paths": [p["rel_path"] for p in sel],
                "exclude_reason": "real_rule_label_illegal（设计 §2.3：rule/构造标签只对 synthetic_rendered 合法）",
            })
    return rows


def build_scenes(images: list[dict]) -> tuple[list[dict], dict]:
    """按族内 2~3 帧窗口构建场景；标签口径按来源分流（真实=像素规则 / 合成=构造参数）。"""
    by_family: dict[str, list[dict]] = {}
    for im in images:
        by_family.setdefault(im["family"], []).append(im)
    scenes: list[dict] = []
    excluded: dict[str, int] = {}
    for family in sorted(by_family):
        frames = sorted(by_family[family], key=lambda x: x.get("frame_index", 0))
        spans = partition_frames(len(frames))
        if not spans:
            excluded["single_frame_no_change"] = excluded.get("single_frame_no_change", 0) + len(frames)
            continue
        for i, (s, e) in enumerate(spans):
            sel = frames[s:e]
            synthetic = sel[0]["provenance"] == "synthetic_rendered"
            if synthetic:
                labels = dict(sel[0]["labels"])
                labels["label_source"] = "synthetic_constructed"
                labels["constructed"] = sel[0]["constructed"]
            else:
                labels = rule_labels(sel)
                labels["label_source"] = "pixel_rule"
            scenes.append(
                {
                    "scene_id": f"{family}-{i:02d}",
                    "family": family,
                    "frame_image_ids": [p["image_id"] for p in sel],
                    "frame_paths": [p["rel_path"] for p in sel],
                    "frame_content_sha256": [p["sha256"] for p in sel],
                    "frame_n_rows": [p["n_rows"] for p in sel],
                    "provenance": sel[0]["provenance"],
                    "content_class": sel[0]["content_class"],
                    "labeling_mode": "synthetic_constructed" if synthetic else "rule",
                    "generalization_claim": False if synthetic else None,
                    "labels": labels,
                }
            )
    return scenes, excluded


def assign_split(scenes: list[dict], seed: int, min_holdout: int = MIN_HOLDOUT_SCENES) -> list[str]:
    """按**族整组**划分（group_by_scene 的族级强化）：同族全部场景必落同一侧。

    族顺序由 `sha256(seed:family)` 排序确定（可复现、与内容无关）；末段整族进留出，
    直到留出场景数 ≥ max(min_holdout, round(总数/3))，且至少留 2 个训练场景。
    """
    by_family: dict[str, int] = {}
    for s in scenes:
        by_family[s["family"]] = by_family.get(s["family"], 0) + 1
    order = sorted(by_family, key=lambda f: hashlib.sha256(f"{seed}:family:{f}".encode()).hexdigest())
    total = len(scenes)
    target = max(min_holdout, int(round(total / 3.0)))
    holdout_families: set[str] = set()
    count = 0
    for family in order:
        if count >= target:
            break
        if total - (count + by_family[family]) < 2:
            continue
        holdout_families.add(family)
        count += by_family[family]
    return ["holdout" if s["family"] in holdout_families else "train" for s in scenes]


def extract_gif_frames(rel_path: str, indices: list[int], out_dir: Path) -> list[dict]:
    """从仓内 GIF 动图抽取指定帧并落为 PNG（派生文件只写 build/，不动原文件）。"""
    src = ROOT / rel_path
    if not src.is_file():
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    with Image.open(src) as im:
        total = int(getattr(im, "n_frames", 1))
        for order, idx in enumerate(indices):
            if idx >= total:
                continue
            im.seek(idx)
            rgb = im.convert("RGB")
            image_id = f"gif_frame_{idx:02d}"
            path = out_dir / f"{image_id}.png"
            rgb.save(path, format="PNG", optimize=True)
            rows.append({
                "image_id": image_id,
                "abs_path": path,
                "rel_path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "family": GIF_FAMILY,
                "frame_index": order,
                "sha256": sha256_file(path),
                "provenance": "internal_fixture",
                "content_class": "motion_graphic_frame",
                "derived_from": {"path": rel_path, "gif_frame_index": idx, "gif_total_frames": total},
            })
    return rows


def kmeans(x: np.ndarray, k: int, seed: int, max_iter: int = KMEANS_MAX_ITER, tol: float = KMEANS_TOL) -> tuple[np.ndarray, np.ndarray]:
    """纯 numpy 加权 k-means（k-means++ 初始化，确定性 seed）。返回 (centroids, assign)。"""
    n = x.shape[0]
    k = int(max(1, min(k, n)))
    rng = np.random.default_rng(seed)
    centroids = [x[rng.integers(n)]]
    for _ in range(1, k):
        d2 = np.min(
            np.stack([np.sum((x - c) ** 2, axis=1) for c in centroids], axis=0), axis=0
        )
        total = float(d2.sum())
        if total <= 0:
            centroids.append(x[rng.integers(n)])
            continue
        centroids.append(x[rng.choice(n, p=d2 / total)])
    c = np.stack(centroids).astype(np.float64)
    assign = np.zeros(n, dtype=np.int64)
    for _ in range(max_iter):
        dist = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
        new_assign = dist.argmin(axis=1)
        new_c = np.stack([x[new_assign == j].mean(axis=0) if np.any(new_assign == j) else c[j] for j in range(c.shape[0])])
        shift = float(np.linalg.norm(new_c - c))
        c, assign = new_c, new_assign
        if shift <= tol:
            break
    return c.astype(np.float32), assign


def robust_bounds(values: np.ndarray) -> tuple[float, float]:
    """训练划分上的 5% / 95% 分位（设计 §3.4）。"""
    v = np.asarray(values, dtype=np.float64)
    return float(np.percentile(v, Q_LOW)), float(np.percentile(v, Q_HIGH))


def robust_map(raw, q05: float, q95: float):
    """clip((raw - q05) / (q95 - q05), 0, 1)；q05 == q95 时返回 None（该维度不可标定）。"""
    if q95 - q05 <= 1e-12:
        return None
    return float(np.clip((float(raw) - q05) / (q95 - q05), 0.0, 1.0))


def load_probe():
    """加载 HF 视觉塔探针（复用 vision_internal_probe.py 口径，只读权重）。"""
    import torch
    from safetensors.torch import load_file
    from transformers import AutoImageProcessor, Qwen3_5MoeConfig, Qwen3_5MoeVisionModel

    cfg = Qwen3_5MoeConfig.from_pretrained(MODELS / "native-config.json")
    index = json.loads(NATIVE_INDEX.read_text(encoding="utf-8"))
    visual_keys = [k for k in index["weight_map"] if k.startswith("model.visual.")]
    shard_names = sorted({index["weight_map"][k] for k in visual_keys})
    state = {}
    for name in shard_names:
        state.update(load_file(str(SHARDS / name)))
    state = {k[len("model.visual."):]: v for k, v in state.items() if k.startswith("model.visual.")}
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = Qwen3_5MoeVisionModel(cfg.vision_config)
    missing, unexpected = model.load_state_dict(state, strict=False)
    if missing or unexpected:
        raise RuntimeError(f"state mismatch missing={missing[:5]} unexpected={unexpected[:5]}")
    model = model.to(device=device, dtype=dtype).eval()
    processor = AutoImageProcessor.from_pretrained(MODELS / "visual-processor", trust_remote_code=False)
    return {"torch": torch, "model": model, "processor": processor, "device": device, "dtype": str(dtype),
            "shards": shard_names, "visual_key_count": len(visual_keys)}


def encode_rows(probe: dict, path: Path) -> tuple[np.ndarray, int]:
    """单图一次前向 → pooler_output（SVE 行等价，n_rows × n_embd）。"""
    torch = probe["torch"]
    with Image.open(path) as im:
        image = im.convert("RGB")
    inputs = probe["processor"](images=[image], return_tensors="pt")
    pixel_values = inputs["pixel_values"].to(device=probe["device"], dtype=getattr(torch, probe["dtype"].split(".")[-1]))
    grid_thw = inputs["image_grid_thw"].to(probe["device"])
    with torch.no_grad():
        out = probe["model"](pixel_values, grid_thw=grid_thw)
    rows = out.pooler_output.detach().float().cpu().numpy()
    return rows.astype(np.float32), int(rows.shape[0])


def pool_rows(rows: np.ndarray) -> np.ndarray:
    """C1：mean over rows → L2 归一化（设计 §3.1）。"""
    v = rows.mean(axis=0)
    n = float(np.linalg.norm(v))
    return (v / n if n > 1e-12 else v).astype(np.float32)


def collect_images() -> tuple[list[dict], list[str], dict]:
    """收集真实图 + 合成图，按 sha256 去重，返回 (图像清单, 缺失列表, 来源统计)。"""
    raw: list[dict] = []
    missing: list[str] = []
    for image_id, rel, family, content_class in REAL_IMAGES:
        p = ROOT / rel
        if not p.is_file():
            missing.append(rel)
            continue
        raw.append({
            "image_id": image_id, "abs_path": p, "rel_path": rel, "family": family,
            "frame_index": len([r for r in raw if r["family"] == family]),
            "sha256": content_sha256(p), "provenance": "internal_fixture",
            "content_class": content_class, "labeling_mode": "rule",
        })
    gif_rows = extract_gif_frames(GIF_SOURCE, GIF_FRAME_INDICES, GIF_FRAME_DIR)
    if not gif_rows:
        missing.append(GIF_SOURCE)
    raw.extend(gif_rows)

    seen: dict[str, str] = {}
    deduped: list[dict] = []
    duplicates: list[dict] = []
    for row in raw:
        if row["sha256"] in seen:
            duplicates.append({"image_id": row["image_id"], "path": row["rel_path"],
                               "duplicate_of": seen[row["sha256"]], "sha256": row["sha256"]})
            continue
        seen[row["sha256"]] = row["image_id"]
        deduped.append(row)

    synth_raw = materialize_synthetic(SYNTH_DIR)
    synth_seen: dict[str, str] = {}
    synth_kept: list[dict] = []
    for row in synth_raw:
        if row["sha256"] in synth_seen:
            duplicates.append({"image_id": row["image_id"], "path": row["rel_path"],
                               "duplicate_of": synth_seen[row["sha256"]], "sha256": row["sha256"]})
            continue
        synth_seen[row["sha256"]] = row["image_id"]
        synth_kept.append(row)
    deduped.extend(synth_kept)

    stats = {
        "real_declared": len(REAL_IMAGES),
        "real_files_found": len(raw) - len(gif_rows),
        "real_gif_frames_derived": len(gif_rows),
        "real_images_before_dedupe": len(raw),
        "real_images_after_dedupe": len(deduped),
        "synthetic_generated": len(synth_raw),
        "duplicates_removed": len(duplicates),
        "duplicate_detail": duplicates,
        "synthetic_spec_count": len(SYNTH_SCENES),
    }
    return deduped, missing, stats


def main() -> int:
    """执行 C1/C2/C3 特征抽取并落数据集 JSONL。"""
    t_all = time.perf_counter()
    REPORTS.mkdir(parents=True, exist_ok=True)

    images, missing_images, source_stats = collect_images()
    n_real = sum(1 for im in images if im["provenance"] == "internal_fixture")
    n_synth = sum(1 for im in images if im["provenance"] == "synthetic_rendered")
    log("INFO", f"图像去重后 {len(images)} 张（真实 {n_real} / 合成 {n_synth}），"
                f"去重剔除 {source_stats['duplicates_removed']} 张，缺失 {len(missing_images)} {missing_images}")
    if n_synth < 4:
        log("ERROR", "合成图像不足 4 张，无法构建任何含帧间变化的场景")
        return 2

    t0 = time.perf_counter()
    probe = load_probe()
    log("INFO", f"HF 视觉塔加载完成 device={probe['device']} dtype={probe['dtype']} shards={probe['shards']}", t0)

    embeddings: dict[str, np.ndarray] = {}
    t0 = time.perf_counter()
    for i, im in enumerate(images, 1):
        rows, n_rows = encode_rows(probe, im["abs_path"])
        embeddings[im["image_id"]] = pool_rows(rows)
        im["n_rows"] = n_rows
        im["n_embd"] = int(rows.shape[1])
        im["stats"] = image_stats(im["abs_path"])
        if i % 10 == 0 or i == len(images):
            log("INFO", f"ENCODE {i}/{len(images)} 最近={im['image_id']} n_rows={n_rows}")
    log("INFO", f"全部图像编码完成 {len(images)} 张", t0)

    # 带标签的评估集 = 仅 synthetic_rendered（设计 §2.3）；真实图只登记清点
    real_inventory = inventory_real_scenes([im for im in images if im["provenance"] == "internal_fixture"])
    synth_images = [im for im in images if im["provenance"] == "synthetic_rendered"]
    scenes, excluded = build_scenes(synth_images)
    excluded["real_no_rule_ground_truth"] = len(real_inventory)
    if excluded:
        log("INFO", f"排除登记（不补 0）：{excluded}")
    splits = assign_split(scenes, SPLIT_SEED)
    for scene, split in zip(scenes, splits):
        scene["split"] = split
    n_train = sum(1 for s in splits if s == "train")
    n_holdout = sum(1 for s in splits if s == "holdout")
    n_real_scenes = sum(1 for s in scenes if s["provenance"] == "internal_fixture")
    n_synth_scenes = sum(1 for s in scenes if s["provenance"] == "synthetic_rendered")
    log("INFO", f"场景构建完成 scenes={len(scenes)}（真实 {n_real_scenes} / 合成 {n_synth_scenes}）"
                f" train={n_train} holdout={n_holdout} excluded={excluded}")

    # ---- C2 变化特征（帧间余弦距离，t=0 无前帧记 null，不补 0）----
    for scene in scenes:
        ids = scene["frame_image_ids"]
        vecs = [embeddings[i] for i in ids]
        changes = [None]
        for t in range(1, len(vecs)):
            changes.append(float(1.0 - float(np.dot(vecs[t], vecs[t - 1]))))
        scene["change_cos_raw"] = changes

    # ---- C3 原型（只在训练划分上构建）----
    train_scene_ids = [s["scene_id"] for s in scenes if s["split"] == "train"]
    train_vecs = np.stack([embeddings[i] for s in scenes if s["split"] == "train" for i in s["frame_image_ids"]])
    train_levels = np.array(
        [s["labels"]["novelty_level"] for s in scenes if s["split"] == "train" for _ in s["frame_image_ids"]],
        dtype=np.int64,
    )
    train_pols = np.array(
        [s["labels"]["valence_direction"] for s in scenes if s["split"] == "train" for _ in s["frame_image_ids"]],
        dtype=np.int64,
    )
    centroids_level, assign_level = kmeans(train_vecs, K_LEVEL, SPLIT_SEED)
    centroids_pol, assign_pol = kmeans(train_vecs, K_POLARITY, SPLIT_SEED)
    cluster_level = [int(round(float(train_levels[assign_level == j].mean()))) if np.any(assign_level == j) else 0
                     for j in range(centroids_level.shape[0])]
    cluster_pol = []
    for j in range(centroids_pol.shape[0]):
        sel = train_pols[assign_pol == j]
        if sel.size == 0:
            cluster_pol.append(0)
        else:
            vals, counts = np.unique(sel, return_counts=True)
            cluster_pol.append(int(vals[int(np.argmax(counts))]))
    log("INFO", f"C3 原型完成 k_level={centroids_level.shape[0]} k_polarity={centroids_pol.shape[0]} "
                f"train_vectors={train_vecs.shape[0]} train_scenes={len(train_scene_ids)} "
                f"cluster_level={cluster_level} cluster_pol={cluster_pol}")

    # ---- C4 robust 映射边界（只用训练划分原始值）----
    train_change = [c for s in scenes if s["split"] == "train" for c in s["change_cos_raw"] if c is not None]
    train_novelty = []
    for s in scenes:
        if s["split"] != "train":
            continue
        for i in s["frame_image_ids"]:
            d = np.linalg.norm(centroids_level.astype(np.float64) - embeddings[i][None, :].astype(np.float64), axis=1)
            train_novelty.append(float(d.min()))
    q_change = robust_bounds(np.array(train_change, dtype=np.float64)) if train_change else (0.0, 0.0)
    q_novelty = robust_bounds(np.array(train_novelty, dtype=np.float64)) if train_novelty else (0.0, 0.0)
    log("INFO", f"C4 分位边界 change q05={q_change[0]:.6f} q95={q_change[1]:.6f} | "
                f"novelty q05={q_novelty[0]:.6f} q95={q_novelty[1]:.6f}")

    alpha = 0.5 ** (FRAME_DT_S / HALF_LIFE_S)

    # ---- 逐场景组装特征（一个特征只喂一个维度：设计 §1.2）----
    records = []
    for scene in scenes:
        feats = []
        ewma = None
        for t, image_id in enumerate(scene["frame_image_ids"]):
            vec = embeddings[image_id]
            dist = np.linalg.norm(centroids_level.astype(np.float64) - vec[None, :].astype(np.float64), axis=1)
            novelty_raw = float(dist.min())
            nearest = int(dist.argmin())
            novelty_s01 = robust_map(novelty_raw, q_novelty[0], q_novelty[1])
            change_raw = scene["change_cos_raw"][t]
            change_s01 = None if change_raw is None else robust_map(change_raw, q_change[0], q_change[1])
            pol_dist = np.linalg.norm(centroids_pol.astype(np.float64) - vec[None, :].astype(np.float64), axis=1)
            pol_w = 1.0 / (pol_dist + PROTOTYPE_VALENCE_EPS) ** 2
            pol_w = pol_w / pol_w.sum()
            pol_score = float(np.clip(float(np.dot(pol_w, np.array(cluster_pol, dtype=np.float64))), -1.0, 1.0))
            if change_s01 is not None:
                ewma = change_s01 if ewma is None else alpha * ewma + (1.0 - alpha) * change_s01
            feats.append(
                {
                    "frame_index": t,
                    "image_id": image_id,
                    "change_cos_raw": change_raw,
                    "change_cos": change_s01,
                    "novelty_prototype_raw": novelty_raw,
                    "novelty_prototype": novelty_s01,
                    "nearest_level_cluster": nearest,
                    "nearest_level_cluster_level": cluster_level[nearest],
                    "nearest_polarity_cluster": int(pol_dist.argmin()),
                    "temporal_ewma": ewma,
                    "prototype_valence": pol_score,
                }
            )
        records.append(
            {
                "scene_id": scene["scene_id"],
                "family": scene["family"],
                "split": scene["split"],
                "provenance": scene["provenance"],
                "content_class": scene["content_class"],
                "labeling_mode": scene["labeling_mode"],
                "generalization_claim": scene["generalization_claim"],
                "frame_image_ids": scene["frame_image_ids"],
                "frame_paths": scene["frame_paths"],
                "frame_content_sha256": scene["frame_content_sha256"],
                "frame_n_rows": scene["frame_n_rows"],
                "labels": scene["labels"],
                "features": feats,
            }
        )

    records.sort(key=lambda r: r["scene_id"])
    with OUT_DATASET.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

    np.savez_compressed(
        OUT_EMB,
        **{f"vec::{k}": v for k, v in sorted(embeddings.items())},
        **{f"rows::{im['image_id']}": np.array([im["n_rows"]], dtype=np.int64) for im in images},
    )

    # 合成族"设计振幅 vs 实测亮度差"核对（只核对，不参与标注）
    synth_check = []
    by_family_stats: dict[str, list[dict]] = {}
    for im in images:
        if im["provenance"] == "synthetic_rendered":
            by_family_stats.setdefault(im["family"], []).append(im)
    for family, ims in sorted(by_family_stats.items()):
        ims.sort(key=lambda x: x["frame_index"])
        lums = [x["stats"]["luminance_mean"] for x in ims]
        measured = float(np.mean([abs(lums[i] - lums[i - 1]) for i in range(1, len(lums))])) if len(lums) >= 2 else None
        designed = ims[0]["constructed"]["amp"]
        synth_check.append({
            "family": family,
            "designed_amp": designed,
            "measured_mean_abs_luminance_delta": measured,
            "abs_error": None if measured is None else abs(measured - designed),
            "designed_labels": ims[0]["labels"],
            "hue": ims[0]["constructed"]["hue"],
            "delta": ims[0]["constructed"]["delta"],
            "alien_block": ims[0]["constructed"]["alien_block"],
        })

    provenance_mix = sorted({r["provenance"] for r in records})
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "design_doc": ".trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md",
        "expansion_version": "v2",
        "probe": {
            "implementation": "build/motivation_v2/calib_build_dataset.py（沿用 vision_internal_probe.py 的加载口径）",
            "model_class": "Qwen3_5MoeVisionModel",
            "config": "data/models/motivation_v2/native-config.json",
            "shards": probe["shards"],
            "visual_key_count": probe["visual_key_count"],
            "processor": "data/models/motivation_v2/visual-processor",
            "preprocessing_path": "hf_image_processor",
            "device": probe["device"],
            "dtype": probe["dtype"],
            "embeddings_cache": str(OUT_EMB.relative_to(ROOT)).replace("\\", "/"),
        },
        "image_count": len(images),
        "image_count_real": n_real,
        "image_count_synthetic": n_synth,
        "images": [
            {
                "image_id": im["image_id"],
                "path": im["rel_path"],
                "sha256": im["sha256"],
                "width": im["stats"]["width"],
                "height": im["stats"]["height"],
                "n_rows": im["n_rows"],
                "n_embd": im["n_embd"],
                "family": im["family"],
                "provenance": im["provenance"],
                "content_class": im.get("content_class"),
                "labeling_mode": im.get("labeling_mode"),
                "license_status": "internal_fixture（仓内 vendor 素材，非第三方数据集；未取得对外再分发许可，仅仓内冒烟）",
                "derived_from": im.get("derived_from"),
                "constructed": im.get("constructed"),
            }
            for im in images
        ],
        "missing_images": missing_images,
        "source_audit": source_stats,
        "synthetic_generation": {
            "generator": "build/motivation_v2/calib_synthetic.py",
            "output_dir": str(SYNTH_DIR.relative_to(ROOT)).replace("\\", "/"),
            "family_count": len(SYNTH_SCENES),
            "frames_per_family": 3,
            "frame_size": [320, 256],
            "labeling_mode": "synthetic_constructed",
            "generalization_claim": False,
            "label_mapping": {
                "arousal_level": "clip(round(amp/20), 0, 4)，amp=构造的相邻帧亮度偏移幅度 (0/22/45/65/88)",
                "novelty_level": "显式档位表 delta→{0:0,0.16:1,0.36:2,0.62:3,1.0:4}，"
                                 "delta=(1-δ)·规范底板+δ·固定异质纹理 的混合权重",
                "valence_direction": "构造调色板色温 (+1 暖 mean(R-B)≈+90 / 0 中性 ≈0 / -1 冷 ≈-88)",
            },
            "design_vs_measured": synth_check,
            "scope_note": "合成图不是真实照片；其上标签由构造参数给出，不是人工标注，不得外推到真实照片或宣称真实场景覆盖。",
        },
        "gif_frame_derivation": {
            "source": GIF_SOURCE,
            "indices": GIF_FRAME_INDICES,
            "family": GIF_FAMILY,
            "output_dir": str(GIF_FRAME_DIR.relative_to(ROOT)).replace("\\", "/"),
            "note": "仓内唯一带真实时间推进的素材；抽帧为派生副本，原文件未改动。",
        },
        "scene_count": len(records),
        "scene_count_real": n_real_scenes,
        "scene_count_synthetic": n_synth_scenes,
        "scene_count_real_inventory": len(real_inventory),
        "real_scene_inventory": real_inventory,
        "train_scene_count": n_train,
        "holdout_scene_count": n_holdout,
        "exclude_reasons": excluded,
        "split_mode": "group_by_scene",
        "split_grouping": "family（同族全部场景整组落同一侧，防同族泄漏）",
        "split_seed": SPLIT_SEED,
        "frames_per_scene": sorted({len(r["frame_image_ids"]) for r in records}),
        "half_life_s": HALF_LIFE_S,
        "frame_dt_s": FRAME_DT_S,
        "frame_dt_note": "场景内无采集时间戳，Δt 统一取 1.0 s（合成口径，非实测；不构成时间连续性结论）",
        "provenance_mix": provenance_mix,
        "labeling_mode": "rule",
        "labeling_mode_detail": {
            "manifest_enum": "rule",
            "real_scenes": "无（真实图按设计 §2.3 不得使用 rule/构造标签，只进 inventory，不进带标签评估集）",
            "synthetic_scenes": "synthetic_constructed（构造参数直接给定，非像素统计）",
            "note": "manifest schema 的 labeling_mode 枚举只有 human/rule/human_corrected_weak；"
                    "合成场景的 synthetic_constructed 是 rule 的子口径，逐条记录在 dataset.jsonl 的 labeling_mode 字段。",
        },
        "hyperparams": {
            "k_level": int(centroids_level.shape[0]),
            "k_polarity": int(centroids_pol.shape[0]),
            "kmeans_max_iter": KMEANS_MAX_ITER,
            "kmeans_tol": KMEANS_TOL,
            "q_low": Q_LOW,
            "q_high": Q_HIGH,
            "change_q05": q_change[0],
            "change_q95": q_change[1],
            "novelty_q05": q_novelty[0],
            "novelty_q95": q_novelty[1],
            "cluster_level_labels": cluster_level,
            "cluster_polarity_labels": cluster_pol,
        },
        "source_note": (
            "真实图：仓内 vendor/ 下全部可用 png/jpg/webp/bmp/gif（按 sha256 去重），provenance=internal_fixture，"
            "授权状态=仅仓内使用（非第三方数据集，无对外再分发许可）；其中应用图标为同一美术的多尺寸变体，"
            "已在 content_class=app_asset 标注。真实场景只进 real_scene_inventory 清点，**不进带标签评估集**"
            "（设计 §2.3：rule/构造标签只对 synthetic_rendered 合法；真实图无人工标注即无真值）。"
            "合成图：synthetic_rendered，标签由构造参数给出，generalization_claim=false。"
        ),
        "outputs": {
            "dataset_jsonl": str(OUT_DATASET.relative_to(ROOT)).replace("\\", "/"),
            "meta_json": str(OUT_META.relative_to(ROOT)).replace("\\", "/"),
            "embeddings_npz": str(OUT_EMB.relative_to(ROOT)).replace("\\", "/"),
        },
    }
    OUT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"数据集写出 {OUT_DATASET.name} scenes={len(records)} images={len(images)}", t_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
