"""F029 — ``build_boq()`` (``exports/boq.py``): cột §15.4, quy tắc tính, tổng theo tầng, tất định."""

from __future__ import annotations

import csv
import io
import json

import pytest

from contracts.common import ErrorCode
from contracts.playbook import CatalogItem, DesignParameter
from contracts.project import Storey
from exports.boq import BOQ_COLUMNS, LENGTH_ALLOWANCE_PCT, MISSING_CATALOG, build_boq
from exports.csv_format import ExportDataError
from tests.unit.ifc_engine.test_routing_writer import scenario

SPEC_COLUMNS = [
    "item_no",
    "category",
    "catalog_id",
    "description",
    "unit",
    "quantity_total",
    "quantity_by_storey",
    "basis",
    "verification_status",
]


def allowance(pct: float = 5.0) -> DesignParameter:
    return DesignParameter(
        code=LENGTH_ALLOWANCE_PCT,
        group="du_phong",
        value_num=pct,
        value_text=None,
        unit="%",
        description="Dự phòng chiều dài (giá trị test)",
        standard_ref=None,
        verification_status="Cần xác minh",
    )


def fitting(catalog_id: str, **specs) -> CatalogItem:
    return CatalogItem(
        catalog_id=catalog_id,
        category="fitting",
        display_name=catalog_id,
        specs=specs,
        manufacturer=None,
        product_code=None,
        verification_status="Cần xác minh",
    )


def setup(extra_catalog=(), pct: float | None = 5.0):  # noqa: ANN201
    panels, routing, sizing, placement, snapshot = scenario()
    parameters = dict(snapshot.parameters)
    if pct is not None:
        parameters[LENGTH_ALLOWANCE_PCT] = allowance(pct)
    snapshot = snapshot.model_copy(
        update={"parameters": parameters, "catalog": [*snapshot.catalog, *extra_catalog]}
    )
    storey_ids = sorted(
        {p.storey_id for p in panels.panels} | {d.storey_id for d in placement.devices}
    )
    storeys = [
        Storey(storey_id=s, name=f"Tầng {i + 1}", elevation_m=3.0 * i, height_m=3.0)
        for i, s in enumerate(storey_ids)
    ]
    return panels, routing, sizing, placement, snapshot, storeys


def rows_of(content: bytes) -> list[dict[str, str]]:
    assert content.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


def by_key(rows):  # noqa: ANN001, ANN201
    return {(r["category"], r["catalog_id"] or r["description"]): r for r in rows}


def test_columns_and_quantities_follow_spec():
    panels, routing, sizing, placement, snapshot, storeys = setup()
    result = build_boq(panels, routing, sizing, placement, snapshot, storeys)
    rows = rows_of(result.content)
    assert list(BOQ_COLUMNS) == SPEC_COLUMNS
    assert list(rows[0]) == SPEC_COLUMNS
    assert [r["item_no"] for r in rows] == [str(i) for i in range(1, len(rows) + 1)]
    table = by_key(rows)
    routes = {r.route_id: r for r in routing.routes}
    # cáp dây đơn 1 pha: × (L + N + PE) = 3
    c15 = sum(
        routes[x.route_id].length_total_m
        for x in sizing.lines
        if x.cable.catalog_id == "CU-PVC-1C-1_5"
    )
    assert float(table[("cable", "CU-PVC-1C-1_5")]["quantity_total"]) == pytest.approx(
        c15 * 3, abs=1e-3
    )
    assert table[("cable", "CU-PVC-1C-1_5")]["unit"] == "m"
    # ống = Σ path × 1.05 (K1 1.5 m + K2 2.6 m + K3 2.6 m với TOP = 3 m)
    conduit = float(table[("conduit", "ONG-D16")]["quantity_total"])
    assert conduit == pytest.approx(6.1 * 1.05, abs=1e-3)
    # đếm: vỏ tủ, CB tổng + CB feeder (từ điểm đấu nối → tủ dưới), thiết bị
    assert (
        table[("cabinet", sizing.panel_selections[0].cabinet_catalog_id)]["quantity_total"] == "1"
    )
    assert table[("cabinet", sizing.panel_selections[0].cabinet_catalog_id)]["unit"] == "bộ"
    assert table[("protective_device", "MCB-1P-32A")]["quantity_total"] == "2"
    assert table[("device", "outlet")]["verification_status"] == MISSING_CATALOG
    categories = [r["category"] for r in rows]
    assert categories == sorted(
        categories,
        key=[
            "device",
            "cabinet",
            "protective_device",
            "cable",
            "conduit",
            "tray",
            "fitting",
            "accessory",
        ].index,
    )


