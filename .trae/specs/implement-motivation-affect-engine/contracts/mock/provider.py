"""最小稳定 Mock provider：仅读取契约 Schema 并返回确定性场景，不访问网络。"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "core" / "motivation_v2.schema.json").read_text(encoding="utf-8"))


def _binding(**overrides: Any) -> dict[str, Any]:
    value = {
        "cxo_agent_id": "default",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "generation_round": 1,
        "steer_request_id": 1001,
        "state_version": 7,
        "intent_id": "intent-lineage",
        "intent_version": 1,
        "engine_slot": 0,
    }
    value.update(overrides)
    return value


def _jev(kind: str) -> dict[str, Any]:
    base = {
        "question_id": f"q-{kind}",
        "model_revision": "qwen36-35b-test",
        "head_version": "uncalibrated-test",
        "prompt_version": "v1",
        "confidence": 0.5,
        "elapsed_ms": 1.0,
        "degraded": False,
    }
    if kind == "choice":
        return {**base, "type": "choice", "choice": "curious", "probabilities": {"curious": 0.7, "calm": 0.3}}
    if kind == "score":
        return {**base, "type": "score", "score_expected": 1.2, "probabilities": {"low": 0.2, "mid": 0.4, "high": 0.4}}
    return {**base, "type": "noul", "probabilities": {"yes": 0.6, "no": 0.4}}


def _deletion(status: str = "deleted") -> dict[str, Any]:
    return {
        "deletion_id": "del-1",
        "status": status,
        "cxo_delete_ok": status == "deleted",
        "cx_s_delete_ok": status == "deleted",
        "cxo_deleted": 3,
        "cx_s_deleted": 2,
        "failures": [] if status == "deleted" else ["cx_s_timeout"],
        "all_old_refs_unreadable": status == "deleted",
        "next_retry_at": None if status == "deleted" else "2026-12-12T12:01:00Z",
        "deletion_epoch": 2,
    }


SCENARIOS: dict[str, dict[str, Any]] = {
    "jev.choice_ok": _jev("choice"),
    "jev.score_ok": _jev("score"),
    "jev.noul_ok": _jev("noul"),
    "binding.precheck": {
        "precheck": {
            "steer_request_id": 1001,
            "candidates": [{"candidate_id": "c1", "candidate_execution_hash": "a" * 64, "a10_status": "passed", "direction_ids": ["valence_pos"]}],
            "expires_at": "2026-12-12T12:00:30Z",
        },
        "bindings": [
            _binding(
                binding_id="binding-c1",
                candidate_execution_hash="a" * 64,
                a10_attestation_id="a10-c1",
                expires_at="2026-12-12T12:00:30Z",
                status="prepared",
            )
        ],
    },
    "binding.tool_round": _binding(generation_round=2, steer_request_id=1002, state_version=8, intent_version=2),
    "deletion.deleted": _deletion(),
    "deletion.partial": _deletion("pending_retry"),
}


def get_scenario(name: str) -> dict[str, Any]:
    if name not in SCENARIOS:
        raise KeyError(f"unknown mock scenario: {name}")
    return copy.deepcopy(SCENARIOS[name])


def all_scenarios() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(SCENARIOS)
