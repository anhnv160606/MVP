"""F015 — ``panel_save_draft`` / ``panel_get_draft`` / ``panel_modify_draft`` trên store giả lập.

Nguồn 3 pha; tủ tổng P (T1) cấp hai tủ tầng Q (T2) và R (T3) bằng feeder 3 pha. Giá trị playbook chỉ
dùng trong test.
"""

from __future__ import annotations

from typing import Any

import pytest

from contracts.common import ErrorCode, Stage
from contracts.panels import PanelPlanPayload
from database.errors import StoreConflict, VersionConflict
from tests.unit.engines.panel_context import T2, T3, circuit, device, feeder, panel
from tests.unit.engines.test_panel_validation import ctx
from tools.phase2.panel_drafts import PanelDraftService


class FakeRevisions:
    """Mô phỏng RPC ``design_save_revision``: version tăng dần, idempotent theo ``request_id``."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def latest(self, project_id: str, stage: Stage) -> dict[str, Any] | None:
        return self.rows[-1] if self.rows else None

    def save(self, project_id, stage, row, expected_version):
        for saved in self.rows:
            if saved["request_id"] == row["request_id"]:
                return {"status": "duplicate", "row": saved}
        current = self.rows[-1]["version"] if self.rows else None
        if current != expected_version:
            raise VersionConflict("stale", {"current_version": current})
        saved = dict(
            row, version=(current or 0) + 1, plan_id="plan-1", review_status="pending_review"
        )
        self.rows.append(saved)
        return {"status": "saved", "row": saved}


def context():
    c = ctx(phases=3)
    extra = [
        device(6, T2, 1.0, 4.0, p_w=1000.0),
        device(7, T3, 0.0, 0.0, p_w=600.0),
        device(8, T3, 1.0, 0.0, p_w=400.0),
    ]
    return c.model_copy(update={"devices": [*c.devices, *extra]})


def payload(c) -> dict[str, Any]:
    panels = [
        panel("P", phases=3),
        panel("Q", role="storey", phases=3, storey=T2),
        panel("R", role="storey", phases=3, storey=T3),
    ]
    feeders = [feeder("P", phases=3), feeder("Q", "P", phases=3), feeder("R", "P", phases=3)]
    circuits = [
        circuit(1, "P", device_ids=("dev-001",)),
        circuit(2, "P", group="Chiếu sáng", kind="lighting", device_ids=("dev-002", "dev-005")),
        circuit(1, "Q", device_ids=("dev-003",)),
        circuit(2, "Q", device_ids=("dev-006",)),
        circuit(3, "Q", group="Bơm nước", kind="dedicated", device_ids=("dev-004",)),
        # R cố ý dồn cả hai mạch vào L1: không bị cân lại khi chỉ sửa Q
        circuit(1, "R", device_ids=("dev-007",)),
        circuit(2, "R", device_ids=("dev-008",)),
    ]
    plan = PanelPlanPayload(
        context_id=c.context_id,
        topology_mode="per_storey",
        supply_profile_id=c.supply.supply_profile_id,
        panels=panels,
        feeders=feeders,
        circuits=[x.model_copy(update={"ib_a": None, "p_demand_w": None}) for x in circuits],
        rcd_groups=[],
        phase_loads=[],
    )
    return plan.model_dump(mode="json")


@pytest.fixture
def service():
    c = context()
    return PanelDraftService("proj-1", context=c, revisions=FakeRevisions())


def current(service: PanelDraftService) -> PanelPlanPayload:
    plan = service.payload_of(service.latest())
    assert plan is not None
    return plan


def by_id(plan: PanelPlanPayload):
    return {c.circuit_id: c for c in plan.circuits}


def test_save_draft_recomputes_currents_and_is_idempotent(service):
    result = service.panel_save_draft(payload(service.context), request_id="r1")
    assert result.status == "ok" and result.data is not None
    assert result.data.version == 1
    plan = current(service)
    assert all(c.ib_a is not None for c in plan.circuits)
    assert all(f.ib_a is not None for f in plan.feeders)
    assert {pl.panel_id for pl in plan.phase_loads} == {"P", "Q", "R"}
    assert plan.unassigned_device_ids == []
    assert all(c.meta.updated_in_version == 1 for c in plan.circuits)
    # Chưa có vị trí tủ, chưa nhóm RCD → validation báo lỗi nhưng revision vẫn lưu
    assert not result.data.validation.valid
    codes = {i.code for i in result.data.validation.issues}
    assert ErrorCode.PANEL_LOCATION_INVALID.value in codes

    again = service.panel_save_draft(payload(service.context), request_id="r1")
    assert again.data is not None and again.data.version == 1
    assert len(service.revisions.rows) == 1


def test_get_draft_pages_sections(service):
    empty = service.panel_get_draft()
    assert empty.data is not None and empty.data.version is None and empty.data.items == []
    service.panel_save_draft(payload(service.context), request_id="r1")
    page = service.panel_get_draft(section="circuits", limit=3)
    assert page.data is not None and page.page is not None
    assert page.page.total == 7 and page.page.next_offset == 3 and len(page.data.items) == 3
    assert page.data.summary["panels"] == 3 and page.data.summary["feeders"] == 3
    only = service.panel_get_draft(section="panels", entity_ids=["Q"])
    assert only.data is not None and [i["panel_id"] for i in only.data.items] == ["Q"]
    with pytest.raises(ValueError):
        service.panel_get_draft(section="devices")


def test_modify_recomputes_only_affected_panels_and_keeps_locked_fields(service):
    service.panel_save_draft(payload(service.context), request_id="r1")
    # Kỹ sư khóa pha mạch c-Q-01 ở L3
    eng, _ = service.modify(
        1,
        [
            {
                "op": "set",
                "entity_type": "circuit",
                "entity_id": "c-Q-01",
                "path": "phases",
                "value": ["L3"],
                "reason": "kỹ sư chọn pha",
            }
        ],
        "engineer",
    )
    assert eng.version == 2
    after_eng = by_id(current(service))
    assert after_eng["c-Q-01"].meta.locked_fields == ["phases"]
    assert after_eng["c-Q-01"].meta.origin == "engineer"
    assert after_eng["c-Q-01"].phases == ["L3"]
    r_before = {k: v for k, v in after_eng.items() if k.startswith("c-R")}
    assert [c.phases for c in r_before.values()] == [["L1"], ["L1"]]

    # Agent chuyển dev-006 từ c-Q-02 sang c-Q-01
    result = service.panel_modify_draft(
        2,
        [
            {
                "op": "move_to",
                "entity_type": "device",
                "entity_id": "dev-006",
                "path": "circuit_id",
                "value": "c-Q-01",
                "reason": "gom ổ cắm",
            }
        ],
    )
    assert result.data is not None and result.data.version == 3
    plan = current(service)
    circuits = by_id(plan)
    assert circuits["c-Q-01"].device_ids == ["dev-003", "dev-006"]
    assert circuits["c-Q-01"].p_installed_w == 2000.0  # 2.5 tính lại cho tủ Q
    assert circuits["c-Q-02"].p_installed_w in (0.0, None)
    assert circuits["c-Q-01"].phases == ["L3"]  # trường khóa không bị cân lại
    # Tủ R không bị ảnh hưởng: pha và meta giữ nguyên
    for key, before in r_before.items():
        assert circuits[key].phases == before.phases
        assert circuits[key].meta == before.meta
    # 2.7: ổ cắm bắt buộc RCD → nhóm RCD chỉ gom lại cho tủ có mạch đổi (Q); P chỉ cân lại pha
    assert {g.panel_id for g in plan.rcd_groups} == {"Q"}
    assert circuits["c-Q-01"].rcd_group_id is not None
    assert circuits["c-R-01"].rcd_group_id is None
    changed = {(c.entity_type, c.entity_id) for c in result.data.diff.changes}
    assert ("circuit", "c-Q-01") in changed and ("circuit", "c-R-01") not in changed
    assert circuits["c-Q-01"].meta.updated_in_version == 3


def test_agent_cannot_change_or_remove_locked_fields(service):
    service.panel_save_draft(payload(service.context), request_id="r1")
    service.modify(
        1,
        [
            {
                "op": "lock",
                "entity_type": "circuit",
                "entity_id": "c-P-01",
                "path": "name",
                "reason": "giữ tên",
            }
        ],
        "engineer",
    )
    set_name = {
        "op": "set",
        "entity_type": "circuit",
        "entity_id": "c-P-01",
        "path": "name",
        "value": "C1 mới",
        "reason": "đổi tên",
    }
    with pytest.raises(StoreConflict) as err:
        service.panel_modify_draft(2, [set_name])
    assert err.value.code == ErrorCode.LOCK_CONFLICT
    with pytest.raises(StoreConflict):
        service.panel_modify_draft(
            2,
            [
                {
                    "op": "remove",
                    "entity_type": "circuit",
                    "entity_id": "c-P-01",
                    "reason": "xóa",
                }
            ],
        )
    with pytest.raises(StoreConflict):
        service.panel_modify_draft(
            2,
            [
                {
                    "op": "unlock",
                    "entity_type": "circuit",
                    "entity_id": "c-P-01",
                    "path": "name",
                    "reason": "x",
                }
            ],
        )
    # Lưu lại toàn bộ payload với trường khóa bị đổi cũng bị chặn
    data = current(service).model_dump(mode="json")
    data["circuits"] = [
        dict(c, name="khác") if c["circuit_id"] == "c-P-01" else c for c in data["circuits"]
    ]
    with pytest.raises(StoreConflict) as err:
        service.panel_save_draft(data, request_id="r2")
    assert err.value.code == ErrorCode.LOCK_CONFLICT
    assert len(service.revisions.rows) == 2
    # panel_validate báo LOCK_CONFLICT thay vì lưu
    report = service.panel_validate(data)
    assert report.data is not None
    assert any(i.code == ErrorCode.LOCK_CONFLICT.value for i in report.data.issues)


def test_modify_version_conflict_and_circuit_move_between_panels(service):
    service.panel_save_draft(payload(service.context), request_id="r1")
    op = {
        "op": "move_to",
        "entity_type": "circuit",
        "entity_id": "c-Q-02",
        "path": "panel_id",
        "value": "R",
        "reason": "chuyển tủ",
    }
    with pytest.raises(VersionConflict):
        service.panel_modify_draft(5, [op])
    result = service.panel_modify_draft(1, [op])
    assert result.data is not None
    moved = by_id(current(service))["c-Q-02"]
    assert moved.panel_id == "R" and moved.number == 3
    assert moved.rcd_group_id is not None  # nhóm RCD gom lại ở tủ R


def test_render_sld_failure_keeps_revision():
    def boom(plan_id: str, version: int):
        raise RuntimeError("renderer down")

    svc = PanelDraftService("proj-1", context=context(), revisions=FakeRevisions(), render_sld=boom)
    result = svc.panel_save_draft(payload(svc.context), request_id="r1")
    assert result.data is not None and result.data.version == 1
    assert [a.status for a in result.data.artifacts] == ["failed"]
    assert len(svc.revisions.rows) == 1


def _rename(cid: str, name: str) -> dict[str, Any]:
    return {
        "op": "set",
        "entity_type": "circuit",
        "entity_id": cid,
        "path": "name",
        "value": name,
        "reason": "đổi tên",
    }


def _set_group(cid: str, gid: str | None, version: int, service) -> Any:
    return service.panel_modify_draft(
        version,
        [
            {
                "op": "set",
                "entity_type": "circuit",
                "entity_id": cid,
                "path": "rcd_group_id",
                "value": gid,
                "reason": "đổi nhóm RCD",
            }
        ],
    )


def test_agent_rcd_regrouping_is_kept_not_redone_by_engine(service):
    """N1: Agent gộp hai mạch ổ cắm vào một RCD rồi tách lại; bước gom lại RCD theo playbook
    không được ghi đè (trước đây tool trả ok mà bản nháp không đổi)."""
    service.panel_save_draft(payload(service.context), request_id="r1")
    service.modify(1, [_rename("c-Q-01", "Ổ cắm khách")], "engineer")
    before = by_id(current(service))
    g1, g2 = before["c-Q-01"].rcd_group_id, before["c-Q-02"].rcd_group_id
    assert g1 and g2 and g1 != g2

    merged = _set_group("c-Q-02", g1, 2, service)
    assert merged.data is not None and merged.data.version == 3
    plan = current(service)
    assert by_id(plan)["c-Q-02"].rcd_group_id == g1
    groups = {g.rcd_group_id: g for g in plan.rcd_groups}
    assert set(groups[g1].circuit_ids) == {"c-Q-01", "c-Q-02"}
    assert g2 not in groups  # nhóm rỗng bị xóa

    split = service.panel_modify_draft(
        3,
        [
            {
                "op": "add",
                "entity_type": "rcd_group",
                "value": {"name": "RCD tách", "circuit_ids": ["c-Q-02"]},
                "reason": "tách để một ổ rò không cắt cả nhà",
            }
        ],
    )
    assert split.data is not None and split.data.version == 4
    plan = current(service)
    circuits = by_id(plan)
    groups = {g.rcd_group_id: g for g in plan.rcd_groups}
    new_id = circuits["c-Q-02"].rcd_group_id
    assert new_id not in (None, g1) and circuits["c-Q-01"].rcd_group_id == g1
    assert groups[new_id].name == "RCD tách" and groups[new_id].circuit_ids == ["c-Q-02"]
    assert groups[g1].circuit_ids == ["c-Q-01"]
    # thông số RCD lấy từ nhóm cũ, không hard-code
    assert groups[new_id].required_idn_ma == groups[g1].required_idn_ma
    assert groups[new_id].implementation == groups[g1].implementation
    changed = {(c.entity_type, c.entity_id) for c in split.data.diff.changes}
    assert ("rcd_group", new_id) in changed


def test_set_rcd_group_to_unknown_group_is_refused(service):
    service.panel_save_draft(payload(service.context), request_id="r1")
    with pytest.raises(ValueError, match="Không có nhóm RCD"):
        _set_group("c-Q-01", "khong-co", 1, service)
    assert len(service.revisions.rows) == 1


def test_modify_without_change_is_refused_and_saves_nothing(service):
    """V9: thao tác không đổi gì không tạo version mới và không trả ok."""
    service.panel_save_draft(payload(service.context), request_id="r1")
    name = by_id(current(service))["c-Q-01"].name
    with pytest.raises(ValueError, match="không làm thay đổi"):
        service.panel_modify_draft(1, [_rename("c-Q-01", name)])
    assert len(service.revisions.rows) == 1


def test_regrouped_rcd_names_do_not_clash_with_kept_groups(service):
    """L1: nhóm gom lại cho tủ bị ảnh hưởng không trùng tên "RCDn" với nhóm được giữ cùng tủ."""
    from tools.phase2.panel_drafts import _unique_rcd_names

    service.panel_save_draft(payload(service.context), request_id="r1")
    service.modify(1, [_rename("c-Q-01", "Ổ cắm khách")], "engineer")
    plan = current(service)
    group = plan.rcd_groups[0]
    kept = [group.model_copy(update={"name": "RCD1 – ổ cắm"})]
    fresh = [
        group.model_copy(update={"rcd_group_id": "g-new", "name": "RCD1 – chiếu sáng"}),
        group.model_copy(update={"rcd_group_id": "g-new2", "name": "RCD2 – bếp"}),
    ]
    names = [g.name for g in _unique_rcd_names(kept, fresh)]
    assert names == ["RCD2 – chiếu sáng", "RCD3 – bếp"]
    other = group.model_copy(update={"panel_id": "khac", "rcd_group_id": "g3", "name": "RCD1 – x"})
    assert _unique_rcd_names(kept, [other])[0].name == "RCD1 – x"  # tủ khác: không đổi
