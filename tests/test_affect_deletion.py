"""T15 CX-S 侧删除：留存载体（请求缓存/视觉张量/研究导出）、TTL 清理与真实删除回执。

覆盖（对齐 ``spec.md`` FR-13 双仓删除矩阵与 AC-10）：

| 用例 | 覆盖点 |
|---|---|
| S01 | 请求缓存默认 TTL ≤300s；到期不可读且被 TTL 清理物理移除 |
| S02 | 完整视觉隐状态默认不落盘（未授权 403），授权后按 24h TTL 删除 |
| S03 | 按 trace 删除请求缓存（计数 + 旧 ref 不可读） |
| S04 | 按 request_id 删除 |
| S05 | 按 ref 删除（张量/研究 ref） |
| S06 | 按 export_id 删除整个导出清单 |
| S07 | ``DeletionStore.execute`` 正常删净 → deleted + cx_s_deleted + epoch |
| S08 | 已完成删除再次 execute 幂等（不重复计数、不改写回执） |
| S09 | ``deletion_epoch`` 每次 submit 递增 |
| S10 | pending_retry → execute（D07）→ deleted |
| S11 | ``DeletionStore.sweep`` 清理已删除/过期行 |
| S12 | 非法 scope / 未授权 submit 一律拒 |

运行：``$env:CX_STEER_SKIP_BUILD='1'; python -m pytest tests/test_affect_deletion.py -q``
"""

from __future__ import annotations

import pytest

from cx_serve import affect


class FakeClock:
    """可控时钟（驱动 TTL 与删除 SLO）。"""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        """返回当前伪时间（秒）。"""
        return self.now

    def advance(self, seconds: float) -> None:
        """推进伪时间。"""
        self.now += float(seconds)


def expect_error(code: str, status: int):
    """构造"断言抛出指定 ServiceError"的上下文。"""
    import contextlib

    @contextlib.contextmanager
    def _cm():
        """捕获并校验错误码与 HTTP 状态。"""
        with pytest.raises(affect.ServiceError) as excinfo:
            yield excinfo
        assert excinfo.value.code == code, excinfo.value.to_envelope()
        assert excinfo.value.status == status

    return _cm()


@pytest.fixture()
def clock() -> FakeClock:
    """每个用例独立的伪时钟。"""
    return FakeClock()


@pytest.fixture()
def retention(clock: FakeClock) -> affect.RetentionStore:
    """带伪时钟的留存载体。"""
    return affect.RetentionStore(clock=clock)


# ================================================================ S01 请求缓存 TTL
def test_s01_request_cache_ttl_is_bounded_and_swept(
    retention: affect.RetentionStore, clock: FakeClock
) -> None:
    """请求缓存默认 TTL ≤300s；到期后不可读并被 sweep 物理移除。"""
    assert retention.policy.request_cache_ttl_s <= affect.DEFAULT_REQUEST_CACHE_TTL_S
    ref = retention.put("request_cache", request_id="req-1", trace_id="trace-1",
                        payload={"text": "sensitive"})
    assert retention.readable(ref)
    assert retention.read(ref) == {"text": "sensitive"}

    clock.advance(retention.policy.request_cache_ttl_s)
    assert retention.readable(ref) is False, "到期即不可复用（禁止过期命中）"
    assert retention.read(ref) is None
    assert retention.sweep() == 1
    assert retention.counts()["request_cache"] == 0


def test_s01b_ttl_ceiling_is_enforced(clock: FakeClock) -> None:
    """TTL 超过 FR-13 上限一律拒（不就近截断）。"""
    with expect_error("motivation_event_invalid", 422):
        affect.RetentionPolicy(request_cache_ttl_s=301.0)
    with expect_error("motivation_event_invalid", 422):
        affect.RetentionPolicy(visual_latent_ttl_s=24 * 3600.0 + 1)


