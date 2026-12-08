"""F027 — ``validate_sizing`` (engines/validation/sizing.py) và khóa vỏ tủ/ống trong ``run_sizing``.

Workspace giả ``sizing_fixture`` (giá trị thử nghiệm). MCB 32 A được gán đường cong C để feeder F1 đạt
cắt tự động → phương án gốc hợp lệ, chỉ còn cảnh báo ``PLAYBOOK_UNVERIFIED``.
"""

from __future__ import annotations

from typing import Any

from contracts.common import ErrorCode, RevisionRef, Severity
from contracts.sizing import SizingPayload, SizingWorkspace
from engines.sizing.runner import run_sizing
from engines.validation.sizing import lock_conflicts, used_catalog_ids, validate_sizing
from tests.unit.engines.sizing_fixture import (
    catalog,
    conduit,
    parameters,
    with_device_specs,
    with_playbook,
    workspace,
)

PLAN = "00000000-0000-0000-0000-0000000000a1"


def ref(stage: str) -> RevisionRef:
    return RevisionRef(stage=stage, plan_id=PLAN, version=1, payload_hash="0" * 64)


def valid_ws(**kwargs: Any) -> SizingWorkspace:
    items = with_device_specs(catalog(), "MCB-1P-32A", curve="C")
    return with_playbook(workspace(**kwargs), catalog=items)


def payload_of(ws: SizingWorkspace, **kwargs: Any) -> SizingPayload:
    r = run_sizing(ws, **kwargs)
    return SizingPayload(
        routing_ref=ref("routing"),
        panels_ref=ref("panels"),
        supply_profile_id="SP1",
        lines=r.lines,
        rcd_selections=r.rcd_selections,
        panel_selections=r.panel_selections,
        containment_sizings=r.containment_sizings,
        unresolved=r.unresolved,
    )


def errors(issues) -> list[tuple[str, str | None]]:
    return [(i.code, i.entity_id) for i in issues if i.severity == Severity.ERROR]


def replace_line(payload: SizingPayload, owner_id: str, **update: Any) -> SizingPayload:
    lines = [
        line.model_copy(update=update) if line.owner_id == owner_id else line
        for line in payload.lines
    ]
    return payload.model_copy(update={"lines": lines})


def test_converged_payload_is_valid_with_one_unverified_warning_per_catalog_item():
    ws = valid_ws()
    payload = payload_of(ws)
    issues = validate_sizing(payload, ws)
    assert errors(issues) == []
    unverified = [i for i in issues if i.code == ErrorCode.PLAYBOOK_UNVERIFIED]
    assert all(i.severity == Severity.WARNING for i in unverified)
    used = used_catalog_ids(payload)
    assert sorted(i.entity_id for i in unverified) == sorted(used)  # mỗi mục một issue
    assert "line:C2" in used["RCBO-2P-16A"]
    assert "panel:P1" in used[payload.panel_selections[0].cabinet_catalog_id]


def test_failed_line_checks_are_errors():
    ws = valid_ws()
    base = payload_of(ws)
    c1 = next(line for line in base.lines if line.owner_id == "C1")
    bad = replace_line(
        base,
        "C1",
        voltage_drop=c1.voltage_drop.model_copy(update={"du_total_pct": 3.5, "ok": False}),
        overload=c1.overload.model_copy(update={"ok": False}),
        short_circuit=c1.short_circuit.model_copy(
            update={"breaking_ok": False, "disconnection_ok": False, "thermal_ok": False}
        ),
    )
    found = errors(validate_sizing(bad, ws))
    assert set(found) >= {
        (ErrorCode.VOLTAGE_DROP_EXCEEDED, "C1"),
        (ErrorCode.OVERLOAD_COORDINATION_FAILED, "C1"),
        (ErrorCode.BREAKING_CAPACITY_INSUFFICIENT, "C1"),
        (ErrorCode.DISCONNECTION_NOT_ASSURED, "C1"),
        (ErrorCode.THERMAL_WITHSTAND_FAILED, "C1"),
    }


def test_missing_line_is_error_but_feeder_without_route_is_warning():
    ws = valid_ws()
    base = payload_of(ws)
    dropped = base.model_copy(update={"lines": [x for x in base.lines if x.owner_id != "C3"]})
    issues = validate_sizing(dropped, ws)
    missing = [i for i in issues if i.entity_id == "C3"]
    assert [(i.code, i.data.get("check")) for i in missing] == [
        (ErrorCode.OVERLOAD_COORDINATION_FAILED, "missing_line")
    ]
    # Feeder F1 không có route trong bản routing đã duyệt → chỉ cảnh báo NO_ROUTE
    routing = ws.routing.model_copy(
        update={
            "routes": [r for r in ws.routing.routes if r.owner_id != "F1"],
            "containments": [c for c in ws.routing.containments if c.containment_id != "TR1"],
        }
    )
    ws_nf = ws.model_copy(update={"routing": routing})
    no_feeder = payload_of(ws_nf)
    issues = validate_sizing(no_feeder, ws_nf)
    f1 = [i for i in issues if i.entity_id == "F1"]
    assert [(i.code, i.severity) for i in f1] == [(ErrorCode.NO_ROUTE, Severity.WARNING)]


