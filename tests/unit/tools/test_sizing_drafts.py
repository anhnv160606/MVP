"""F027 — ``SizingDraftService`` (tools/phase3/sizing_drafts.py) trên store giả lập.

``sizing_run`` lưu draft + SLD hoàn chỉnh (artifact ``sld_final`` trên FakeSupabase), ``sizing_get_draft``,
``sizing_explain_entity``, sửa catalog tự khóa trường + kiểm tra lại, ``sizing_rerun``, khóa/version.
"""

from __future__ import annotations

from typing import Any

import pytest

from contracts.common import ErrorCode, RevisionRef, SourceRefs, Stage
from database.errors import VersionConflict
from engines.reconcile.sizing import SELECTIVITY
from tests.fakes.fake_supabase import FakeSupabase
from tests.unit.engines.sizing_fixture import parameters, with_playbook
from tests.unit.engines.test_reconcile_sizing import with_circuits
from tests.unit.engines.test_sizing_validation import valid_ws
from tools.phase1.placement_drafts import LockConflict
from tools.phase2.panel_sld import PanelSldRenderer, sld_object_path
from tools.phase3.sizing_drafts import SizingBlocked, SizingDraftService

PROJECT = "proj-1"
PANELS_PLAN = "00000000-0000-0000-0000-0000000000b1"


class FakeRevisions:
    """Mô phỏng RPC ``design_save_revision`` theo stage; idempotent theo ``request_id``."""

    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def latest(self, project_id: str, stage: Stage) -> dict[str, Any] | None:
        rows = self.rows.get(str(stage), [])
        return rows[-1] if rows else None

    def get(self, project_id: str, stage: Stage, version: int) -> dict[str, Any] | None:
        return next((r for r in self.rows.get(str(stage), []) if r["version"] == version), None)

    def save(self, project_id, stage, row, expected_version):
        rows = self.rows.setdefault(str(stage), [])
        for saved in rows:
            if saved["request_id"] == row["request_id"]:
                return {"status": "duplicate", "row": saved}
        current = rows[-1]["version"] if rows else None
        if current != expected_version:
            raise VersionConflict("stale", {"current_version": current})
        saved = dict(
            row,
            version=(current or 0) + 1,
            plan_id=f"plan-{stage}",
            review_status="pending_review",
        )
        rows.append(saved)
        return {"status": "saved", "row": saved}


def make_service(ws=None) -> tuple[SizingDraftService, FakeSupabase, FakeRevisions]:
    ws = ws or valid_ws()
    client = FakeSupabase()
    revisions = FakeRevisions()
    revisions.rows["panels"] = [
        {
            "plan_id": PANELS_PLAN,
            "version": 1,
            "payload": ws.panels.model_dump(mode="json"),
            "payload_hash": "1" * 64,
        }
    ]
    panels_ref = RevisionRef(stage="panels", plan_id=PANELS_PLAN, version=1, payload_hash="1" * 64)
    routing_ref = RevisionRef(
        stage="routing", plan_id=PANELS_PLAN, version=1, payload_hash="2" * 64
    )
    refs = SourceRefs(
        project_id=PROJECT,
        architecture_file_id="file-1",
        model_revision="m" * 64,
        playbook_revision=ws.playbook.playbook_revision,
        upstream=[panels_ref, routing_ref],
    )
    service = SizingDraftService(
        PROJECT,
        workspace=ws,
        revisions=revisions,  # type: ignore[arg-type]
        source_refs=refs,
        panels_ref=panels_ref,
        routing_ref=routing_ref,
        render_sld=PanelSldRenderer(client, PROJECT, revisions, stage="sizing"),  # type: ignore[arg-type]
    )
    return service, client, revisions


def test_run_saves_draft_with_final_sld_and_is_idempotent():
    service, client, revisions = make_service()
    result = service.sizing_run()
    assert result.status == "ok" and result.data is not None
    row = service.latest()
    assert row is not None and row["version"] == 1 and row["created_by"] == "system"
    assert row["source_refs"]["routing_graph_revision"] == "b" * 64
    assert row["validation"]["valid"] is True
    payload = service.payload_of(row)
    assert payload is not None and {x.owner_id for x in payload.lines} == {"F1", "C1", "C2", "C3"}
    # SLD hoàn chỉnh: một SVG mỗi trang, artifact sld_final
    rows = client.tables["artifacts"]
    assert {r["kind"] for r in rows} == {"sld_final"} and {r["stage"] for r in rows} == {"sizing"}
    svg = client.storage.buckets["artifacts"][
        sld_object_path(PROJECT, "plan-sizing", 1, "P1", "sizing")
    ].decode()
    assert "SLD hoàn chỉnh" in svg and "Ik max" in svg
    # chạy lại cùng đầu vào → cùng request_id → không tạo version mới
    again = service.sizing_run()
    assert again.status == "ok" and len(revisions.rows["sizing"]) == 1
    assert len(client.tables["artifacts"]) == len(rows)


