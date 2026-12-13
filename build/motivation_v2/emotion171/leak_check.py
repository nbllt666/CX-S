#!/usr/bin/env python3
"""T2a/T2b leak check: scan generated stories for the target emotion word / synonyms.

For every JSONL record, the target word's label_zh (e.g. 开心) plus its configurable
synonym list (leak_synonyms.json) is substring-matched against the story text.
Neutral scene idioms listed in `allow_phrases` (e.g. 新婚快乐) are stripped first so
greetings are not scored as emotion leaks; how many hits they removed is reported.
A hit marks `leak=true`, records the matched terms, and feeds the leak-rate stats.

The report also carries the corpus shape: length distribution, per-word topic
coverage and gen_seconds quantiles, so one run is enough for an acceptance record.

Also validates the record format (required fields present, stored length == len(text)).

Examples
--------
  python leak_check.py --input stories
  python leak_check.py --input stories --report ../../data/reports/motivation_v2/leak_check.json
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]

DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_SYNONYMS = HERE / "leak_synonyms.json"

REQUIRED_FIELDS = [
    "story_id", "word", "topic", "seed", "temperature",
    "model_revision", "prompt_version", "length", "text",
]


def load_synonyms(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")).get("words", {})


def load_allow_phrases(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in data.get("allow_phrases", []) if p]


def load_labels(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {d["dir_id"]: d["label_zh"] for d in data["directions"]}


def collect_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    return sorted(target.glob("*.jsonl"))


def strip_allow_phrases(text: str, allow: list[str]) -> tuple[str, list[str]]:
    """Remove neutral scene idioms (greetings etc.) so they cannot count as leaks."""
    hit: list[str] = []
    for phrase in allow:
        if phrase and phrase in text:
            hit.append(phrase)
            text = text.replace(phrase, "　")
    return text, hit


def check_record(rec: dict, label: str, extra_terms: list[str],
                 allow: list[str] | None = None) -> dict:
    text = rec.get("text", "") or ""
    scrubbed, allow_hits = strip_allow_phrases(text, allow or [])
    terms = list(dict.fromkeys([label] + list(extra_terms)))
    hits = [t for t in terms if t and t in scrubbed]
    missing = [f for f in REQUIRED_FIELDS if f not in rec]
    length_ok = rec.get("length") == len(text)
    return {
        "story_id": rec.get("story_id"),
        "word": rec.get("word"),
        "leak": bool(hits),
        "matched_terms": hits,
        "allowlisted": allow_hits,
        "missing_fields": missing,
        "length_ok": length_ok,
        "length": len(text),
    }


def quantiles(values: list[float]) -> dict:
    """min/p50/p90/mean/max without assuming a particular sample size."""
    if not values:
        return {}
    ordered = sorted(values)
    def pick(q: float) -> float:
        idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
        return round(ordered[idx], 3)
    return {
        "n": len(ordered), "min": round(ordered[0], 3), "p50": pick(0.5),
        "p90": pick(0.9), "mean": round(statistics.fmean(ordered), 3),
        "max": round(ordered[-1], 3),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Leak check for emotion-abstracted stories")
    ap.add_argument("--input", type=Path, required=True, help="a .jsonl file or a directory of them")
    ap.add_argument("--synonyms", type=Path, default=DEFAULT_SYNONYMS)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--report", type=Path, default=None, help="write a JSON report here")
    ap.add_argument("--show", type=int, default=5, help="sample leaking stories to print")
    ap.add_argument("--fail-on-leak", action="store_true", help="exit 1 if any leak is found")
    args = ap.parse_args()

    synonyms = load_synonyms(args.synonyms)
    allow = load_allow_phrases(args.synonyms)
    labels = load_labels(args.catalog)
    files = collect_files(args.input)
    if not files:
        print(f"[ERROR] no .jsonl files under {args.input}")
        return 2

    per_word: dict[str, dict] = {}
    samples: list[dict] = []
    total = 0
    total_leak = 0
    total_leak_no_allow = 0
    allowlist_exempt = 0
    format_issues = 0
    lengths: list[float] = []
    secs: list[float] = []
    topics_by_word: dict[str, set] = {}
    prompt_versions: dict[str, int] = {}
    length_outliers = 0

    for fp in files:
        with fp.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    format_issues += 1
                    continue
                word = rec.get("word", fp.stem)
                label = labels.get(word, rec.get("label_zh", ""))
                extra = synonyms.get(word, {}).get("terms", [])
                res = check_record(rec, label, extra, allow)
                total += 1
                lengths.append(float(res["length"]))
                if isinstance(rec.get("gen_seconds"), (int, float)):
                    secs.append(float(rec["gen_seconds"]))
                topics_by_word.setdefault(word, set()).add(rec.get("topic_index"))
                pv = str(rec.get("prompt_version", "unknown"))
                prompt_versions[pv] = prompt_versions.get(pv, 0) + 1
                if rec.get("length_outlier"):
                    length_outliers += 1
                st = per_word.setdefault(word, {
                    "label": label, "n": 0, "leaks": 0, "terms": {}, "format_issues": 0,
                    "allowlist_exempt": 0,
                })
                st["n"] += 1
                if res["missing_fields"] or not res["length_ok"]:
                    st["format_issues"] += 1
                    format_issues += 1
                if res["allowlisted"]:
                    st["allowlist_exempt"] += 1
                    allowlist_exempt += 1
                # counterfactual: would this record leak without the allowlist?
                if check_record(rec, label, extra, [])["leak"]:
                    total_leak_no_allow += 1
                if res["leak"]:
                    st["leaks"] += 1
                    total_leak += 1
                    for t in res["matched_terms"]:
                        st["terms"][t] = st["terms"].get(t, 0) + 1
                    if len(samples) < args.show:
                        samples.append({**res, "excerpt": (rec.get("text", "") or "")[:80]})

    for w, st in per_word.items():
        st["leak_rate"] = round(st["leaks"] / st["n"], 4) if st["n"] else 0.0
        st["terms"] = dict(sorted(st["terms"].items(), key=lambda kv: -kv[1]))

    band = {"<100": 0, "100-200": 0, "201-220": 0, ">220": 0}
    for L in lengths:
        if L < 100:
            band["<100"] += 1
        elif L <= 200:
            band["100-200"] += 1
        elif L <= 220:
            band["201-220"] += 1
        else:
            band[">220"] += 1

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": str(args.input),
        "synonyms": str(args.synonyms),
        "totals": {
            "stories": total,
            "leaks": total_leak,
            "leak_rate": round(total_leak / total, 4) if total else 0.0,
            "leaks_without_allowlist": total_leak_no_allow,
            "allowlist_exempt": allowlist_exempt,
            "format_issues": format_issues,
            "length_outliers": length_outliers,
        },
        "length_distribution": {**band, "quantiles": quantiles(lengths)},
        "gen_seconds": quantiles(secs),
        "topic_coverage": {
            "unique_topics": len({t for s in topics_by_word.values() for t in s if t is not None}),
            "per_word_topics": {w: len(s) for w, s in sorted(topics_by_word.items())},
        },
        "prompt_versions": prompt_versions,
        "per_word": dict(sorted(per_word.items())),
        "samples": samples,
    }

    print(f"{'word':<14}{'label':<8}{'n':>6}{'leaks':>7}{'leak_rate':>11}{'fmt_issues':>12}")
    for w, st in report["per_word"].items():
        print(f"{w:<14}{st['label']:<8}{st['n']:>6}{st['leaks']:>7}{st['leak_rate']:>11.2%}{st['format_issues']:>12}")
    print("-" * 60)
    print(f"TOTAL stories={total} leaks={total_leak} "
          f"leak_rate={report['totals']['leak_rate']:.2%} format_issues={format_issues}")
    print(f"allowlist_exempt={allowlist_exempt} leaks_without_allowlist={total_leak_no_allow} "
          f"length_outliers={length_outliers}")
    print(f"length bands: {band} | gen_seconds: {report['gen_seconds']}")
    print(f"topics per word: {report['topic_coverage']['per_word_topics']}")
    if samples:
        print("\nsample leaks:")
        for s in samples:
            print(f"  {s['story_id']} matched={s['matched_terms']} :: {s['excerpt']}")

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nreport -> {args.report}")

    return 1 if (args.fail_on_leak and total_leak > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
