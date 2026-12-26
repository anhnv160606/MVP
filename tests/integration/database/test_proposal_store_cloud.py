"""M42 — ``ProposalStore`` và migration ``20261231000000_design_proposals.sql`` trên project test (cloud):
trạng thái chỉ đi xuôi, phương án không sửa được, đồng ý chỉ ghi cùng bản nháp. Phần đồng ý có bản nháp
thật nằm ở ``tests/integration/api/test_flow_without_locks_cloud.py``."""

from __future__ import annotations

import uuid

import pytest

from contracts.common import Stage
from database.errors import StoreConflict
from database.proposal_store import ProposalStore
from tests.support.old_proposals import accepted_text
from tests.unit.workflow.test_proposals import candidate

pytestmark = pytest.mark.cloud

NOW = "2026-12-26T00:00:00+00:00"


def update(client, proposal_id, **values):
    return client.table("change_proposals").update(values).eq("id", proposal_id).execute()


def test_card_moves_forward_only_and_its_plan_is_frozen(cloud_client, cloud_project):
    pid = cloud_project["id"]
    store = ProposalStore(cloud_client)
    found = store.add(pid, candidate("a"), created_by="agent")
    assert found.status == "found" and store.proposals(pid) == []
    with pytest.raises(Exception, match="P0001|không thể đổi trạng thái"):
        update(cloud_client, found.proposal_id, status="accepted", decided_at=NOW)

    shown = store.present(pid, found.proposal_id, "Bớt dây")
    assert shown.status == "pending" and shown.dry_run == candidate("a").dry_run
    with pytest.raises(Exception, match="P0001|không sửa được phương án"):
        update(cloud_client, shown.proposal_id, candidate={})
    twin = store.add(pid, candidate("a"), created_by="agent")
    with pytest.raises(Exception, match="23505|change_proposals_one_pending"):
        store.present(pid, twin.proposal_id, "trùng tình hình")

    store.decide(pid, shown.proposal_id, "kept")
    with pytest.raises(StoreConflict):
        store.decide(pid, shown.proposal_id, "outdated")
    with pytest.raises(Exception, match="P0001|không thể đổi trạng thái"):
        update(cloud_client, shown.proposal_id, status="pending", decided_at=None)
    store.drop_found(pid)
    assert store.find(pid, twin.proposal_id).status == "outdated"
    assert store.find(pid, shown.proposal_id).status == "kept"


def test_a_row_without_a_plan_can_only_be_old_data(cloud_client, cloud_project):
    row = {
        "project_id": cloud_project["id"],
        "created_by": "agent",
        "source_stage": "sizing",
        "target_stage": "panels",
        "reason": "Chỉ có lời văn, không có phương án",
        "evidence": [],
        "suggested_actions": [],
        "status": "pending",
    }
    with pytest.raises(Exception, match="23514|change_proposals_plan_required"):
        cloud_client.table("change_proposals").insert(row).execute()


def test_text_accepted_before_m42_is_used_once(cloud_client, cloud_project):
    pid = cloud_project["id"]
    store = ProposalStore(cloud_client)
    old = accepted_text(cloud_client, pid, "sizing", "panels", "Sụt áp mạch C3", ["Dời tủ T2"])
    assert [row["id"] for row in store.pending_feedback(pid, Stage.PANELS)] == [old["id"]]
    run_id = str(uuid.uuid4())
    assert store.mark_consumed(pid, [old["id"]], run_id, NOW) == 1
    assert store.mark_consumed(pid, [old["id"]], str(uuid.uuid4()), NOW) == 0
    assert store.pending_feedback(pid, Stage.PANELS) == []
    with pytest.raises(Exception, match="P0001|đã được dùng"):
        update(cloud_client, old["id"], consumed_run_id=str(uuid.uuid4()))
