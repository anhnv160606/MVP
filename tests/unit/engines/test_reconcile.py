"""F018 — ``reconcile_panels`` (§5.4): giữ thực thể không đổi đầu vào, tính lại phần bị ảnh hưởng,
LOCK_CONFLICT với mạch khóa chứa device đã xóa, device mới vào ``unassigned``."""

from __future__ import annotations

from contracts.common import EntityMeta, Severity
from contracts.panels import PanelPlanPayload, RcdGroup
from engines.reconcile.fingerprint import plan_fingerprints
from engines.reconcile.merge import classify, reconcile_panels
from tests.unit.engines.panel_context import circuit, context, feeder, panel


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