def test_get_draft_and_explain():
    service, _client, _rev = make_service()
    service.sizing_run()
    page = service.sizing_get_draft("lines", limit=2)
    assert page.data is not None and page.data.version == 1
    assert len(page.data.items) == 2 and page.page is not None and page.page.total == 4
    assert page.data.summary["lines"] == 4 and page.data.summary["du_total_max_pct"] > 0
    only = service.sizing_get_draft("lines", entity_ids=["C2"])
    assert [i["owner_id"] for i in only.data.items] == ["C2"]  # type: ignore[union-attr]
    with pytest.raises(ValueError):
        service.sizing_get_draft("routes")
    out = service.sizing_explain_entity("line", "C2")
    assert out.data is not None and any("RCBO" in s for s in out.data.calculation_steps)


def test_engineer_catalog_edit_locks_field_and_rechecks():
    service, _client, _rev = make_service()
    service.sizing_run()
    before = service.payload_of(service.latest())
    c1 = next(x for x in before.lines if x.owner_id == "C1")  # type: ignore[union-attr]
    assert c1.cable.catalog_id == "CU-PVC-1C-1_5"
    op = {
        "op": "set",
        "entity_type": "line",
        "entity_id": "C1",
        "path": "cable.catalog_id",
        "value": "CU-PVC-1C-4",
        "reason": "Kỹ sư chọn cáp lớn hơn",
    }
    output, notes = service.modify(1, [op], "engineer")
    assert output.version == 2 and output.validation.valid
    assert notes and "đã khóa" in notes[0]
    after = service.payload_of(service.latest())
    line = next(x for x in after.lines if x.owner_id == "C1")  # type: ignore[union-attr]
    assert line.cable.catalog_id == "CU-PVC-1C-4" and line.cable.phase_mm2 == 4
    assert line.meta.locked_fields == ["cable.catalog_id"] and line.meta.origin == "engineer"
    assert line.meta.updated_in_version == 2
    # kiểm tra lại với cáp mới: Iz tăng, ΔU giảm
    assert line.overload.iz_a > c1.overload.iz_a
    assert line.voltage_drop.du_own_pct < c1.voltage_drop.du_own_pct
    assert ("line", line.sizing_id, "modified") in {
        (c.entity_type, c.entity_id, c.change) for c in output.diff.changes
    }
    # chạy lại toàn bộ engine vẫn giữ cáp đã khóa
    rerun = service.sizing_rerun(["C1", "C3"], mode="full")
    assert rerun.status == "ok"
    kept = service.payload_of(service.latest())
    assert next(x for x in kept.lines if x.owner_id == "C1").cable.catalog_id == "CU-PVC-1C-4"  # type: ignore[union-attr]

    # Edge: Agent không ghi đè trường kỹ sư khóa; sai version → VERSION_CONFLICT
    latest_version = service.latest()["version"]  # type: ignore[index]
    with pytest.raises(LockConflict) as error:
        service.modify(latest_version, [{**op, "value": "CU-PVC-1C-2_5"}], "agent")
    assert error.value.code == ErrorCode.LOCK_CONFLICT
    with pytest.raises(VersionConflict):
        service.modify(1, [op], "engineer")


def test_agent_catalog_edit_survives_full_rerun_and_engineer_takes_it_over():
    """M25: cáp AI chọn sống qua lượt tính lại, AI sửa tiếp được; kỹ sư chọn lại thì khóa là của kỹ sư."""
    service, _client, _rev = make_service()
    service.sizing_run()
    op = {"op": "set", "entity_type": "line", "entity_id": "C1", "path": "cable.catalog_id",
          "value": "CU-PVC-1C-4", "reason": "Kỹ sư nhờ"}  # fmt: skip

    def line():
        payload = service.payload_of(service.latest())
        return next(x for x in payload.lines if x.owner_id == "C1")  # type: ignore[union-attr]

    service.modify(1, [op], "agent")
    service.sizing_run()
    assert line().cable.catalog_id == "CU-PVC-1C-4" and line().meta.origin == "agent"
    assert line().meta.agent_locked_fields == ["cable.catalog_id"]
    service.modify(service.latest()["version"], [{**op, "value": "CU-PVC-1C-2_5"}], "agent")
    service.modify(service.latest()["version"], [op], "engineer")
    assert line().meta.agent_locked_fields == [] and line().meta.origin == "engineer"
    with pytest.raises(LockConflict):
        service.modify(service.latest()["version"], [{**op, "op": "unlock"}], "agent")


