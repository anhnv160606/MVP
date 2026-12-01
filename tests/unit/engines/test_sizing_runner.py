"""F025 — vòng lặp sizing ``run_sizing()`` (engines/sizing/runner.py, §12.6)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from contracts.playbook import CatalogItem
from contracts.sizing import LineSizing, SizingWorkspace
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cable import select_cable_protection
from engines.sizing.runner import run_sizing
from tests.unit.engines import sizing_fixture as fx


def _lines(result) -> dict[str, LineSizing]:  # type: ignore[no-untyped-def]
    return {line.owner_id: line for line in result.lines}


def _codes(result, owner: str) -> list[str]:  # type: ignore[no-untyped-def]
    return [i.code for i in result.unresolved if i.entity_id == owner]


def test_runner_upsizes_branch_circuit_for_voltage_drop() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 60.0)
    result = run_sizing(ws)
    c3 = _lines(result)["C3"]
    assert c3.cable.phase_mm2 == 6.0
    assert c3.voltage_drop.ok and c3.voltage_drop.du_total_pct <= 5
    assert c3.iterations == 1
    assert result.iterations_total >= 1
    assert not {ErrorCode.VOLTAGE_DROP_EXCEEDED, ErrorCode.VOLTAGE_DROP_UNRESOLVABLE} & set(
        _codes(result, "C3")
    )
    # Tuyến không liên quan giữ nguyên.
    assert _lines(result)["C1"].cable.phase_mm2 == 1.5 and _lines(result)["C1"].iterations == 0


def test_runner_prefers_feeder_when_feeder_share_exceeds_allocation() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-F1", 30.0)
    result = run_sizing(ws)
    lines = _lines(result)
    # F1 30 m chiếm ≈ 2,9 % > SUT_AP_PHAN_BO_TRUC_PCT 1,5 → tăng feeder (16 mm²) thay vì C1.
    assert lines["F1"].cable.phase_mm2 == 16.0
    assert lines["F1"].voltage_drop.du_own_pct <= 1.5
    assert lines["C1"].cable.phase_mm2 == 1.5 and lines["C1"].iterations == 0
    assert lines["C1"].voltage_drop.ok
    assert lines["C1"].voltage_drop.du_upstream_pct == pytest.approx(
        lines["F1"].voltage_drop.du_own_pct
    )


def test_unresolvable_voltage_drop_goes_to_unresolved() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 200.0)
    result = run_sizing(ws)
    c3 = _lines(result)["C3"]
    assert not c3.voltage_drop.ok
    assert c3.cable.phase_mm2 <= 10  # không vượt TIET_DIEN_TOI_DA_MACH_NHANH_MM2
    assert ErrorCode.VOLTAGE_DROP_UNRESOLVABLE in _codes(result, "C3")


def test_locked_cable_is_not_upsized() -> None:
    base = fx.workspace()
    previous, _ = select_cable_protection(base)
    previous = [
        line.model_copy(
            update={
                "meta": line.meta.model_copy(
                    update={"origin": "engineer", "locked_fields": ["cable.phase_mm2"]}
                )
            }
        )
        if line.owner_id == "C3"
        else line
        for line in previous
    ]
    ws = fx.with_route_length(base, "R-C3", 60.0)
    result = run_sizing(ws, previous=previous)
    c3 = _lines(result)["C3"]
    assert c3.cable.phase_mm2 == 2.5 and c3.iterations == 0
    assert c3.meta.locked_fields == ["cable.phase_mm2"] and c3.meta.origin == "engineer"
    assert not c3.voltage_drop.ok
    issue = next(i for i in result.unresolved if i.entity_id == "C3")
    assert issue.code == ErrorCode.VOLTAGE_DROP_EXCEEDED and issue.severity == "error"
    assert issue.data["locked_fields"] == ["cable.phase_mm2"]


def _with_10ka(items: list[CatalogItem]) -> list[CatalogItem]:
    extra = [
        i.model_copy(
            update={
                "catalog_id": i.catalog_id + "-10KA",
                "specs": {**i.specs, "breaking_capacity_ka": 10},
            }
        )
        for i in items
        if i.category == "protective_device"
    ]
    return items + extra


def test_runner_raises_breaking_capacity() -> None:
    ws = fx.with_supply(fx.workspace(), ik3_ka=10.0)
    ws = fx.with_playbook(ws, catalog=_with_10ka(fx.catalog()))
    result = run_sizing(ws)
    for owner, line in _lines(result).items():
        if owner == "F1":
            continue  # đầu feeder tại điểm đấu nối: Ik 10 kA ≤ 10 kA
        assert line.short_circuit.breaking_ok, owner
        assert line.protection.catalog_id.endswith("-10KA")
        assert line.iterations >= 1
    assert ErrorCode.BREAKING_CAPACITY_INSUFFICIENT not in {i.code for i in result.unresolved}


def test_breaking_capacity_without_catalog_option_is_unresolved() -> None:
    ws = fx.with_supply(fx.workspace(), ik3_ka=10.0)
    result = run_sizing(ws)
    assert ErrorCode.BREAKING_CAPACITY_INSUFFICIENT in _codes(result, "C1")
    assert _lines(result)["C1"].iterations == 0


def test_iteration_limit_from_playbook() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 60.0)
    ws = fx.with_playbook(ws, parameters=fx.parameters(SO_VONG_LAP_TOI_DA=0))
    result = run_sizing(ws)
    assert result.iterations_total == 0
    assert _lines(result)["C3"].cable.phase_mm2 == 2.5
    assert ErrorCode.VOLTAGE_DROP_EXCEEDED in _codes(result, "C3")
    with pytest.raises(PlaybookBlocked):
        run_sizing(fx.with_playbook(ws, parameters=fx.parameters(SO_VONG_LAP_TOI_DA=None)))


def test_affected_only_keeps_other_lines() -> None:
    base = fx.workspace()
    previous = run_sizing(base).lines
    ws: SizingWorkspace = fx.with_route_length(base, "R-C3", 60.0)
    result = run_sizing(ws, mode="affected_only", affected_owner_ids=["C3"], previous=previous)
    lines = _lines(result)
    assert lines["C3"].cable.phase_mm2 == 6.0
    before = {line.owner_id: line for line in previous}
    for owner in ("F1", "C1", "C2"):
        assert lines[owner].cable == before[owner].cable
        assert lines[owner].protection == before[owner].protection


def test_runner_is_deterministic_and_fills_checks() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 60.0)
    a, b = run_sizing(ws), run_sizing(ws)
    assert [line.model_dump() for line in a.lines] == [line.model_dump() for line in b.lines]
    assert all(line.voltage_drop.limit_pct > 0 for line in a.lines)
    assert all(line.short_circuit.ik_max_origin_ka > 0 for line in a.lines)