# ================================================================ S02 张量默认不落盘
def test_s02_visual_latent_not_persisted_by_default(retention: affect.RetentionStore) -> None:
    """未经 ``visual_latent_retention`` 授权，完整视觉隐状态不得落盘。"""
    with expect_error("privacy_authorization_required", 403):
        retention.put("visual_latent", ref="tensor-1", payload={"latent": [0.1, 0.2]})
    assert retention.counts()["visual_latent"] == 0
    assert retention.read("tensor-1") is None


def test_s02b_visual_latent_ttl_after_authorization(clock: FakeClock) -> None:
    """授权后张量按 24h TTL 保存，超期不可读。"""
    store = affect.RetentionStore(
        clock=clock, policy=affect.RetentionPolicy(visual_latent_enabled=True)
    )
    ref = store.put("visual_latent", ref="tensor-1", payload={"latent": [0.1]})
    assert store.readable(ref)

    clock.advance(affect.DEFAULT_VISUAL_LATENT_TTL_S - 1)
    assert store.readable(ref) is True
    clock.advance(2)
    assert store.readable(ref) is False


# ================================================================ S03–S06 按选择集删除
def test_s03_delete_by_trace(retention: affect.RetentionStore) -> None:
    """按 trace 删除该链路的全部请求缓存。"""
    refs = [
        retention.put("request_cache", request_id=f"req-{i}", trace_id="trace-9")
        for i in range(3)
    ]
    other = retention.put("request_cache", request_id="req-x", trace_id="trace-other")

    counts = retention.delete(epoch=1, trace_id="trace-9")

    assert counts["total"] == 3 and counts["request_cache"] == 3
    assert all(retention.read(ref) is None for ref in refs)
    assert retention.readable(other) is True, "不得误删其它 trace"


def test_s04_delete_by_request_ids(retention: affect.RetentionStore) -> None:
    """按 request_id 删除（含张量 ref 绑定的同一请求）。"""
    tensor = retention.put(
        "request_cache", request_id="req-2", trace_id="t", payload={"x": 1}
    )
    counts = retention.delete(epoch=2, request_ids=("req-2",))
    assert counts["total"] == 1
    assert retention.read(tensor) is None


def test_s05_delete_by_ref(retention: affect.RetentionStore) -> None:
    """按 ref 删除单条（研究 ref 与研究导出共用 ref 语义）。"""
    kept = retention.put("research_ref", ref="research-a", export_id="export-1")
    gone = retention.put("research_ref", ref="research-b", export_id="export-1")

    counts = retention.delete(epoch=3, refs=("research-b",))

    assert counts["total"] == 1 and counts["research_ref"] == 1
    assert retention.read(gone) is None
    assert retention.readable(kept) is True


def test_s06_delete_by_export_manifest(retention: affect.RetentionStore) -> None:
    """按 export_id 删除整个导出清单（清单本身保留用于重放核对）。"""
    retention.put("research_ref", ref="research-1", export_id="export-7")
    retention.put("research_ref", ref="research-2", export_id="export-7")
    retention.put("request_cache", request_id="req-1", trace_id="t")

    counts = retention.delete(epoch=4, export_id="export-7")

    assert counts["total"] == 2
    assert retention.export_manifest("export-7") == ["research-1", "research-2"]
    assert all(retention.readable(ref) is False for ref in retention.export_manifest("export-7"))
    assert retention.counts()["request_cache"] == 1


def test_s06b_empty_selection_does_not_claim_deletion(retention: affect.RetentionStore) -> None:
    """空选择集不命中任何行（不得用"没找到"冒充"已删除"）。"""
    retention.put("request_cache", request_id="req-keep", trace_id="t")
    counts = retention.delete(epoch=5)
    assert counts["total"] == 0
    assert retention.counts()["request_cache"] == 1


# ================================================================ S07–S10 回执
@pytest.fixture()
def deletion_store(clock: FakeClock) -> affect.DeletionStore:
    """带伪时钟的删除回执 store。"""
    return affect.DeletionStore(clock=clock)


