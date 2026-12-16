"""F043 — tool gộp Phase 2 ``panel_get_overview`` / ``panel_build_plan`` (docs/architecture.md §11.4.1).

Ngữ cảnh: tủ tổng 1 pha trên T1 (hình học phòng khách/WC tổng hợp của F014), thiết bị mặc định của
``panel_context`` trên T1/T2. Giá trị playbook chỉ dùng trong test.
"""

from __future__ import annotations

import json

import pytest

from contracts.common import ErrorCode, Stage
from engines.location.panel_location import StoreyGeometry
from tests.unit.engines.panel_context import T1, combine_param
from tests.unit.engines.test_panel_location import LIV, geometry
from tests.unit.engines.test_panel_validation import ctx
from tests.unit.tools.test_panel_drafts import FakeRevisions
from tools.phase1.placement_drafts import LockConflict
from tools.phase2.panel_drafts import PanelDraftService
from tools.phase2.panel_plan_builder import PanelPlanBuilder
from tools.registry import ToolRegistry

TOOL_RESULT_CAP = 6000  # OpenAIProvider.max_tool_chars


class Revisions(FakeRevisions):
    def get(self, project_id, stage, version):
        return next((r for r in self.rows if r["version"] == version), None)


def empty_storey() -> StoreyGeometry:
    return StoreyGeometry(
        spaces=[], geometries={}, openings={}, devices=[], riser_points_m=[], missing_space_ids=[]
    )


def builder(c=None) -> PanelPlanBuilder:
    c = c or ctx()
    service = PanelDraftService(
        "proj-1",
        context=c,
        revisions=Revisions(),
        storey_geometry=lambda storey_id: geometry() if storey_id == T1 else empty_storey(),
    )
    return PanelPlanBuilder(c, service, c.source_refs.model_revision)


def size(result) -> int:
    return len(json.dumps(result.model_dump(mode="json"), ensure_ascii=False))


def test_overview_compares_modes_without_saving():
    b = builder(ctx(extra=combine_param("true")))
    result = b.panel_get_overview()
    assert result.data is not None
    options = {o.mode: o for o in result.data.options}
    assert options["centralized"].status == "ok"
    assert [row[2] for row in options["centralized"].panels] == ["main"]
    assert options["per_storey"].status == "ok" and len(options["per_storey"].panels) == 2
    assert "total_length_est_m" in options["centralized"].metrics
    # service_groups cần nhóm dịch vụ → báo lỗi, không chọn được
    assert options["service_groups"].status == "error"
    assert result.data.circuit_groups == {"Bơm nước": 1, "Chiếu sáng": 1, "Ổ cắm": 2}
    assert {row[0] for row in result.data.loads} == {"T1", "T2"}
    with_groups = b.panel_get_overview(
        service_groups=[{"name": "Bơm", "circuit_groups": ["Bơm nước"]}]
    )
    sub = {o.mode: o for o in with_groups.data.options}["service_groups"]
    assert sub.status == "ok" and "sub" in {row[2] for row in sub.panels}
    assert b.service.revisions.rows == []
    assert size(result) < TOOL_RESULT_CAP


def test_build_plan_saves_complete_draft_and_is_idempotent():
    b = builder()
    result = b.panel_build_plan(mode="centralized", request_id="build-1")
    assert result.data is not None, result.issues
    out = result.data
    assert out.version == 1 and out.topology_mode == "centralized"
    plan = b.service.payload_of(b.service.latest())
    assert plan is not None
    supplied = {d.device_id for d in b.context.devices if d.requires_supply}
    assigned = [i for c in plan.circuits for i in c.device_ids]
    assert supplied <= set(assigned) and plan.unassigned_device_ids == []
    assert all(c.ib_a is not None for c in plan.circuits if c.kind != "spare")
    (panel,) = plan.panels
    assert panel.location is not None and panel.location.space_id == LIV  # WC bị cấm
    # quy tắc RCD bắt buộc cho Ổ cắm → có nhóm RCD
    assert plan.rcd_groups and out.rcd_groups
    assert out.circuits_columns[0] == "circuit_id" and len(out.circuits) == len(plan.circuits)
    assert {row[0] for row in out.circuits} == {c.circuit_id for c in plan.circuits}
    assert out.valid is True, out.issues
    assert size(result) < TOOL_RESULT_CAP

    again = b.panel_build_plan(mode="centralized", request_id="build-1")
    assert again.data is not None and again.data.version == 1
    assert len(b.service.revisions.rows) == 1


