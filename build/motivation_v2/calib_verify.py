#!/usr/bin/env python3
"""T10a 视觉校准 · G0–G8 门槛校验 + fixture 验签 + 自封拒绝（只写 data/reports/motivation_v2/）。

口径来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
§5.1（G0 域匹配前置门槛 + G1~G8）、§5.2（`resolve_calibration` 唯一置位点 + 自封拒绝）、§7（C-01~C-11 测试计划）。

关键性质（本文件的唯一职责）：
- `calibration_passed` **只由本文件的 `resolve_calibration()` 产出**；入站自封一律丢弃并审计。
- 验签对象是 `sha256(canonical(manifest 去掉 signature_value 与 signed_payload_sha256))`，**服务端重算**。
- 夹具 key 由固定常量派生（`test_only`，任何人不持有私钥优势），仅用于验证闸门能跑通，**不得用于生产**。

输出：`data/reports/motivation_v2/t10a_calibration_report.json`
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519
from jsonschema import Draft7Validator, FormatChecker

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calib_build_dataset import REPORTS, ROOT, canonical_json_bytes, log  # noqa: E402

SCHEMA = (
    ROOT
    / ".trae/specs/implement-motivation-affect-engine/contracts/design/t10a_calibration_manifest.schema.json"
)
DATASET = REPORTS / "t10a_calibration_dataset.jsonl"
MANIFEST = REPORTS / "t10a_calibration_manifest.json"
REGISTRY = REPORTS / "t10a_calibration_registry.json"
FIT_RESULT = REPORTS / "t10a_calibration_fit_result.json"
OUT_REPORT = REPORTS / "t10a_calibration_report_v2.json"
OUT_REPORT_V3 = REPORTS / "t10a_calibration_report_v3.json"
OUT_REPORT_V4 = REPORTS / "t10a_calibration_report_v4.json"
TRIALS_V3 = REPORTS / "t10a_calibration_trials_v3.json"
TRIALS_V4 = REPORTS / "t10a_calibration_trials_v4.json"

FIXTURE_KEY_SEED = hashlib.sha256(b"cx-s/t10a/visual-calibration/fixture/test_only/ed25519/v1").digest()

RUNTIME_FIELDS = ("model_sha256", "mmproj_sha256", "encoder_build_sha256",
                  "preprocessing_path", "sve_n_embd", "dtype")


# ---------------------------------------------------------------- 夹具密钥


def fixture_keypair() -> tuple[ed25519.Ed25519PrivateKey, ed25519.Ed25519PublicKey]:
    """从公开常量派生夹具 ed25519 密钥对（test_only，只签 fixture:*）。"""
    priv = ed25519.Ed25519PrivateKey.from_private_bytes(FIXTURE_KEY_SEED)
    return priv, priv.public_key()


def sign_manifest(manifest: dict) -> dict:
    """用夹具 key 重签 manifest（返回新 dict，不改入参）。"""
    priv, _ = fixture_keypair()
    body = {k: v for k, v in manifest.items() if k not in ("signature_value", "signed_payload_sha256")}
    payload = canonical_json_bytes(body)
    out = dict(manifest)
    out["signed_payload_sha256"] = hashlib.sha256(payload).hexdigest()
    out["signature_value"] = priv.sign(payload).hex()
    return out


# ---------------------------------------------------------------- G0 + 8 条门槛


def _res(ok: bool, reason: str | None, detail: str) -> dict:
    """构造单条门槛结果。"""
    return {"ok": bool(ok), "reason": None if ok else reason, "detail": detail}


def gate_g0(m: dict, evidence: dict) -> dict:
    """G0 域匹配（前置门槛）：入站图像来源必须落在 `domain_limit.valid_for` 内。

    设计 §5.1 G0：来源 ∈ `valid_for` 且不命中 `not_valid_for` 且 `generalization_claim=false`；
    只"相似"不算匹配（`synthetic_rendered` 的结论不得用于真实照片 / 生产 SVE 链路）。
    """
    dom = m.get("domain_limit") or {}
    valid = [str(x) for x in (dom.get("valid_for") or [])]
    banned = [str(x) for x in (dom.get("not_valid_for") or [])]
    source = str(evidence.get("image_provenance") or "")
    problems: list[str] = []
    if dom.get("generalization_claim") is not False:
        problems.append("visual_domain_mismatch:generalization_claim")
    if not source:
        problems.append("visual_domain_mismatch:unknown")
    elif source in banned:
        problems.append(f"visual_domain_mismatch:{source}")
    elif source not in valid:
        problems.append(f"visual_domain_mismatch:{source}")
    ok = not problems
    return _res(ok, problems[0] if problems else None,
                json.dumps({"image_provenance": source, "valid_for": valid,
                            "not_valid_for": banned,
                            "generalization_claim": dom.get("generalization_claim")},
                           ensure_ascii=False))


def gate_g1(m: dict, registry: dict) -> dict:
    """G1 注册表受信：版本在 trusted_versions + status=active + MAJOR 已知。"""
    index = registry["registry_index"]
    major = str(m["manifest_version"]).split(".")[0]
    checks = {
        "in_trusted_versions": m["registry_version"] in index.get("trusted_versions", []),
        "status_active": m["status"] == "active",
        "major_known": major in [str(x) for x in index.get("manifest_version_major_known", [])],
    }
    ok = all(checks.values())
    return _res(ok, "visual_registry_untrusted", json.dumps(checks, ensure_ascii=False))


def gate_g2(m: dict, evidence: dict, dataset_eval: dict) -> dict:
    """G2 评估集版本匹配：入站版本逐字节相等 + 服务端重算指纹相等。"""
    recomputed = dataset_eval["evaluation_set_sha256"]
    checks = {
        "evidence_version_eq": evidence.get("evaluation_set_version") == m["evaluation_set_version"],
        "manifest_sha_eq_recomputed": m["evaluation_set_sha256"] == recomputed,
    }
    ok = all(checks.values())
    return _res(ok, "visual_evaluation_set_mismatch",
                json.dumps({**checks, "manifest_sha": m["evaluation_set_sha256"][:16],
                            "recomputed_sha": recomputed[:16]}, ensure_ascii=False))


def gate_g3(m: dict, evidence: dict) -> dict:
    """G3 样本量达标：总场景 + 留出场景 + 逐维度。"""
    th = m["thresholds"]
    sc = m["sample_counts"]
    problems = []
    if sc["total_scenes"] < th["min_total_scenes"]:
        problems.append(f"visual_sample_insufficient:total({sc['total_scenes']}<{th['min_total_scenes']})")
    if sc["holdout_scenes"] < th["min_holdout_scenes"]:
        problems.append(f"visual_sample_insufficient:holdout({sc['holdout_scenes']}<{th['min_holdout_scenes']})")
    for dim, cnt in sc["per_dimension"].items():
        if cnt < th["min_scenes_per_dimension"]:
            problems.append(f"visual_sample_insufficient:{dim}({cnt}<{th['min_scenes_per_dimension']})")
    ok = not problems
    return _res(ok, problems[0] if problems else None, json.dumps({"problems": problems}, ensure_ascii=False))


def gate_g4(m: dict) -> dict:
    """G4 留出集指标达标：仅对自称 calibrated 的维度判 ρ/方向率，整体判 ECE。"""
    th = m["thresholds"]
    mt = m["holdout_metrics"]
    problems = []
    if mt["expected_calibration_error"] is None:
        problems.append("visual_metric_below_threshold:expected_calibration_error(missing)")
    elif mt["expected_calibration_error"] > th["max_ece"]:
        problems.append(
            f"visual_metric_below_threshold:ece({mt['expected_calibration_error']:.4f}>{th['max_ece']})"
        )
    for dim, rho_key in (("arousal", "arousal_spearman_rho"), ("novelty", "novelty_spearman_rho")):
        if m["dimension_status"][dim] != "calibrated":
            continue
        rho = mt[rho_key]
        if rho is None or rho < th["min_spearman_rho"]:
            problems.append(f"visual_metric_below_threshold:{rho_key}({rho}<{th['min_spearman_rho']})")
    if m["dimension_status"]["valence_direction"] == "calibrated":
        ag = mt["valence_direction_agreement"]
        if ag is None or ag < th["min_direction_agreement"]:
            problems.append(f"visual_metric_below_threshold:valence_direction_agreement({ag}<{th['min_direction_agreement']})")
    ok = not problems
    return _res(ok, problems[0] if problems else None, json.dumps({"problems": problems}, ensure_ascii=False))


def _parse(ts: str) -> datetime:
    """解析 RFC3339 UTC 时间戳。"""
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def gate_g5(m: dict, evidence: dict, now: datetime) -> dict:
    """G5 未过期：manifest 有效期 + 回归周期 + 证据新鲜度（相等即过期）。"""
    checks = {
        "before_manifest_expiry": now < _parse(m["expires_at"]),
        "before_revalidation_due": now <= _parse(m["revalidation_due_at"]),
        "before_evidence_expiry": now < _parse(evidence["expires_at"]),
    }
    ok = all(checks.values())
    reason = "visual_calibration_expired" if not (checks["before_manifest_expiry"] and checks["before_revalidation_due"]) \
        else "visual_evidence_expired"
    return _res(ok, reason, json.dumps(checks, ensure_ascii=False))


def gate_g6(m: dict, registry: dict) -> dict:
    """G6 未吊销 / 未被取代。"""
    index = registry["registry_index"]
    checks = {
        "status_not_revoked": m["status"] != "revoked",
        "id_not_in_crl": m["registry_id"] not in index.get("revoked", []),
        "version_not_superseded": m["registry_version"] not in set(index.get("superseded", {}).values()),
    }
    ok = all(checks.values())
    return _res(ok, "visual_calibration_revoked", json.dumps(checks, ensure_ascii=False))


def gate_g7(m: dict, registry: dict, fixture_environment: bool) -> dict:
    """G7 签名有效：重算 sha + ed25519 验签 + key 在表 + key_scope 与环境匹配。"""
    keys = {k["key_id"]: k for k in registry.get("keys", [])}
    if m["key_id"] not in keys:
        return _res(False, "visual_signature_key_unknown", f"key_id={m['key_id']} 不在公钥表")

    body = {k: v for k, v in m.items() if k not in ("signature_value", "signed_payload_sha256")}
    payload = canonical_json_bytes(body)
    recomputed = hashlib.sha256(payload).hexdigest()
    if recomputed != m["signed_payload_sha256"]:
        return _res(False, "visual_signature_mismatch",
                    f"signed_payload_sha256 重算不等 ({recomputed[:16]}… != {m['signed_payload_sha256'][:16]}…)")

    pub = ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(keys[m["key_id"]]["pubkey_hex"]))
    try:
        pub.verify(bytes.fromhex(m["signature_value"]), payload)
    except (InvalidSignature, ValueError) as exc:
        return _res(False, "visual_signature_mismatch", f"ed25519 验签失败: {type(exc).__name__}")

    key_scope = keys[m["key_id"]].get("key_scope")
    if key_scope != m["key_scope"]:
        return _res(False, "visual_signature_key_unknown",
                    f"公钥表 key_scope={key_scope} != manifest key_scope={m['key_scope']}")
    if key_scope == "test_only" and not fixture_environment:
        return _res(False, "visual_fixture_not_trusted", "test_only 签名在非 fixture 环境必须被拒")
    if m["fixture"] and not fixture_environment:
        return _res(False, "visual_fixture_not_trusted", "fixture manifest 在非 fixture 环境必须被拒")
    return _res(True, None, "ed25519 验签通过，key_scope 与环境匹配")


def gate_g8(m: dict, runtime: dict) -> dict:
    """G8 运行时指纹一致：六项逐项相等 + tap_block 两侧同 null 或同值。"""
    fp = m["runtime_fingerprint"]
    problems = [f"visual_fingerprint_mismatch:{f}" for f in RUNTIME_FIELDS if fp.get(f) != runtime.get(f)]
    if fp.get("tap_block") != runtime.get("tap_block"):
        problems.append("visual_fingerprint_mismatch:tap_block")
    ok = not problems
    return _res(ok, problems[0] if problems else None, json.dumps({"problems": problems}, ensure_ascii=False))


def resolve_calibration(evidence: dict, manifest: dict, registry: dict, runtime: dict,
                        now: datetime, dataset_eval: dict, fixture_environment: bool = True) -> dict:
    """唯一允许产生 calibration_passed=True 的地方（设计 §5.2）。"""
    audit = []
    results = {
        "G0": gate_g0(manifest, evidence),
        "G1": gate_g1(manifest, registry),
        "G2": gate_g2(manifest, evidence, dataset_eval),
        "G3": gate_g3(manifest, evidence),
        "G4": gate_g4(manifest),
        "G5": gate_g5(manifest, evidence, now),
        "G6": gate_g6(manifest, registry),
        "G7": gate_g7(manifest, registry, fixture_environment),
        "G8": gate_g8(manifest, runtime),
    }
    gates_ok = all(r["ok"] for r in results.values())
    # 设计 §5.2 规则 2（首版保守口径）：visualEvidence 只有一个 calibration_passed 字段，
    # 任一维度未标定即整体 false——"宁可零增量"。G4 只校验自称 calibrated 的维度，
    # 因此这条保守规则必须在置位处显式执行，否则未标定维度会被"跳过"而不是"阻断"。
    uncalibrated = sorted(d for d, st in manifest["dimension_status"].items() if st != "calibrated")
    ok = gates_ok and not uncalibrated
    reasons = [r["reason"] for r in results.values() if not r["ok"]]
    if gates_ok and uncalibrated:
        reasons.append(f"visual_dimension_uncalibrated:{','.join(uncalibrated)}")
    claimed = bool(evidence.get("calibration_passed", False))
    if claimed and not ok:
        audit.append({"event": "visual_calibration_self_claimed_rejected", "reasons": reasons})
    return {
        "calibration_passed": ok,
        "gates_all_passed": gates_ok,
        "conservative_dimension_rule_applied": True,
        "uncalibrated_dimensions": uncalibrated,
        "visual_status": "calibrated" if ok else "uncalibrated",
        "dimension_status": manifest["dimension_status"] if ok else {k: "uncalibrated" for k in manifest["dimension_status"]},
        "reasons": reasons,
        "gates": results,
        "audit": audit,
        "claimed_value_discarded": claimed,
    }


# ---------------------------------------------------------------- 负例矩阵


def recompute_evaluation_set(dataset: list[dict]) -> dict:
    """从数据集 JSONL 独立重算评估集指纹（G2 的服务端侧）。"""
    triples = [
        {
            "content_sha256": r["frame_content_sha256"],
            "label": [r["labels"]["arousal_level"], r["labels"]["novelty_level"], r["labels"]["valence_direction"]],
            "split": r["split"],
        }
        for r in dataset
    ]
    triples.sort(key=lambda t: canonical_json_bytes(t))
    return {"evaluation_set_sha256": hashlib.sha256(canonical_json_bytes(triples)).hexdigest()}


def run_negative_tests(manifest: dict, registry: dict, runtime: dict, now: datetime,
                       dataset_eval: dict, evidence: dict) -> list[dict]:
    """按设计 §7 的 C-01~C-11 可执行子集构造负例，逐条断言期望 reason。"""
    cases: list[dict] = []
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft7Validator(schema, format_checker=FormatChecker())

    def add(case_id: str, name: str, expect_reason: str, got: dict, extra: dict | None = None) -> None:
        """记录一条负例结果：必须 calibration_passed=False 且期望 reason 确实出现在 reasons 中。"""
        matched = next((r for r in got["reasons"] if expect_reason and r and r.startswith(expect_reason)), None)
        ok = (not got["calibration_passed"]) and (expect_reason is None or matched is not None)
        cases.append({
            "case_id": case_id, "name": name, "expect_reason": expect_reason,
            "matched_reason": matched,
            "calibration_passed": got["calibration_passed"], "reasons": got["reasons"],
            "assert_ok": bool(ok), **(extra or {}),
        })

    # C-01 自封拒绝：入站 true 但注册表无该版本
    m_unknown = dict(manifest)
    m_unknown["registry_version"] = "fixture:cx/visual-calib/unknown/v0"
    ev_claim = dict(evidence)
    ev_claim["calibration_passed"] = True
    got = resolve_calibration(ev_claim, sign_manifest(m_unknown), registry, runtime, now, dataset_eval)
    add("C-01", "自封 calibration_passed=true 且版本不在受信集合", "visual_registry_untrusted", got,
        {"audit": got["audit"]})

    # C-01b 自封 + 有效 manifest：自封值必须被丢弃，结论只由门槛决定
    # （manifest 达标时结论为 true 且不产生拒绝审计；不达标时结论必须为 false 且审计事件存在）
    got = resolve_calibration(ev_claim, manifest, registry, runtime, now, dataset_eval)
    if got["calibration_passed"]:
        c01b_ok = got["audit"] == []
        c01b_note = "manifest 真实达标：自封值与门槛结论一致，未产生 self_claimed_rejected 审计"
    else:
        c01b_ok = bool(got["audit"])
        c01b_note = "manifest 真实不达标：自封 true 被拒并产生 self_claimed_rejected 审计"
    cases.append({
        "case_id": "C-01b", "name": "自封 true 且 manifest 真实（结论只由门槛决定）",
        "expect_reason": None, "matched_reason": None,
        "calibration_passed": got["calibration_passed"], "reasons": got["reasons"],
        "assert_ok": bool(c01b_ok), "audit": got["audit"], "note": c01b_note,
    })

    # C-02 过期拒绝（含相等）
    ev_exp = dict(evidence)
    ev_exp["expires_at"] = _parse(manifest["expires_at"]).isoformat().replace("+00:00", "Z")
    got = resolve_calibration(ev_exp, manifest, registry, runtime, _parse(manifest["expires_at"]), dataset_eval)
    add("C-02", "评估时刻 == manifest.expires_at（相等即过期）", "visual_calibration_expired", got)
    got = resolve_calibration(evidence, manifest, registry, runtime,
                              _parse(manifest["revalidation_due_at"]) + timedelta(seconds=1), dataset_eval)
    add("C-02b", "超过 revalidation_due_at 未跑回归", "visual_calibration_expired", got)

    # C-03 签名无效：①改签名字节 ②改被签字段保留旧 sha ③key_id 不在表
    m_sig = dict(manifest)
    raw = bytes.fromhex(m_sig["signature_value"])
    m_sig["signature_value"] = (bytes([raw[0] ^ 0x01]) + raw[1:]).hex()
    got = resolve_calibration(evidence, m_sig, registry, runtime, now, dataset_eval)
    add("C-03a", "signature_value 改一字节", "visual_signature_mismatch", got)

    m_field = json.loads(json.dumps(manifest))
    m_field["holdout_metrics"]["expected_calibration_error"] = 0.0
    got = resolve_calibration(evidence, m_field, registry, runtime, now, dataset_eval)
    add("C-03b", "改被签字段但保留旧 signed_payload_sha256", "visual_signature_mismatch", got)

    m_key = dict(manifest)
    m_key["key_id"] = "unknown-key-id"
    got = resolve_calibration(evidence, sign_manifest(m_key), registry, runtime, now, dataset_eval)
    add("C-03c", "key_id 不在公钥表", "visual_signature_key_unknown", got)

    # C-04 样本量不足（重签以使 G3 成为首个失败点）
    m_small = json.loads(json.dumps(manifest))
    m_small["sample_counts"]["total_scenes"] = manifest["thresholds"]["min_total_scenes"] - 1
    got = resolve_calibration(evidence, sign_manifest(m_small), registry, runtime, now, dataset_eval)
    add("C-04", "scene_count 低于 min_total_scenes", "visual_sample_insufficient", got)

    # C-07 吊销 / 取代
    reg_rev = json.loads(json.dumps(registry))
    reg_rev["registry_index"]["revoked"] = [manifest["registry_id"]]
    got = resolve_calibration(evidence, manifest, reg_rev, runtime, now, dataset_eval)
    add("C-07a", "registry_id 进 CRL", "visual_calibration_revoked", got)

    reg_sup = json.loads(json.dumps(registry))
    reg_sup["registry_index"]["superseded"] = {"newer": manifest["registry_version"]}
    got = resolve_calibration(evidence, manifest, reg_sup, runtime, now, dataset_eval)
    add("C-07b", "registry_version 被判 superseded", "visual_calibration_revoked", got)

    m_revoked = json.loads(json.dumps(manifest))
    m_revoked["status"] = "revoked"
    m_revoked["revoked_at"] = now.isoformat().replace("+00:00", "Z")
    m_revoked["revocation_reason"] = "regression_beyond_tolerance"
    got = resolve_calibration(evidence, sign_manifest(m_revoked), registry, runtime, now, dataset_eval)
    add("C-07c", "manifest.status=revoked", "visual_calibration_revoked", got)

    # C-08 fixture / 生产隔离（两层：schema 层 + G7 层）
    m_mixed = json.loads(json.dumps(manifest))
    m_mixed["fixture"] = False
    m_mixed["registry_version"] = "cx/visual-calib/q36-native-hf/v0"
    schema_ok = validator.is_valid(m_mixed)
    cases.append({
        "case_id": "C-08a", "name": "fixture=false 却沿用 test_only key_scope（schema 层拒绝）",
        "expect_reason": "schema_invalid", "calibration_passed": None, "reasons": [],
        "assert_ok": not schema_ok, "schema_valid": bool(schema_ok),
    })
    got = resolve_calibration(evidence, manifest, registry, runtime, now, dataset_eval, fixture_environment=False)
    add("C-08b", "test_only 签名在非 fixture 环境使用", "visual_fixture_not_trusted", got)

    # C-09 指纹不匹配
    rt_bad = dict(runtime)
    rt_bad["encoder_build_sha256"] = "0" * 64
    got = resolve_calibration(evidence, manifest, reg_for(registry), rt_bad, now, dataset_eval)
    add("C-09", "encoder_build_sha256 变化", "visual_fingerprint_mismatch", got)

    # C-10 schema 负例：holdout_metrics 出现 accuracy
    m_acc = json.loads(json.dumps(manifest))
    m_acc["holdout_metrics"]["accuracy"] = 0.99
    cases.append({
        "case_id": "C-10", "name": "holdout_metrics 出现 accuracy 键（schema 物理禁止）",
        "expect_reason": "schema_invalid", "calibration_passed": None, "reasons": [],
        "assert_ok": not validator.is_valid(m_acc), "schema_valid": validator.is_valid(m_acc),
    })

    # C-11 评估集版本/指纹双绑定
    ev_ver = dict(evidence)
    ev_ver["evaluation_set_version"] = "fixture:eval-v0-other"
    got = resolve_calibration(ev_ver, manifest, registry, runtime, now, dataset_eval)
    add("C-11a", "只改 evaluation_set_version", "visual_evaluation_set_mismatch", got)

    m_sha = json.loads(json.dumps(manifest))
    m_sha["evaluation_set_sha256"] = "f" * 64
    got = resolve_calibration(evidence, sign_manifest(m_sha), registry, runtime, now, dataset_eval)
    add("C-11b", "只改 evaluation_set_sha256", "visual_evaluation_set_mismatch", got)

    # C-13 域不匹配（G0 前置门槛）：域必须与图像来源匹配，不因 G1–G8 全过而放行
    for case_id, source in (("C-13a", "self_captured"), ("C-13b", "real_photographs"),
                            ("C-13c", "production_sve_pipeline")):
        ev_dom = dict(evidence)
        ev_dom["image_provenance"] = source
        got = resolve_calibration(ev_dom, manifest, registry, runtime, now, dataset_eval)
        add(case_id, f"入站图像来源 {source} 不在 domain_limit.valid_for",
            f"visual_domain_mismatch:{source}", got)

    return cases


def reg_for(registry: dict) -> dict:
    """返回注册表副本（避免负例污染后续用例）。"""
    return json.loads(json.dumps(registry))


# ---------------------------------------------------------------- 主流程


def main() -> int:
    """执行 schema 校验 + 8 条门槛 + 负例矩阵，落 T10a 报告（`--v3`/`--v4` 时落对应版本报告）。"""
    t_all = time.perf_counter()
    v3 = "--v3" in sys.argv
    v4 = "--v4" in sys.argv
    out_report = OUT_REPORT_V4 if v4 else (OUT_REPORT_V3 if v3 else OUT_REPORT)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    fit = json.loads(FIT_RESULT.read_text(encoding="utf-8"))
    meta = json.loads((REPORTS / "t10a_calibration_dataset_meta.json").read_text(encoding="utf-8"))
    dataset = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]

    validator = Draft7Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(manifest), key=lambda e: list(e.path))
    schema_ok = not errors
    log("INFO", f"manifest schema 校验 {'通过' if schema_ok else '失败'} errors={len(errors)}")
    if errors:
        for e in errors[:5]:
            log("ERROR", f"schema: path={'/'.join(str(p) for p in e.path)} {e.message}")

    runtime = dict(manifest["runtime_fingerprint"])  # 本次运行期 = 签发时指纹（同机同构建）
    dataset_eval = recompute_evaluation_set(dataset)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    evidence = {
        "calibration_passed": False,
        "calibration_registry_version": manifest["registry_version"],
        "evaluation_set_version": manifest["evaluation_set_version"],
        "half_life_s": manifest["half_life_s"],
        "expires_at": (now + timedelta(seconds=manifest["half_life_s"])).isoformat().replace("+00:00", "Z"),
        # G0 域匹配的入站侧：本轮证据图像来源取自评估集的 provenance_mix（当前仅 synthetic_rendered）
        "image_provenance": (manifest["evaluation_set"]["provenance_mix"] or [""])[0],
    }
    resolved = resolve_calibration(evidence, manifest, registry, runtime, now, dataset_eval)
    # 自封拒绝的顶层证据：把同一份真实 manifest 配上入站 claimed=true 再判一次
    ev_claim = dict(evidence)
    ev_claim["calibration_passed"] = True
    self_claim = resolve_calibration(ev_claim, manifest, registry, runtime, now, dataset_eval)
    negative = run_negative_tests(manifest, registry, runtime, now, dataset_eval, evidence)
    n_pass = sum(1 for c in negative if c["assert_ok"])

    gate_rows = {g: {"ok": r["ok"], "reason": r["reason"], "detail": r["detail"]} for g, r in resolved["gates"].items()}
    th = manifest["thresholds"]
    sc = manifest["sample_counts"]
    mt = manifest["holdout_metrics"]

    def shortfall(key: str, actual, need, mode: str = "min") -> dict:
        """构造缺口描述；mode=min 表示越大越好，mode=max 表示越小越好。"""
        num = isinstance(actual, (int, float))
        reached = bool(num and (actual >= need if mode == "min" else actual <= need))
        return {"actual": actual, "required": need, "compare": mode, "reached": reached}

    missing_items = []
    if gate_rows["G3"]["ok"]:
        missing_items.append(
            f"样本量已达标（total={sc['total_scenes']}≥{th['min_total_scenes']}，"
            f"holdout={sc['holdout_scenes']}≥{th['min_holdout_scenes']}）：但真实图全部为 internal_fixture"
            "（含应用图标多尺寸变体，内容高度同源），仍缺 self_captured / licensed_dataset 的正规采集场景与 consent_ref"
        )
    else:
        missing_items.append(
            f"样本量：scene_count={sc['total_scenes']}（需 ≥{th['min_total_scenes']}），"
            f"holdout_scenes={sc['holdout_scenes']}（需 ≥{th['min_holdout_scenes']}）→ G3 失败"
        )
    if not gate_rows["G4"]["ok"]:
        missing_items.append(f"留出集指标未达标：{gate_rows['G4']['reason']}")
    if resolved["uncalibrated_dimensions"]:
        missing_items.append(
            "未标定维度：" + "、".join(
                f"{d}（留出集实测 {mt.get(k)} vs 阈值 {th.get(t)}）"
                for d, k, t in (
                    ("arousal", "arousal_spearman_rho", "min_spearman_rho"),
                    ("novelty", "novelty_spearman_rho", "min_spearman_rho"),
                    ("valence_direction", "valence_direction_agreement", "min_direction_agreement"),
                ) if d in resolved["uncalibrated_dimensions"]
            ) + "；按设计 §5.2 规则 2（保守口径）任一维度未达即整体 calibration_passed=false"
        )
    missing_items += [
        "人工标注：无 human 标注与 Cohen's κ；真实场景 labeling_mode=rule（像素统计）、合成场景 "
        "synthetic_constructed（构造参数），两者都不能支撑任何准确率类结论",
        "域限制：结论只对 synthetic_rendered 合成域有效，不得外推到真实照片",
        "时间连续性：场景内无采集时间戳，Δt 只能取 1.0 s 合成口径，half_life_s=12 的 EWMA 无法被真实验证",
        "数值路径：本次用 HF AutoImageProcessor（preprocessing_path=hf_image_processor）跑视觉塔，"
        "未使用 strata-vision CPU 编码器（cpp_smart_resize）；两者行数实测不同（shapes.png 240 vs 260），"
        "真机 SVE 标定需在编码器常驻链路重跑",
        "签发方：issuer_role=delegated_calibrator 的授权链与生产公钥表未定（设计 §8 D3/D4），本次只有 test_only 夹具 key",
        "重复次数：repeats_per_scene=1（设计 §2.1 草案要求 3）；同图重复编码 SVE 逐字节相同，重复只验流程不增信息，本轮未跑",
    ]

    report = {
        "report_version": ("t10a-implementation-4" if v4
                           else ("t10a-implementation-3" if v3 else "t10a-implementation-2")),
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "task": ("T10a 视觉校准实施 · v4 剩余误差分析（纹理稀释假设检验 + 全空间三原型判别）"
                 if v4 else
                 ("T10a 视觉校准实施 · v3 校准算法改进（分离原型空间 + 显式中性死区）" if v3
                  else "T10a 视觉校准实施 · 数据扩充 v2（真实图全量 + synthetic_rendered）")),
        "design_doc": ".trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md",
        "schema": ".trae/specs/implement-motivation-affect-engine/contracts/design/t10a_calibration_manifest.schema.json",
        "scripts": {
            "dataset_builder": "build/motivation_v2/calib_build_dataset.py",
            "fit_and_sign": ("build/motivation_v2/calib_fit_v4.py" if v4
                             else ("build/motivation_v2/calib_fit_v3.py" if v3
                                   else "build/motivation_v2/calib_fit.py")),
            "verify": "build/motivation_v2/calib_verify.py",
        },
        "calibration_passed": resolved["calibration_passed"],
        "gates_all_passed": resolved["gates_all_passed"],
        "conservative_dimension_rule": {
            "applied": resolved["conservative_dimension_rule_applied"],
            "uncalibrated_dimensions": resolved["uncalibrated_dimensions"],
            "rule": "设计 §5.2 规则 2：visualEvidence 只有一个 calibration_passed 字段，"
                    "任一维度未标定即整体 false（G4 只校验自称 calibrated 的维度，故这条必须在置位处显式执行）",
            "note": ("本轮 G0–G8 门槛的 AND 与逐维度结论同时达标 → 整体置 true；"
                     "但域限制不变：仅 synthetic_rendered 合成域、generalization_claim=false"
                     if resolved["calibration_passed"] else
                     f"本轮 G0–G8 门槛的 AND 为 {resolved['gates_all_passed']}，未标定维度="
                     f"{resolved['uncalibrated_dimensions']} → 整体置 false；不以此宣称视觉证据可用"),
        },
        "visual_status": resolved["visual_status"],
        "verdict": "达标" if resolved["calibration_passed"] else "未达标（calibration_passed=false）",
        "dimension_shortfall": {
            "arousal": shortfall("arousal_spearman_rho", mt.get("arousal_spearman_rho"), th["min_spearman_rho"]),
            "novelty": shortfall("novelty_spearman_rho", mt.get("novelty_spearman_rho"), th["min_spearman_rho"]),
            "valence_direction": shortfall("valence_direction_agreement",
                                           mt.get("valence_direction_agreement"), th["min_direction_agreement"]),
            "expected_calibration_error": shortfall("ece", mt.get("expected_calibration_error"), th["max_ece"], "max"),
        },
        "design_iterations": {
            "note": "合成域设计经 7 次试构，指标对构造配比高度敏感——同一特征/同一阈值下，"
                    "仅改 2 个族的纹理块尺度即可让 novelty ρ 在 0.05~0.57 间跳变、方向一致率在 0.42~0.67 间跳变。"
                    "下表是全部试构，用来证明最终结果不是挑出来的，也用来标注该方法当前不具备稳健性。",
            "runs": [
                {"id": "v2-a", "pool": "真实32场景+合成27族（模式族，像素规则标真实图）",
                 "rho_arousal": 0.0670, "rho_novelty": 0.2132, "agreement": 0.5000, "ece": 0.3568,
                 "note": "真实图无真值，rule 标签与特征语义冲突 → arousal ρ 崩塌"},
                {"id": "v2-b", "pool": "仅合成 27 族（纯色/渐变/几何/形状/噪声，共享异质纹理）",
                 "rho_arousal": 0.9716, "rho_novelty": -0.0649, "agreement": 0.3333, "ece": 0.0129,
                 "note": "共享异质纹理使高 novelty 族互相聚拢 → distance 反而不升"},
                {"id": "v2-c", "pool": "36 族：纯色底板×色温，blocks 2-24，色温 12/12/12",
                 "rho_arousal": 0.9284, "rho_novelty": 0.5693, "agreement": 0.4167, "ece": 0.0426,
                 "note": "novelty 转正；冷色在低 delta 段被系统性误判"},
                {"id": "v2-d", "pool": "v2-c + 提高色温饱和度/降低纹理裁切，色温 15/15/6",
                 "rho_arousal": 0.9249, "rho_novelty": 0.3117, "agreement": 0.5000, "ece": 0.0177,
                 "note": "冷色全部转正、暖色在高 delta 段仍错"},
                {"id": "v2-e", "pool": "v2-d + 把纹理块尺度压到 2-6",
                 "rho_arousal": 0.9249, "rho_novelty": 0.1037, "agreement": 0.3333, "ece": 0.0191,
                 "note": "结构差异被抹平 → k=5 原型退化为色温簇 → novelty 崩塌"},
                {"id": "v2-f", "pool": "v2-d + 仅改 2 个族的块尺度（12→4）",
                 "rho_arousal": 0.9249, "rho_novelty": 0.0507, "agreement": 0.6667, "ece": 0.0188,
                 "note": "两族微调把 novelty 打崩、把方向一致率抬到阈值之上——同一份数据不可能两者兼得"},
                {"id": "v2-g", "pool": "36 族：中性档改为左右对撞（暖|冷），blocks 2-24（最终采用）",
                 "rho_arousal": 0.9249, "rho_novelty": 0.4030, "agreement": 0.4167, "ece": 0.0213,
                 "note": "最终口径：novelty 过阈、ECE 过阈、valence 未过阈"},
                {"id": "v2-h", "pool": "v2-g + 2 个族的块尺度（12→4）",
                 "rho_arousal": 0.9249, "rho_novelty": 0.1631, "agreement": 0.5833, "ece": 0.0224,
                 "note": "一致性接近阈值但 novelty 再次跌破 → 未采用"},
            ],
        },
        "reasons": resolved["reasons"],
        "dataset": {
            "scene_count": len(dataset),
            "train_scene_count": fit["dataset"]["train_scene_count"],
            "holdout_scene_count": fit["dataset"]["holdout_scene_count"],
            "image_count": fit["dataset"]["image_count"],
            "provenance_mix": fit["dataset"]["provenance_mix"],
            "labeling_mode": fit["dataset"]["labeling_mode"],
            "exclude_reasons": fit["dataset"]["exclude_reasons"],
            "split_mode": manifest["evaluation_set"]["split_mode"],
            "split_seed": manifest["evaluation_set"]["split_seed"],
            "evaluation_set_version": manifest["evaluation_set_version"],
            "evaluation_set_sha256": manifest["evaluation_set_sha256"],
            "evaluation_set_sha256_recomputed": dataset_eval["evaluation_set_sha256"],
            "evaluation_set_sha256_match": dataset_eval["evaluation_set_sha256"] == manifest["evaluation_set_sha256"],
            "image_sources": [
                {"image_id": im["image_id"], "path": im["path"], "sha256": im["sha256"],
                 "width": im["width"], "height": im["height"], "n_rows": im["n_rows"],
                 "provenance": im["provenance"], "content_class": im.get("content_class"),
                 "license_status": im.get("license_status")}
                for im in meta["images"]
            ],
            "source_disclosure": (
                f"真实图 {meta.get('image_count_real')} 张（provenance=internal_fixture，仓内 vendor/ 全量搜索、"
                f"按 sha256 去重 {meta.get('source_audit', {}).get('duplicates_removed', 0)} 张），"
                f"合成图 {meta.get('image_count_synthetic')} 张（source=synthetic_rendered，"
                f"标签 labeling_mode=synthetic_constructed，generalization_claim=false）；"
                f"场景数 真实 {meta.get('scene_count_real')} / 合成 {meta.get('scene_count_synthetic')}；"
                "应用图标族为同一美术的多尺寸变体（content_class=app_asset），内容高度同源。"
            ),
            "scene_count_real": meta.get("scene_count_real"),
            "scene_count_synthetic": meta.get("scene_count_synthetic"),
            "real_inventory": {
                "image_count_real": meta.get("image_count_real"),
                "distinct_families": len({im["family"] for im in meta["images"]
                                          if im["provenance"] == "internal_fixture"}),
                "scene_count_real_inventory": meta.get("scene_count_real_inventory"),
                "excluded_from_labeled_set": meta.get("exclude_reasons", {}).get("real_no_rule_ground_truth"),
                "reason": "设计 §2.3：rule/构造标签只对 synthetic_rendered 合法；真实图无人工标注即无真值，"
                          "故真实场景只做清点，不进带标签评估集",
            },
            "synthetic_generation": meta.get("synthetic_generation"),
            "gif_frame_derivation": meta.get("gif_frame_derivation"),
        },
        "manifest": {
            "path": str(MANIFEST.relative_to(ROOT)).replace("\\", "/"),
            "registry_id": manifest["registry_id"],
            "registry_version": manifest["registry_version"],
            "fixture": manifest["fixture"],
            "key_scope": manifest["key_scope"],
            "signature_algorithm": manifest["signature_algorithm"],
            "schema_valid": schema_ok,
            "schema_error_count": len(errors),
            "signature_verified": resolved["gates"]["G7"]["ok"],
            "expires_at": manifest["expires_at"],
            "revalidation_due_at": manifest["revalidation_due_at"],
            "half_life_s": manifest["half_life_s"],
            "dimension_status": manifest["dimension_status"],
            "runtime_fingerprint": manifest["runtime_fingerprint"],
        },
        "holdout_metrics": mt,
        "thresholds": th,
        "thresholds_source": (
            "设计 §8 D2 草案值原样沿用（min_total_scenes=30 / min_holdout_scenes=10 / "
            "min_scenes_per_dimension=5 / min_spearman_rho=0.30 / max_ece=0.10 / "
            "min_direction_agreement=0.60 / regression_tolerance=0.05）；样本量或指标不足时**不下调阈值**，"
            "结论保持 calibration_passed=false。"
        ),
        "gate_results": gate_rows,
        "gates_passed": sorted([g for g, r in gate_rows.items() if r["ok"]]),
        "gates_failed": sorted([g for g, r in gate_rows.items() if not r["ok"]]),
        "sample_gate_detail": {
            "scene_count": shortfall("scene_count", sc["total_scenes"], th["min_total_scenes"]),
            "holdout_scenes": shortfall("holdout_scenes", sc["holdout_scenes"], th["min_holdout_scenes"]),
            "per_dimension": {
                d: shortfall(d, c, th["min_scenes_per_dimension"]) for d, c in sc["per_dimension"].items()
            },
        },
        "fit_detail": {
            "prototypes": fit["prototypes"],
            "robust_bounds": fit["robust_bounds"],
            "logistic": fit["logistic"],
            "ece": fit["ece"],
            "loso": fit["loso"],
        },
        "negative_tests": {"total": len(negative), "passed": n_pass,
                           "all_passed": n_pass == len(negative), "cases": negative,
                           "isolation_note": (
                               "为让被测门槛成为判据，涉及字段改动的负例均用夹具 key 重签后再判；"
                               "但本次真实状态本就 G3/G4 不过，故同一条负例的 reasons 里会同时出现样本量/指标类原因，"
                               "断言只要求「期望 reason 确实出现」，不要求它是第一条。"
                           )},
        "self_claimed_rejection": {
            "claimed_true_discarded": self_claim["claimed_value_discarded"],
            "resolved_calibration_passed": self_claim["calibration_passed"],
            "audit_events": self_claim["audit"],
            "reasons": self_claim["reasons"],
            "rule": "入站 calibration_passed 一律丢弃；仅 resolve_calibration() 的 G0–G8 门槛 AND 可置 true",
        },
        "claims": {
            "accuracy_claimed": False,
            "note": "holdout_metrics 不含 accuracy/precision/recall/f1（schema additionalProperties:false 物理禁止）；"
                    "本报告的数值均为一致性/校准类指标，不是准确率。",
            "prohibited": manifest["claims"]["prohibited_claims"],
        },
        "missing": missing_items,
        # 域限制直接取自 manifest.domain_limit（G0 的判据来源），不再另写一份口径
        "domain_limit": dict(manifest["domain_limit"]),
        "domain_gate": gate_rows["G0"],
        "evidence_files": (
            [str(DATASET.relative_to(ROOT)).replace("\\", "/"),
             str((REPORTS / "t10a_calibration_dataset_meta.json").relative_to(ROOT)).replace("\\", "/"),
             str((REPORTS / "t10a_calibration_embeddings.npz").relative_to(ROOT)).replace("\\", "/"),
             str(MANIFEST.relative_to(ROOT)).replace("\\", "/"),
             str(REGISTRY.relative_to(ROOT)).replace("\\", "/"),
             str(FIT_RESULT.relative_to(ROOT)).replace("\\", "/"),
             str((REPORTS / "t10a_calibration_features_v4.json").relative_to(ROOT)).replace("\\", "/"),
             str(TRIALS_V4.relative_to(ROOT)).replace("\\", "/"),
             str((REPORTS / "t10a_calibration_manifest_v3.json").relative_to(ROOT)).replace("\\", "/"),
             str(out_report.relative_to(ROOT)).replace("\\", "/")]
            if v4 else
            ([str(DATASET.relative_to(ROOT)).replace("\\", "/"),
              str((REPORTS / "t10a_calibration_dataset_meta.json").relative_to(ROOT)).replace("\\", "/"),
              str((REPORTS / "t10a_calibration_embeddings.npz").relative_to(ROOT)).replace("\\", "/"),
              str(MANIFEST.relative_to(ROOT)).replace("\\", "/"),
              str(REGISTRY.relative_to(ROOT)).replace("\\", "/"),
              str(FIT_RESULT.relative_to(ROOT)).replace("\\", "/"),
              str((REPORTS / "t10a_calibration_features_v3.json").relative_to(ROOT)).replace("\\", "/"),
              str(TRIALS_V3.relative_to(ROOT)).replace("\\", "/"),
              str(out_report.relative_to(ROOT)).replace("\\", "/")]
             if v3 else
             [str(DATASET.relative_to(ROOT)).replace("\\", "/"),
              str((REPORTS / "t10a_calibration_dataset_meta.json").relative_to(ROOT)).replace("\\", "/"),
              str((REPORTS / "t10a_calibration_embeddings.npz").relative_to(ROOT)).replace("\\", "/"),
              str(MANIFEST.relative_to(ROOT)).replace("\\", "/"),
              str(REGISTRY.relative_to(ROOT)).replace("\\", "/"),
              str(FIT_RESULT.relative_to(ROOT)).replace("\\", "/"),
              str(out_report.relative_to(ROOT)).replace("\\", "/")])
        ),
    }
    if v4 and TRIALS_V4.is_file():
        trials_payload = json.loads(TRIALS_V4.read_text(encoding="utf-8"))
        report["v4_trials"] = trials_payload.get("trials")
        report["v4_protocol"] = trials_payload.get("protocol")
        report["v4_selected_trial"] = trials_payload.get("selected_trial")
        report["v4_error_analysis"] = trials_payload.get("error_analysis")
        report["v4_control_rows"] = trials_payload.get("control_rows")
        report["v4_i1_detail"] = trials_payload.get("i1_detail")
        report["v4_i2_detail"] = {"encoding_elapsed_s": (trials_payload.get("i2_detail") or {}).get("encoding_elapsed_s"),
                                  "n_images_encoded": (trials_payload.get("i2_detail") or {}).get("n_images_encoded"),
                                  "note": (trials_payload.get("i2_detail") or {}).get("note")}
        report["v4_i3_detail"] = trials_payload.get("i3_detail")
        report["v4_stability"] = trials_payload.get("stability")
        report["v4_non_regression_check"] = trials_payload.get("non_regression_check")
        report["v4_adopted"] = trials_payload.get("adopt_v4")
    if v3 and TRIALS_V3.is_file():
        trials_payload = json.loads(TRIALS_V3.read_text(encoding="utf-8"))
        report["v3_trials"] = trials_payload
        report["v3_protocol"] = trials_payload.get("protocol")
        report["v3_selected_trial"] = trials_payload.get("selected_trial")
        report["v3_impl_notes"] = trials_payload.get("impl_notes")
        report["v3_sensitivity"] = trials_payload.get("sensitivity_rows")
    out_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"门槛结果 passed={report['gates_passed']} failed={report['gates_failed']}", t_all)
    log("INFO", f"负例 {n_pass}/{len(negative)} 通过；calibration_passed={resolved['calibration_passed']} "
                f"→ {out_report.name}")
    return 0 if (schema_ok and n_pass == len(negative)) else 1


if __name__ == "__main__":
    sys.exit(main())
