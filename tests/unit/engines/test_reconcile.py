"""F018 — ``reconcile_panels`` (§5.4): giữ thực thể không đổi đầu vào, tính lại phần bị ảnh hưởng,
LOCK_CONFLICT với mạch khóa chứa device đã xóa, device mới vào ``unassigned``."""

from __future__ import annotations

from contracts.common import EntityMeta, ErrorCode, Issue, Severity
from contracts.panels import PanelPlanPayload, RcdGroup
from engines.reconcile.fingerprint import plan_fingerprints
from engines.reconcile.locks import lock_violations
from engines.reconcile.merge import classify, reconcile_panels
from tests.unit.engines.panel_context import T2, circuit, context, feeder, panel


def stamped(payload: PanelPlanPayload, ctx) -> PanelPlanPayload:
    """Gán fingerprint đầu vào như ``PanelDraftService.stamp``."""
    fps = plan_fingerprints(payload, ctx.devices, ctx.source_refs.model_revision)

    def fix(section, items, key):
        return [
            e.model_copy(
                update={
                    "meta": e.meta.model_copy(
                        update={"inputs_fingerprint": fps[(section, getattr(e, key))]}
                    )
                }
            )
            for e in items
        ]

    return payload.model_copy(
        update={
            "panels": fix("panels", payload.panels, "panel_id"),
            "feeders": fix("feeders", payload.feeders, "feeder_id"),
            "circuits": fix("circuits", payload.circuits, "circuit_id"),
            "rcd_groups": fix("rcd_groups", payload.rcd_groups, "rcd_group_id"),
        }
    )


def approved(ctx, locked=()):
    meta = EntityMeta(origin="rule", inputs_fingerprint="b" * 64, updated_in_version=1)
    payload = PanelPlanPayload(
        context_id=ctx.context_id,
        topology_mode="centralized",
        supply_profile_id="NC-1P",
        panels=[panel("P")],
        feeders=[feeder("P")],
        circuits=[
            circuit(1, device_ids=("dev-001", "dev-003"), locked=locked),
            circuit(2, group="Chiếu sáng", kind="lighting", device_ids=("dev-002",)),
            circuit(3, group="Bơm nước", device_ids=("dev-004",)),
        ],
        rcd_groups=[
            RcdGroup(
                rcd_group_id="g1",
                panel_id="P",
                name="RCD1",
                circuit_ids=["c-P-01"],
                implementation="shared_rccb",
                required_idn_ma=30,
                required_type="A",
                reason="ổ cắm",
                rule_ids=[],
                meta=meta,
            )
        ],
        phase_loads=[],
    )
    return stamped(payload, ctx)


def new_context(devices):
    ctx = context(devices=devices)
    return ctx.model_copy(update={"context_id": "ctx-2"})


def statuses(result, entity_type):
    return {e.entity_id: e.status for e in result.report.entities if e.entity_type == entity_type}


def test_classify_generic_framework():
    meta = EntityMeta(origin="rule", inputs_fingerprint="a" * 64, updated_in_version=1)
    assert classify(meta, "a" * 64) == "unchanged"
    assert classify(meta, "c" * 64, fp_old="c" * 64) == "unchanged"  # meta cũ trước F018
    assert classify(meta, "c" * 64) == "recompute"
    locked = meta.model_copy(update={"locked_fields": ["name"]})
    assert classify(locked, "c" * 64) == "recompute_locked"


def test_unchanged_inputs_are_kept_identical():
    old = context()
    prev = approved(old)
    devices = [
        d.model_copy(update={"p_w": 300.0}) if d.device_id == "dev-002" else d for d in old.devices
    ]
    result = reconcile_panels(prev, old, new_context(devices))
    circuits = {c.circuit_id: c for c in result.payload.circuits}
    assert statuses(result, "circuit") == {
        "c-P-01": "unchanged",
        "c-P-02": "affected",
        "c-P-03": "unchanged",
    }
    assert circuits["c-P-01"] == prev.circuits[0]  # copy nguyên, cả meta
    assert circuits["c-P-02"].meta.origin == "reconcile"
    assert circuits["c-P-02"].p_installed_w == 300.0
    assert statuses(result, "rcd_group") == {"g1": "unchanged"}
    assert result.payload.context_id == "ctx-2"
    assert result.report.changeset.modified[0].entity_id == "dev-002"
    assert result.affected_panel_ids == {"P"}
    assert not [i for i in result.report.issues if i.severity == Severity.ERROR]


def test_no_change_keeps_everything():
    old = context()
    prev = approved(old)
    result = reconcile_panels(prev, old, new_context(old.devices))
    assert {e.status for e in result.report.entities} == {"unchanged"}
    assert result.payload.circuits == prev.circuits and result.affected_panel_ids == set()


def test_removed_device_drops_from_unlocked_circuit_and_empties_circuit():
    old = context()
    prev = approved(old)
    devices = [d for d in old.devices if d.device_id not in {"dev-003", "dev-004"}]
    result = reconcile_panels(prev, old, new_context(devices))
    circuits = {c.circuit_id: c for c in result.payload.circuits}
    assert circuits["c-P-01"].device_ids == ["dev-001"]
    assert "c-P-03" not in circuits
    assert ("circuits", "c-P-03") in result.removed_reasons
    assert statuses(result, "circuit")["c-P-03"] == "removed"
    assert result.report.changeset.removed == ["dev-003", "dev-004"]


