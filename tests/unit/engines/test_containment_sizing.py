"""F026 — bước 3.8 ``size_containment()`` (engines/sizing/containment.py, §13.6)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode, Severity
from contracts.sizing import SizingWorkspace
from engines.sizing.containment import conductor_count, size_containment
from engines.sizing.runner import run_sizing
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def _ws_c3(ib: float) -> SizingWorkspace:
    return fx.workspace(
        circuits=[
            fx.circuit("C1", fx.LIGHTING, "lighting", 5.0),
            fx.circuit("C2", fx.SOCKET, "socket", 14.0, "G1"),
            fx.circuit("C3", fx.SOCKET, "socket", ib),
        ]
    )


def _area(d_mm: float, n: int = 3) -> float:
    return math.pi * d_mm**2 / 4 * n


def test_run_sizing_sizes_every_containment() -> None:
    result = run_sizing(fx.workspace())
    sizes = {s.containment_id: s for s in result.containment_sizings}
    assert set(sizes) == {"K1", "K2", "K3", "T1", "TR1"}
    k1 = sizes["K1"]
    # C1: 3 sợi Cu/PVC 1×1,5 (D 3,375 mm) trong ống D16 (d trong 12 mm).
    assert k1.kind == "conduit" and k1.catalog_id == "ONG-D16" and k1.size_label == "D16"
    assert k1.fill_pct == pytest.approx(_area(3.375) / (math.pi * 12**2 / 4) * 100, abs=0.01)
    assert k1.fill_limit_pct == 40
    assert sizes["TR1"].kind == "trunking" and sizes["TR1"].size_label == "40×40"
    assert len(sizes["T1"].cable_sizing_ids) == 3


def test_conduit_grows_when_fill_exceeded() -> None:
    result = run_sizing(_ws_c3(40.0))  # C3 6 mm², D 4,5 mm: 3 sợi = 47,7 mm² > 40 % × 113 mm²
    k3 = next(s for s in result.containment_sizings if s.containment_id == "K3")
    assert k3.catalog_id == "ONG-D20"
    assert k3.fill_pct <= k3.fill_limit_pct


def test_conduit_inner_diameter_ratio_applies() -> None:
    ws = fx.with_playbook(fx.workspace(), parameters=fx.parameters(HE_SO_DUONG_KINH_ONG=4.0))
    sizes = {s.containment_id: s for s in run_sizing(ws).containment_sizings}
    # d_trong ≥ 4 × 3,375 = 13,5 mm → D16 (12 mm) bị loại dù lấp đầy chỉ ~24 %.
    assert sizes["K1"].catalog_id == "ONG-D20"


def test_tray_sized_at_section_with_most_cables() -> None:
    result = run_sizing(_ws_c3(40.0))
    lines = {line.owner_id: line for line in result.lines}
    t1 = next(s for s in result.containment_sizings if s.containment_id == "T1")
    # C1 x∈[0,6], C2 x∈[0,4], C3 x∈[5,6]: không điểm nào có cả ba mạch; nặng nhất là C1 + C3.
    governing = _area(lines["C1"].cable.outer_diameter_mm) + _area(
        lines["C3"].cable.outer_diameter_mm
    )
    assert t1.fill_pct == pytest.approx(governing / 2000 * 100, abs=0.01)
    assert t1.catalog_id == "MANG-tray-60x40" and t1.fill_limit_pct == 50
    assert sorted(t1.cable_sizing_ids) == sorted(lines[c].sizing_id for c in ("C1", "C2", "C3"))


def test_no_size_large_enough_gives_containment_overfill() -> None:
    catalog = [i for i in fx.catalog() if i.catalog_id not in {"ONG-D20", "ONG-D25"}]
    ws = fx.with_playbook(_ws_c3(40.0), catalog=catalog)
    result = run_sizing(ws)
    assert "K3" not in {s.containment_id for s in result.containment_sizings}
    (issue,) = [i for i in result.unresolved if i.code == ErrorCode.CONTAINMENT_OVERFILL]
    assert issue.entity_id == "K3" and issue.severity == Severity.ERROR
    assert issue.data["table"] == "ong_luon_day"
    tool = SizingTools(ws).sizing_size_containment(["K3", "K1"])
    assert tool.status == "partial" and tool.data is not None
    assert [s.containment_id for s in tool.data.sizings] == ["K1"]
    assert [i.code for i in tool.issues] == [ErrorCode.CONTAINMENT_OVERFILL]


def test_tray_overfill() -> None:
    catalog = [i for i in fx.catalog() if i.category != "tray"]
    catalog.append(fx.tray("trunking", 40, 40, 30, ("in_shaft",)))
    catalog.append(fx.tray("tray", 60, 40, 2000, ("above_ceiling",)))
    ws = fx.with_playbook(fx.workspace(), catalog=catalog)
    sizings, issues = size_containment(ws, run_sizing(ws).lines, ["TR1"])
    assert sizings == []
    assert [i.code for i in issues] == [ErrorCode.CONTAINMENT_OVERFILL]


def test_missing_catalog_for_install_kind() -> None:
    catalog = [i for i in fx.catalog() if i.specs.get("kind") != "trunking"]
    ws = fx.with_playbook(fx.workspace(), catalog=catalog)
    sizings, issues = size_containment(ws, run_sizing(ws).lines, ["TR1"])
    assert sizings == []
    assert [(i.code, i.entity_id) for i in issues] == [(ErrorCode.PLAYBOOK_MISSING_DATA, "TR1")]


def test_conductor_count_by_cable_cores() -> None:
    line = run_sizing(fx.workspace()).lines[1]
    assert conductor_count(line) == 3  # 1 pha, cáp một lõi: L + N + PE
    multi = line.model_copy(update={"cable": line.cable.model_copy(update={"cores": 3})})
    assert conductor_count(multi) == 1


def test_unknown_containment_rejected() -> None:
    ws = fx.workspace()
    with pytest.raises(ValueError):
        size_containment(ws, [], ["X9"])


def test_containment_rerun_is_idempotent() -> None:
    ws = fx.workspace()
    assert run_sizing(ws).containment_sizings == run_sizing(ws).containment_sizings