def test_build_plan_blocked_without_playbook_parameter_saves_nothing():
    b = builder()  # ctx() không có TU_TONG_KIEM_TU_TANG mà T1 có tải → per_storey bị chặn
    assert {o.mode: o.status for o in b.panel_get_overview().data.options}["per_storey"] == (
        "blocked"
    )
    result = b.panel_build_plan(mode="per_storey", request_id="build-1")
    assert result.status == "blocked" and result.data is None
    assert {i.code for i in result.issues} == {ErrorCode.PLAYBOOK_MISSING_DATA.value}
    assert b.service.revisions.rows == []


def test_dedicated_devices_and_mounting_preference():
    b = builder()
    panel_id = b.panel_get_overview().data.options[0].panels[0][0]
    result = b.panel_build_plan(
        mode="centralized",
        request_id="build-2",
        dedicated_device_ids=["dev-001"],
        placements=[{"panel_id": panel_id, "mounting": "surface"}],
    )
    assert result.data is not None
    plan = b.service.payload_of(b.service.latest())
    (own,) = [c for c in plan.circuits if "dev-001" in c.device_ids]
    assert own.dedicated and own.device_ids == ["dev-001"]
    assert plan.panels[0].location.mounting == "surface"
    with pytest.raises(ValueError, match="dedicated_device_ids"):
        b.panel_build_plan(mode="centralized", request_id="x", dedicated_device_ids=["dev-005"])
    with pytest.raises(ValueError, match="placements"):
        b.panel_build_plan(
            mode="centralized", request_id="y", placements=[{"panel_id": "khong-co"}]
        )


def test_rebuild_cannot_override_engineer_lock():
    b = builder()
    b.panel_build_plan(mode="centralized", request_id="build-1")
    plan = b.service.payload_of(b.service.latest())
    b.service.modify(
        1,
        [
            {
                "op": "set",
                "entity_type": "panel",
                "entity_id": plan.panels[0].panel_id,
                "path": "name",
                "value": "TĐ-TỔNG",
                "reason": "Kỹ sư đặt tên",
            }
        ],
        "engineer",
    )
    with pytest.raises(LockConflict):
        b.panel_build_plan(mode="centralized", request_id="build-2")
    assert b.service.latest()["version"] == 2


def test_compact_get_draft_and_registry_schemas():
    b = builder()
    b.panel_build_plan(mode="centralized", request_id="build-1")
    page = b.service.panel_get_draft(section="circuits")
    item = page.data.items[0]
    assert "meta" not in item and "device_ids" not in item and "device_count" in item
    full = b.service.panel_get_draft(section="circuits", entity_ids=[item["circuit_id"]])
    assert "device_ids" in full.data.items[0]
    raw = b.service.panel_get_draft(section="circuits", compact=False)
    assert "meta" in raw.data.items[0]

    registry = ToolRegistry()
    for tool in b.tools():
        registry.add(tool)
    names = {s["name"] for s in registry.schemas()}
    assert names == {"panel_get_overview", "panel_build_plan"}
    result = registry.execute("panel_build_plan", {"mode": "centralized", "request_id": "r-9"})
    assert result["status"] in {"ok", "partial"} and result["data"]["version"] == 2
    bad = registry.execute("panel_build_plan", {"mode": "khong-co", "request_id": "r"})
    assert bad["status"] == "error"


def test_panels_toolset_is_compact():
    from workflow.pipeline import TOOLSETS, toolset_for

    assert TOOLSETS[Stage.PANELS] == {
        "panel_get_overview",
        "panel_build_plan",
        "panel_get_draft",
        "panel_modify_draft",
        "pipeline_get_status",
        "pipeline_propose_change",
    }
    reconcile = toolset_for(Stage.PANELS, reconcile=True)
    assert "panel_build_plan" not in reconcile and "panel_modify_draft" in reconcile