def test_quantity_by_storey_uses_storey_names():
    panels, routing, sizing, placement, snapshot, storeys = setup()
    rows = rows_of(build_boq(panels, routing, sizing, placement, snapshot, storeys).content)
    cable = by_key(rows)[("cable", "CU-PVC-1C-2_5")]
    data = json.loads(cable["quantity_by_storey"])
    names = {s.name for s in storeys}
    assert set(data) <= names
    assert sum(data.values()) == pytest.approx(float(cable["quantity_total"]), abs=1e-2)


def test_fittings_without_catalog_are_listed_with_warning():
    panels, routing, sizing, placement, snapshot, storeys = setup()
    result = build_boq(panels, routing, sizing, placement, snapshot, storeys)
    fittings = [r for r in rows_of(result.content) if r["category"] == "fitting"]
    assert {r["description"].split(" (")[0]: r["quantity_total"] for r in fittings} == {
        "BEND conduit D16": "1",  # K1 nối đầu T1 vuông góc
        "TEE conduit D16": "2",  # K2, K3 rẽ giữa T1
    }
    assert all(
        r["catalog_id"] == "" and r["verification_status"] == MISSING_CATALOG for r in fittings
    )
    assert {i.code for i in result.issues} == {ErrorCode.PLAYBOOK_MISSING_DATA}
    assert {i.severity for i in result.issues} == {"warning"}


def test_fittings_match_phu_kien_tuyen_and_per_unit_rule():
    items = [
        fitting("CO-D16", applies_to="conduit", kind="Co 90", size_ref="D16", unit="cái"),
        fitting("TE-D16", applies_to="conduit", kind="Tê", size_ref="ONG-D16", unit="cái"),
        fitting(
            "KEP-D16",
            applies_to="conduit",
            kind="Kẹp ống",
            size_ref="ONG-D16",
            unit="cái",
            quantity_per_unit=1.5,
            quantity_rule="1,5 kẹp / m ống",
        ),
    ]
    panels, routing, sizing, placement, snapshot, storeys = setup(items)
    result = build_boq(panels, routing, sizing, placement, snapshot, storeys)
    table = by_key(rows_of(result.content))
    assert table[("fitting", "CO-D16")]["quantity_total"] == "1"
    assert table[("fitting", "TE-D16")]["quantity_total"] == "2"
    clamp = table[("fitting", "KEP-D16")]
    assert clamp["quantity_total"] == "10"  # ceil(1.5 × 6.405)
    assert clamp["basis"] == "1,5 kẹp / m ống"
    assert not result.issues


def test_missing_length_allowance_parameter_blocks_export():
    panels, routing, sizing, placement, snapshot, storeys = setup(pct=None)
    snapshot = snapshot.model_copy(
        update={
            "parameters": {
                k: v for k, v in snapshot.parameters.items() if k != LENGTH_ALLOWANCE_PCT
            }
        }
    )
    with pytest.raises(ExportDataError) as error:
        build_boq(panels, routing, sizing, placement, snapshot, storeys)
    assert error.value.code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert error.value.details["parameter"] == LENGTH_ALLOWANCE_PCT


def test_same_input_same_bytes():
    panels, routing, sizing, placement, snapshot, storeys = setup()
    first = build_boq(panels, routing, sizing, placement, snapshot, storeys).content
    shuffled = routing.model_copy(update={"containments": list(reversed(routing.containments))})
    again = build_boq(panels, shuffled, sizing, placement, snapshot, storeys).content
    assert again == first
