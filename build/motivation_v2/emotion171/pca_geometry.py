#!/usr/bin/env python3
"""T4-2: 12 个情绪方向的 PCA 几何检查.

对 directions_12.npz 的 12×2048 方向矩阵做 PCA（中心化 + SVD），报告
  * 前两主成分解释方差比例；
  * PC1 / PC2 得分与 catalog 的 valence / arousal 的 Pearson 与 Spearman 相关；
  * 二维散点数据（JSON + PNG，若 matplotlib 可用）。

PCA 使用全部 12 个方向（几何检查不涉及分类，不构成标签泄漏）；主成分符号任意，
只有 |corr| 可解释。

输出
----
  data/reports/motivation_v2/emotion171_pca_geometry.json
  data/reports/motivation_v2/emotion171_pca_geometry.png

示例
----
  python pca_geometry.py
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_NPZ = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12.npz"
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_OUT = REPO_ROOT / "data" / "reports" / "motivation_v2" / "emotion171_pca_geometry.json"
DEFAULT_PNG = REPO_ROOT / "data" / "reports" / "motivation_v2" / "emotion171_pca_geometry.png"

T0 = time.time()


def log(level: str, msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} ({time.time() - T0:.1f}s)", flush=True)


def pearson(x, y):
    """Pearson 相关；样本不足或方差为 0 时返回 None。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    return round(float(np.corrcoef(x, y)[0, 1]), 4)


