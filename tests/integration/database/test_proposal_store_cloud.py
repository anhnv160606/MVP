"""F019 — ``ProposalStore`` + migration ``20261202000004_change_proposal_feedback.sql`` trên Supabase
project test (marker cloud): proposal đã quyết định không đổi lại; feedback chỉ đánh dấu dùng một lần.
"""

from __future__ import annotations

import uuid

import pytest

from contracts.common import Stage
from database.errors import StoreConflict
from database.proposal_store import ProposalStore

pytestmark = pytest.mark.cloud

NOW = "2026-12-02T00:00:00+00:00"


def create(store, pid, reason="Sụt áp mạch C3 không giải được"):
    return store.create(
        pid,
        created_by="agent",
        source_stage=Stage.SIZING,
        target_stage=Stage.PANELS,
        reason=reason,
        evidence=[{"code": "VOLTAGE_DROP_UNRESOLVABLE"}],
        suggested_actions=["Dời tủ T2 về phía hộp kỹ thuật"],
    )


def test_decided_proposal_is_final_and_feedback_consumed_once(cloud_client, cloud_project):
    pid = cloud_project["id"]
    store = ProposalStore(cloud_client)
    accepted = create(store, pid)
    rejected = create(store, pid, reason="Đề xuất thứ hai bị từ chối")
    assert accepted["status"] == "pending" and accepted["consumed_at"] is None

    # Proposal pending/rejected không đánh dấu feedback được (check constraint).
    assert store.mark_consumed(pid, [accepted["id"]], str(uuid.uuid4()), NOW) == 0
    with pytest.raises(Exception, match="23514|change_proposals_consumed"):
        cloud_client.table("change_proposals").update(
            {"consumed_run_id": str(uuid.uuid4()), "consumed_at": NOW}
        ).eq("id", rejected["id"]).execute()

    store.decide(pid, accepted["id"], "accepted", NOW)
    store.decide(pid, rejected["id"], "rejected", NOW)
    with pytest.raises(StoreConflict):
        store.decide(pid, rejected["id"], "accepted", NOW)
    with pytest.raises(Exception, match="P0001|không thể đổi trạng thái"):
        cloud_client.table("change_proposals").update({"status": "pending"}).eq(
            "id", accepted["id"]
        ).execute()

    assert [row["id"] for row in store.pending_feedback(pid, Stage.PANELS)] == [accepted["id"]]
    run_id = str(uuid.uuid4())
    assert store.mark_consumed(pid, [accepted["id"]], run_id, NOW) == 1
    assert store.mark_consumed(pid, [accepted["id"]], str(uuid.uuid4()), NOW) == 0
    assert store.pending_feedback(pid, Stage.PANELS) == []
    assert store.get(pid, accepted["id"])["consumed_run_id"] == run_id
    with pytest.raises(Exception, match="P0001|đã được dùng"):
        cloud_client.table("change_proposals").update({"consumed_run_id": str(uuid.uuid4())}).eq(
            "id", accepted["id"]
        ).execute()
    statuses = {row["id"]: row["status"] for row in store.list(pid)}
    assert statuses == {accepted["id"]: "accepted", rejected["id"]: "rejected"}