def test_locked_device_ids_with_removed_device_is_lock_conflict():
    old = context()
    prev = approved(old, locked=("device_ids",))
    devices = [d for d in old.devices if d.device_id != "dev-003"]
    result = reconcile_panels(prev, old, new_context(devices))
    (issue,) = [i for i in result.report.issues if i.code == "LOCK_CONFLICT"]
    assert issue.severity == Severity.ERROR and issue.entity_id == "c-P-01"
    assert issue.data["removed_device_ids"] == ["dev-003"]
    kept = next(c for c in result.payload.circuits if c.circuit_id == "c-P-01")
    assert kept.device_ids == ["dev-001", "dev-003"]  # trường khóa giữ nguyên
    assert statuses(result, "circuit")["c-P-01"] == "lock_conflict"


def test_locked_other_field_recomputes_rest_without_conflict():
    old = context()
    prev = approved(old, locked=("name",))
    devices = [d for d in old.devices if d.device_id != "dev-003"]
    result = reconcile_panels(prev, old, new_context(devices))
    kept = next(c for c in result.payload.circuits if c.circuit_id == "c-P-01")
    assert kept.device_ids == ["dev-001"] and kept.name == "C1"
    assert kept.meta.origin == "engineer" and kept.meta.locked_fields == ["name"]
    assert not result.report.issues


def test_new_device_goes_to_unassigned():
    old = context()
    prev = approved(old)
    extra = old.devices[0].model_copy(update={"device_id": "dev-010"})
    result = reconcile_panels(prev, old, new_context([*old.devices, extra]))
    assert result.report.unassigned_ids == ["dev-010"]
    assert result.payload.unassigned_device_ids == ["dev-010"]
    assert statuses(result, "device") == {"dev-010": "new"}
    assert {e.status for e in result.report.entities if e.entity_type == "circuit"} == {"unchanged"}


# --- M35: cây tủ ba cấp ---------------------------------------------------------------------------


def three_levels(ctx) -> PanelPlanPayload:
    """P (tổng) → P2 → P3, mỗi tủ một mạch."""
    base = approved(ctx)
    return stamped(
        base.model_copy(
            update={
                "panels": [panel("P"), panel("P2", "storey", storey=T2), panel("P3", "sub")],
                "feeders": [feeder("P"), feeder("P2", "P"), feeder("P3", "P2")],
                "circuits": [
                    circuit(1, "P", device_ids=("dev-001",)),
                    circuit(1, "P2", group="Chiếu sáng", kind="lighting", device_ids=("dev-002",)),
                    circuit(1, "P3", group="Bơm nước", device_ids=("dev-004",)),
                ],
                "rcd_groups": [],
            }
        ),
        ctx,
    )


def test_power_change_marks_every_upstream_feeder_and_nothing_else():
    old = context()
    prev = three_levels(old)

    def changed(device_id):
        devices = [
            d.model_copy(update={"p_w": 1500.0}) if d.device_id == device_id else d
            for d in old.devices
        ]
        return reconcile_panels(prev, old, new_context(devices))

    deep = changed("dev-004")
    assert statuses(deep, "feeder") == dict.fromkeys(("f-P", "f-P2", "f-P3"), "affected")
    assert statuses(deep, "circuit") == {
        "c-P-01": "unchanged",
        "c-P2-01": "unchanged",
        "c-P3-01": "affected",
    }
    assert deep.affected_panel_ids == {"P3"}  # tủ trên không cân pha, gom RCD lại
    middle = changed("dev-002")
    assert statuses(middle, "feeder") == {
        "f-P": "affected",
        "f-P2": "affected",
        "f-P3": "unchanged",
    }


def test_moving_a_device_keeps_every_circuit_and_feeder():
    old = context()
    prev = three_levels(old)
    devices = [
        d.model_copy(update={"position_m": d.position_m.model_copy(update={"x": 7.0})})
        if d.device_id == "dev-004"
        else d
        for d in old.devices
    ]
    result = reconcile_panels(prev, old, new_context(devices))
    assert set(statuses(result, "circuit").values()) == {"unchanged"}
    assert set(statuses(result, "feeder").values()) == {"unchanged"}
    assert result.payload.circuits == prev.circuits


def test_lock_violation_names_the_field_and_the_cause():
    meta = EntityMeta(
        origin="engineer",
        locked_fields=["device_ids", "name"],
        inputs_fingerprint="b" * 64,
        updated_in_version=1,
    )
    overload = Issue(
        code=ErrorCode.CIRCUIT_OVERLOADED,
        severity=Severity.ERROR,
        message="Mạch vượt công suất",
        entity_type="circuit",
        entity_id="c1",
    )
    relevant = {"circuit": ("device_ids",)}
    (issue,) = lock_violations([("circuit", "c1", "Mạch C1", meta)], [overload], relevant)
    assert issue.code == ErrorCode.LOCK_CONFLICT and issue.severity == Severity.ERROR
    assert issue.data == {"locked_fields": ["device_ids"], "causes": ["CIRCUIT_OVERLOADED"]}
    assert "device_ids" in issue.message and "Mạch vượt công suất" in issue.message
    only_name = meta.model_copy(update={"locked_fields": ["name"]})
    assert lock_violations([("circuit", "c1", "C1", only_name)], [overload], relevant) == []
    assert lock_violations([("circuit", "c2", "C2", meta)], [overload], relevant) == []