def spearman(x, y):
    """Spearman 秩相关（对秩做 Pearson）。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    rx = np.argsort(np.argsort(x)).astype("float64")
    ry = np.argsort(np.argsort(y)).astype("float64")
    return pearson(rx, ry)


def main() -> int:
    """执行 PCA 几何检查并写出 JSON / PNG。"""
    ap = argparse.ArgumentParser(description="T4-2 12 方向 PCA 几何")
    ap.add_argument("--npz", type=Path, default=DEFAULT_NPZ)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--png", type=Path, default=DEFAULT_PNG)
    ap.add_argument("--no-plot", action="store_true", help="跳过 PNG 绘制")
    args = ap.parse_args()

    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    import numpy as np

    z = np.load(args.npz, allow_pickle=True)
    dirs = z["directions"].astype("float64")
    word_list = [str(w) for w in z["words"]]
    layer = int(z["layer"][0])
    token_start = int(z["token_start"][0])
    log("INFO", f"载入 directions={dirs.shape} layer={layer} token_start={token_start}")

    catalog = {d["dir_id"]: d for d in json.loads(args.catalog.read_text(encoding="utf-8"))["directions"]}
    val = np.array([catalog.get(w, {}).get("valence", np.nan) for w in word_list], dtype="float64")
    aro = np.array([catalog.get(w, {}).get("arousal", np.nan) for w in word_list], dtype="float64")

    centered = dirs - dirs.mean(axis=0, keepdims=True)
    u, s, vt = np.linalg.svd(centered, full_matrices=False)
    scores = u * s
    ev = (s ** 2) / float((s ** 2).sum())
    n_pc = min(2, scores.shape[1])
    pc = scores[:, :n_pc]
    log("INFO", f"解释方差 PC1={ev[0]:.4f} PC2={ev[1]:.4f} 累计={ev[:2].sum():.4f}")

    points = []
    for i, w in enumerate(word_list):
        points.append({
            "word": w,
            "label_zh": catalog.get(w, {}).get("label_zh"),
            "category": catalog.get(w, {}).get("category"),
            "valence": None if not np.isfinite(val[i]) else float(val[i]),
            "arousal": None if not np.isfinite(aro[i]) else float(aro[i]),
            "pc1": round(float(pc[i, 0]), 5),
            "pc2": round(float(pc[i, 1]), 5) if n_pc > 1 else None,
            "dir_norm": round(float(np.linalg.norm(dirs[i])), 5),
        })

    has = np.isfinite(val) & np.isfinite(aro)
    corr = {}
    for j, name in enumerate(["pc1", "pc2"][:n_pc]):
        corr[name] = {
            "pearson_vs_valence": pearson(pc[has, j], val[has]),
            "spearman_vs_valence": spearman(pc[has, j], val[has]),
            "pearson_vs_arousal": pearson(pc[has, j], aro[has]),
            "spearman_vs_arousal": spearman(pc[has, j], aro[has]),
        }

    # 与论文几何的对照：|r| >= 0.6 视为可解释的对应关系
    assignment = {}
    for j, name in enumerate(["pc1", "pc2"][:n_pc]):
        assignment[name] = {
            "abs_r_valence": abs(corr[name]["pearson_vs_valence"]) if corr[name]["pearson_vs_valence"] is not None else None,
            "abs_r_arousal": abs(corr[name]["pearson_vs_arousal"]) if corr[name]["pearson_vs_arousal"] is not None else None,
        }

    report = {
        "task": "T4-2 12 方向 PCA 几何",
        "script": str(Path(__file__).resolve()),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {
            "npz": str(args.npz),
            "catalog": str(args.catalog),
            "layer": layer,
            "token_start": token_start,
            "n_directions": int(dirs.shape[0]),
            "dim": int(dirs.shape[1]),
            "n_with_coords": int(has.sum()),
        },
        "pca": {
            "method": "中心化后 SVD；scores = U * S；explained = S^2 / sum(S^2)",
            "explained_variance_ratio_top5": [round(float(v), 4) for v in ev[:5]],
            "cumulative_top2": round(float(ev[:2].sum()), 4),
            "correlations": corr,
            "abs_correlations": assignment,
            "sign_note": "主成分符号任意，只有 |corr| 可解释",
            "paper_expectation": "PC1≈valence、PC2≈arousal；论文中 |PC-坐标| 相关通常 ≥0.6",
            "meets_paper_geometry": bool(
                (assignment.get("pc1", {}).get("abs_r_valence") or 0) >= 0.6
                and (assignment.get("pc2", {}).get("abs_r_arousal") or 0) >= 0.6),
            "coordinate_confound": {
                "n": int(has.sum()),
                "pearson_valence_arousal": pearson(val[has], aro[has]),
                "spearman_valence_arousal": spearman(val[has], aro[has]),
                "note": "12 词上 valence 与 arousal 近乎不相关（见 pearson 值），但 PC2 同时与两者强相关，"
                        "说明前两主成分未分解出独立的 valence 轴 / arousal 轴，而是把两者混在一条对角轴上",
            },
        },
        "scatter": {
            "points": points,
            "axes": {"x": "PC1", "y": "PC2",
                     "x_explained": round(float(ev[0]), 4),
                     "y_explained": round(float(ev[1]), 4)},
        },
        "limitations": [
            "只有 12 个点做 PCA，前两主成分必然解释很大比例方差，解释方差本身信息量有限",
            "catalog 的 valence/arousal 是人工先验（status=draft），相关系数衡量的是'与先验的一致性'，不是与人类评分的对照",
            "12 点相关的 95% 置信区间极宽（|r|=0.6 时约 ±0.4），只能作为方向性参考",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"corr PC1: {corr['pc1']}")
    log("INFO", f"corr PC2: {corr.get('pc2')}")
    log("INFO", f"json -> {args.out}")

    if not args.no_plot:
        try:
            import matplotlib

            matplotlib.use("Agg")
            import matplotlib.pyplot as plt

            fig, ax = plt.subplots(figsize=(7, 6), dpi=140)
            xs = np.array([p["pc1"] for p in points])
            ys = np.array([p["pc2"] if p["pc2"] is not None else 0.0 for p in points])
            cs = np.array([p["valence"] if p["valence"] is not None else 0.0 for p in points])
            sc = ax.scatter(xs, ys, c=cs, cmap="coolwarm", vmin=-1, vmax=1, s=90,
                            edgecolor="k", linewidth=0.6)
            for p, x, y in zip(points, xs, ys):
                ax.annotate(f"{p['word']}", (x, y), textcoords="offset points", xytext=(6, 4), fontsize=9)
            ax.axhline(0, color="grey", lw=0.6, ls="--")
            ax.axvline(0, color="grey", lw=0.6, ls="--")
            ax.set_xlabel(f"PC1 ({ev[0] * 100:.1f}% var)")
            ax.set_ylabel(f"PC2 ({ev[1] * 100:.1f}% var)")
            ax.set_title("12 emotion directions (layer %d, token_start=%d)" % (layer, token_start))
            fig.colorbar(sc, ax=ax, label="catalog valence")
            fig.tight_layout()
            args.png.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(args.png)
            plt.close(fig)
            log("INFO", f"png -> {args.png}")
        except Exception as exc:  # 绘图失败不影响数值结论
            log("ERROR", f"绘图失败（数值报告已写出）: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