def test_cabinet_without_module_spare_and_overfilled_containment_are_errors():
    ws = valid_ws()
    base = payload_of(ws)
    panel = base.panel_selections[0]
    short = panel.model_copy(update={"modules_available": int(panel.modules_used)})
    run = next(c for c in base.containment_sizings if c.containment_id == "T1")
    full = run.model_copy(update={"fill_pct": run.fill_limit_pct + 5})
    bad = base.model_copy(
        update={
            "panel_selections": [short],
            "containment_sizings": [
                full if c.containment_id == "T1" else c
                for c in base.containment_sizings
                if c.containment_id != "K3"
            ],
        }
    )
    issues = validate_sizing(bad, ws)
    by = {(i.code, i.entity_id): i for i in issues if i.severity == Severity.ERROR}
    cabinet = by[(ErrorCode.CABINET_NOT_FOUND, "P1")]
    assert cabinet.data["check"] == "modules"
    assert cabinet.data["modules_required"] > cabinet.data["modules_available"]
    assert by[(ErrorCode.CONTAINMENT_OVERFILL, "T1")].data["check"] == "fill"
    assert by[(ErrorCode.CONTAINMENT_OVERFILL, "K3")].data["check"] == "missing_size"


def test_selectivity_violation_is_warning_only():
    ws = valid_ws()
    base = payload_of(ws)
    panel = base.panel_selections[0]
    weak = panel.model_copy(
        update={"main_protection": panel.main_protection.model_copy(update={"in_a": 20.0})}
    )
    issues = validate_sizing(base.model_copy(update={"panel_selections": [weak]}), ws)
    sel = [i for i in issues if i.code == ErrorCode.SELECTIVITY_NOT_MET]
    assert [(i.entity_type, i.entity_id, i.severity) for i in sel] == [
        ("panel", "P1", Severity.WARNING)
    ]
    assert sel[0].data["required_in_a"] == 32.0  # 1,6 × 20 A (C3)
    assert errors(issues) == []


def test_missing_spare_parameter_gives_playbook_missing_data():
    ws = valid_ws()
    payload = payload_of(ws)
    no_spare = with_playbook(ws, parameters=parameters(DU_PHONG_MO_DUN_PCT=None))
    found = errors(validate_sizing(payload, no_spare))
    assert (ErrorCode.PLAYBOOK_MISSING_DATA, "DU_PHONG_MO_DUN_PCT") in found


def test_lock_conflict_when_locked_field_changes():
    ws = valid_ws()
    base = payload_of(ws)
    c3 = next(line for line in base.lines if line.owner_id == "C3")
    locked = replace_line(
        base, "C3", meta=c3.meta.model_copy(update={"locked_fields": ["cable.catalog_id"]})
    )
    other = c3.cable.model_copy(update={"catalog_id": "CU-PVC-1C-4"})
    changed = replace_line(locked, "C3", cable=other)
    conflicts = lock_conflicts(locked, changed)
    assert [(i.code, i.entity_id, i.data["path"]) for i in conflicts] == [
        (ErrorCode.LOCK_CONFLICT, c3.sizing_id, "cable.catalog_id")
    ]
    assert lock_conflicts(locked, locked) == []
    assert (ErrorCode.LOCK_CONFLICT, c3.sizing_id) in errors(
        validate_sizing(changed, ws, previous=locked)
    )


# --- khóa vỏ tủ / ống trong run_sizing (F027) ---------------------------------------------


def test_locked_cabinet_is_kept_and_rechecked():
    ws = valid_ws()
    result = run_sizing(ws, locked_cabinets={"P1": "TU-1P-5M-SUR-63A"})
    selection = result.panel_selections[0]
    assert selection.cabinet_catalog_id == "TU-1P-5M-SUR-63A"  # không tự đổi sang tủ 6 mô đun
    assert selection.modules_available == 5
    issue = next(i for i in result.unresolved if i.code == ErrorCode.CABINET_NOT_FOUND)
    assert issue.data["locked"] is True and issue.data["modules_required"] == 6
    payload = payload_of(ws, locked_cabinets={"P1": "TU-1P-5M-SUR-63A"})
    assert (ErrorCode.CABINET_NOT_FOUND, "P1") in errors(validate_sizing(payload, ws))
    # tủ khóa đủ mô đun → không lỗi, giữ đúng mã đã khóa
    big = run_sizing(ws, locked_cabinets={"P1": "TU-1P-12M-SUR-63A"})
    assert big.panel_selections[0].cabinet_catalog_id == "TU-1P-12M-SUR-63A"
    assert not [i for i in big.unresolved if i.code == ErrorCode.CABINET_NOT_FOUND]


def test_locked_containment_kept_and_overfill_flagged():
    ws = with_playbook(valid_ws(), catalog=[*valid_ws().playbook.catalog, conduit(10, 6)])
    result = run_sizing(ws, locked_containments={"K2": "ONG-D10"})
    k2 = next(c for c in result.containment_sizings if c.containment_id == "K2")
    assert k2.catalog_id == "ONG-D10" and k2.fill_pct > k2.fill_limit_pct
    issue = next(i for i in result.unresolved if i.entity_id == "K2")
    assert issue.code == ErrorCode.CONTAINMENT_OVERFILL and issue.data["locked"] is True
    # không khóa → engine chọn ống đủ lớn (bỏ D10)
    free = run_sizing(ws)
    assert next(c for c in free.containment_sizings if c.containment_id == "K2").catalog_id != (
        "ONG-D10"
    )
    # mục đã khóa không có trong catalog → PLAYBOOK_MISSING_DATA, không có kích thước
    gone = run_sizing(ws, locked_containments={"K2": "ONG-KHONG-CO"})
    assert "K2" not in {c.containment_id for c in gone.containment_sizings}
    assert any(
        i.code == ErrorCode.PLAYBOOK_MISSING_DATA and i.entity_id == "K2" for i in gone.unresolved
    )