def test_locked_cabinet_edit_too_small_is_flagged_not_replaced():
    service, _client, _rev = make_service()
    service.sizing_run()
    op = {
        "op": "set",
        "entity_type": "panel",
        "entity_id": "P1",
        "path": "cabinet_catalog_id",
        "value": "TU-1P-5M-SUR-63A",
        "reason": "Tủ có sẵn",
    }
    output, _notes = service.modify(1, [op], "engineer")
    assert not output.validation.valid
    codes = {(i.code, i.entity_id) for i in output.validation.issues}
    assert (ErrorCode.CABINET_NOT_FOUND, "P1") in codes
    panel = service.payload_of(service.latest()).panel_selections[0]  # type: ignore[union-attr]
    assert panel.cabinet_catalog_id == "TU-1P-5M-SUR-63A"
    assert panel.meta.locked_fields == ["cabinet_catalog_id"]
    # ống/máng: alias containment.catalog_id; sai nhóm catalog → từ chối
    bad = {
        **op,
        "entity_type": "containment",
        "entity_id": "K1",
        "path": "containment.catalog_id",
        "value": "MANG-tray-60x40",
    }
    with pytest.raises(ValueError):
        service.modify(2, [bad], "engineer")
    with pytest.raises(ValueError):  # thiết bị sai loại cho tuyến RCBO
        service.modify(
            2,
            [
                {
                    **op,
                    "entity_type": "line",
                    "entity_id": "C2",
                    "path": "protection.catalog_id",
                    "value": "MCB-1P-16A",
                }
            ],
            "engineer",
        )


def test_missing_playbook_parameter_blocks_run():
    ws = with_playbook(valid_ws(), parameters=parameters(SO_VONG_LAP_TOI_DA=None))
    service, _client, revisions = make_service(ws)
    with pytest.raises(SizingBlocked) as error:
        service.sizing_run()
    assert error.value.code == "PLAYBOOK_MISSING_DATA"
    assert "sizing" not in revisions.rows


def test_reconcile_keeps_locks_and_reports_the_conflict():
    """M35: tải tăng làm cáp đã khóa không còn đạt → giữ cáp, báo LOCK_CONFLICT; tuyến khác không đổi."""
    service, _client, revisions = make_service()
    service.sizing_run()
    lock = {"op": "set", "entity_type": "line", "entity_id": "C2", "path": "cable.catalog_id",
            "value": "CU-PVC-1C-2_5", "reason": "Cáp có sẵn"}  # fmt: skip
    service.modify(1, [lock], "engineer")
    before = {x.owner_id: x for x in service.payload_of(service.latest()).lines}  # type: ignore[union-attr]

    service.ws = with_circuits(service.ws, C2=24.0)
    service.panels_ref = service.panels_ref.model_copy(update={"version": 2})
    saved, report = service.sizing_reconcile()
    after = {x.owner_id: x for x in service.payload_of(service.latest()).lines}  # type: ignore[union-attr]
    assert after["C2"].cable == before["C2"].cable
    assert after["C2"].meta.locked_fields == ["cable.catalog_id"]
    assert after["C2"].protection.in_a == 25  # phần không khóa vẫn tính lại
    (conflict,) = [i for i in saved.validation.issues if i.code == ErrorCode.LOCK_CONFLICT]
    assert conflict.entity_id == "C2" and conflict.data["locked_fields"] == ["cable.catalog_id"]
    assert not saved.validation.valid
    assert {e.entity_id for e in report.entities if e.status == "lock_conflict"} == {"C2"}
    # CB của C2 lên 25 A nên CB đầu feeder phải tăng theo điều kiện chọn lọc; mạch khác giữ lựa chọn.
    status = {e.entity_id: (e.status, e.reason) for e in report.entities}
    assert status["F1"] == ("affected", SELECTIVITY)
    for owner in ("C1", "C3"):
        assert status[owner] == ("unchanged", None)
        assert after[owner].cable == before[owner].cable
        assert after[owner].protection == before[owner].protection
    assert [r["version"] for r in revisions.rows["sizing"]] == [1, 2, 3]


def test_reconcile_with_only_new_pins_saves_a_repinned_version():
    service, _client, revisions = make_service()
    service.sizing_run()
    before = service.payload_of(service.latest())
    service.panels_ref = service.panels_ref.model_copy(update={"version": 2})
    saved, report = service.sizing_reconcile()
    after = service.payload_of(service.latest())
    assert saved.version == 2 and saved.validation.valid
    assert after.panels_ref.version == 2 and after.lines == before.lines  # type: ignore[union-attr]
    assert {e.status for e in report.entities} == {"unchanged"}
