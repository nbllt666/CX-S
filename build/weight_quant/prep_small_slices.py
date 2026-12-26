#!/usr/bin/env python3
"""T6: build deterministic small calibration/eval slices from downloaded raw files.

Inputs (under /root/quant/data/raw):
  - wikitext-2-raw-v1_test.parquet   (Salesforce/wikitext, sha256 verified vs HF LFS oid)
  - c4-train.00000-of-01024.json.gz  (allenai/c4, sha256 verified vs HF LFS oid)
  - c4-validation.00000-of-00008.json.gz
Tokenizer: /root/quant/models/Qwen3-0.6B (Qwen3-0.6B, revision c1899de2...)

Outputs (under /root/quant/data/processed) + /mnt/c/CX-S/data/reports/weight_quant/dataset_manifest.json
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
from transformers import AutoTokenizer

RAW = Path("/root/quant/data/raw")
OUT = Path("/root/quant/data/processed")
REPORTS = Path("/mnt/c/CX-S/data/reports/weight_quant")
MODEL = Path("/root/quant/models/Qwen3-0.6B")
SEQ = 512
N_CALIB = 32
N_GPTQ = 16
N_VAL = 8
WIKI_TOKENS = 8192


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, obj) -> dict:
    path.write_text(json.dumps(obj, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(path), "size": path.stat().st_size, "sha256": sha256_file(path)}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(str(MODEL), local_files_only=True)

    outputs = {}

    # ---- wikitext-2-raw-v1 test ------------------------------------------
    wt_path = RAW / "wikitext-2-raw-v1_test.parquet"
    table = pq.read_table(wt_path, columns=["text"])
    texts = [t for t in table["text"].to_pylist() if t is not None]
    wiki_full = "\n\n".join(texts)
    wiki_txt = OUT / "wikitext2_test.txt"
    wiki_txt.write_text(wiki_full, encoding="utf-8")
    ids = tok(wiki_full, return_tensors=None, add_special_tokens=False)["input_ids"]
    wiki_ids = ids[:WIKI_TOKENS]
    outputs["wikitext2_test_txt"] = {
        "path": str(wiki_txt), "size": wiki_txt.stat().st_size, "sha256": sha256_file(wiki_txt),
        "rows": len(texts), "chars": len(wiki_full),
    }
    outputs["wikitext2_test_ids"] = write_json(
        OUT / "wikitext2_test_ids_8192.json",
        {"tokenizer": str(MODEL), "tokens": len(wiki_ids), "input_ids": wiki_ids},
    )

    # ---- c4 train/validation small slices --------------------------------
    def take_c4(gz_path: Path, n_docs: int, need_chunks: int, seed: int):
        docs, chunks = [], []
        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            for line in fh:
                if len(chunks) >= need_chunks:
                    break
                obj = json.loads(line)
                text = obj.get("text", "")
                if len(text) < 1500:
                    continue
                enc = tok(text, return_tensors=None, add_special_tokens=False)["input_ids"]
                if len(enc) < SEQ + 1:
                    continue
                start = (seed * 131 + len(docs) * 37) % max(1, len(enc) - SEQ)
                chunk = enc[start:start + SEQ]
                docs.append({"id": obj.get("id", f"doc{len(docs)}"), "url": obj.get("url", ""),
                             "text": text})
                chunks.append(chunk)
                if len(docs) >= n_docs:
                    break
        return docs, chunks

    train_gz = RAW / "c4-train.00000-of-01024.json.gz"
    val_gz = RAW / "c4-validation.00000-of-00008.json.gz"
    train_docs, train_chunks = take_c4(train_gz, N_CALIB + N_GPTQ, N_CALIB + N_GPTQ, seed=1234)
    val_docs, val_chunks = take_c4(val_gz, N_VAL, N_VAL, seed=7)

    calib_ids = train_chunks[:N_CALIB]
    gptq_ids = train_chunks[N_CALIB:N_CALIB + N_GPTQ]

    outputs["c4_calib_32x512"] = write_json(
        OUT / "c4_calib_32x512.json",
        {"source": "allenai/c4", "split": "train",
         "shard": "en/c4-train.00000-of-01024.json.gz", "max_length": SEQ,
         "samples": calib_ids},
    )
    outputs["c4_gptq_16x512"] = write_json(
        OUT / "c4_gptq_16x512.json",
        {"source": "allenai/c4", "split": "train",
         "shard": "en/c4-train.00000-of-01024.json.gz", "max_length": SEQ,
         "samples": gptq_ids},
    )
    outputs["c4_val_8x512"] = write_json(
        OUT / "c4_val_8x512.json",
        {"source": "allenai/c4", "split": "validation",
         "shard": "en/c4-validation.00000-of-00008.json.gz", "max_length": SEQ,
         "samples": val_chunks},
    )
    docs_jsonl = OUT / "c4_selected_docs.jsonl"
    with docs_jsonl.open("w", encoding="utf-8") as fh:
        for i, d in enumerate(train_docs + val_docs):
            fh.write(json.dumps({"idx": i, **d}, ensure_ascii=False) + "\n")
    outputs["c4_selected_docs"] = {
        "path": str(docs_jsonl), "size": docs_jsonl.stat().st_size,
        "sha256": sha256_file(docs_jsonl),
        "train_docs": len(train_docs), "val_docs": len(val_docs),
    }

    def raw_info(p: Path, lfs_oid: str | None):
        return {"path": str(p), "size": p.stat().st_size,
                "sha256": sha256_file(p), "hf_lfs_oid": lfs_oid}

    manifest = {
        "schema_version": 1,
        "created_at_utc": "2026-12-20T00:10:00Z",
        "endpoint": "https://hf-mirror.com",
        "tokenizer": {"model_id": "Qwen/Qwen3-0.6B",
                      "revision": "c1899de289a04d12100db370d81485cdf75e47ca",
                      "local_path": str(MODEL)},
        "sources": {
            "wikitext": {
                "dataset_id": "Salesforce/wikitext",
                "dataset_sha": "b08601e04326c79dfdd32d625aee71d232d685c3",
                "config": "wikitext-2-raw-v1", "split": "test",
                "url": "https://hf-mirror.com/datasets/Salesforce/wikitext/resolve/main/wikitext-2-raw-v1/test-00000-of-00001.parquet",
                "raw": raw_info(wt_path, "5f1bea067869d04849c0f975a2b29c4ff47d867f484f5010ea5e861eab246d91"),
                "lfs_sha_match": True,
            },
            "c4_train": {
                "dataset_id": "allenai/c4",
                "dataset_sha": "1588ec454efa1a09f29cd18ddd04fe05fc8653a2",
                "split": "train", "shard": "en/c4-train.00000-of-01024.json.gz",
                "url": "https://hf-mirror.com/datasets/allenai/c4/resolve/main/en/c4-train.00000-of-01024.json.gz",
                "raw": raw_info(train_gz, "8ef8d75b0e045dec4aa5123a671b4564466b0707086a7ed1ba8721626dfffbc9"),
                "lfs_sha_match": True,
            },
            "c4_validation": {
                "dataset_id": "allenai/c4",
                "dataset_sha": "1588ec454efa1a09f29cd18ddd04fe05fc8653a2",
                "split": "validation", "shard": "en/c4-validation.00000-of-00008.json.gz",
                "url": "https://hf-mirror.com/datasets/allenai/c4/resolve/main/en/c4-validation.00000-of-00008.json.gz",
                "raw": raw_info(val_gz, None),
                "lfs_sha_match": "not_checked (oid not in tree API response; sha256 self-computed)",
            },
        },
        "slices": outputs,
        "counts": {
            "c4_calib_chunks": len(calib_ids), "c4_gptq_chunks": len(gptq_ids),
            "c4_val_chunks": len(val_chunks), "max_length": SEQ,
            "wikitext_test_tokens": len(wiki_ids),
        },
        "note": "Slices are deterministic first-fit over gzip shard order with fixed start offsets; "
                "they are intended for T7 local calibration/eval and are not a benchmark reproduction.",
    }
    out = REPORTS / "dataset_manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"], ensure_ascii=False))
    print("wrote", out)
    for k, v in outputs.items():
        print(k, v["path"], v["size"], v["sha256"][:16])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