def test_s07_execute_deletes_and_reports_counts(
    deletion_store: affect.DeletionStore, clock: FakeClock
) -> None:
    """真实删除执行：按 trace 删净 → deleted + 计数 + 旧 ref 不可读。"""
    refs = [
        deletion_store.retention.put(
            "request_cache", request_id=f"req-{i}", trace_id="trace-1"
        )
        for i in range(2)
    ]
    deletion_store.submit(
        "del-1", authorized=True, scope="session", target_id="session-1",
        trace_id="trace-1", refs=tuple(refs),
    )

    receipt = deletion_store.execute("del-1")

    assert receipt.status == "deleted"
    assert receipt.cx_s_delete_ok is True and receipt.all_old_refs_unreadable is True
    assert receipt.cx_s_deleted == 2
    assert receipt.failures == () and receipt.next_retry_at is None
    assert all(deletion_store.retention.readable(ref) is False for ref in refs)
    public = receipt.to_public()
    assert public["status"] == "deleted" and public["deletion_epoch"] == 1


def test_s08_execute_twice_is_idempotent(deletion_store: affect.DeletionStore) -> None:
    """已完成删除再次执行：回执不变、不重复计数、不新增删除行。"""
    deletion_store.retention.put("request_cache", request_id="req-1", trace_id="t1")
    deletion_store.submit("del-2", authorized=True, trace_id="t1")

    first = deletion_store.execute("del-2").to_public()
    second = deletion_store.execute("del-2").to_public()

    assert second == first
    assert deletion_store.retention.deleted_total == 1


def test_s09_deletion_epoch_increments(deletion_store: affect.DeletionStore) -> None:
    """每次 submit 分配更大的 deletion_epoch（只增不减）。"""
    first = deletion_store.submit("del-a", authorized=True, trace_id="t")
    second = deletion_store.submit("del-b", authorized=True, trace_id="t")

    assert first.deletion_epoch == 1
    assert second.deletion_epoch == 2
    deletion_store.start("del-a")
    assert deletion_store.get("del-a").deletion_epoch == 1


def test_s10_pending_retry_then_execute_deleted(
    deletion_store: affect.DeletionStore,
) -> None:
    """D07：pending_retry 到期后重新执行 → propagating → deleted。"""
    deletion_store.retention.put("request_cache", request_id="req-1", trace_id="t1")
    deletion_store.submit("del-3", authorized=True, trace_id="t1")
    deletion_store.start("del-3")
    with expect_error("deletion_failed", 503):
        deletion_store.fail("del-3", failures=["cxo_timeout"],
                            retry_at="2026-12-12T12:00:05Z")
    assert deletion_store.get("del-3").status == "pending_retry"

    receipt = deletion_store.execute("del-3")

    assert receipt.status == "deleted"
    assert receipt.next_retry_at is None


def test_s11_sweep_clears_deleted_and_expired(
    deletion_store: affect.DeletionStore, clock: FakeClock
) -> None:
    """sweep 物理清理已删除行与过期行（TTL 清理是硬要求，不是可选优化）。"""
    deleted = deletion_store.retention.put("request_cache", request_id="r1", trace_id="t1")
    expired = deletion_store.retention.put(
        "request_cache", request_id="r2", trace_id="t2", ttl_s=1.0
    )
    live = deletion_store.retention.put("request_cache", request_id="r3", trace_id="t3")

    deletion_store.submit("del-4", authorized=True, trace_id="t1")
    deletion_store.execute("del-4")
    clock.advance(2.0)

    result = deletion_store.sweep()

    assert result["removed"] == 2
    assert deletion_store.retention.readable(deleted) is False
    assert deletion_store.retention.readable(expired) is False
    assert deletion_store.retention.readable(live) is True


# ================================================================ S12 守卫
def test_s12_submit_guards(deletion_store: affect.DeletionStore) -> None:
    """未授权 403 且不建回执；非法 scope 422。"""
    with expect_error("privacy_authorization_required", 403):
        deletion_store.submit("del-x", authorized=False)
    assert deletion_store._receipts == {}

    with expect_error("motivation_event_invalid", 422):
        deletion_store.submit("del-y", authorized=True, scope="planet")
    assert deletion_store._receipts == {}
