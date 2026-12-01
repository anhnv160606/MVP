"""Workspace sizing giả cho unit test F024/F025/F026 (giá trị thử nghiệm, không phải số liệu đã duyệt).

Bố cục: tủ P1; feeder F1 (nguồn → P1) đi trong trunking TR1 ở hộp kỹ thuật; ba mạch nhánh
C1 (chiếu sáng), C2 (ổ cắm, RCBO), C3 (ổ cắm) đi chung máng T1 trên trần dọc trục X:
C1 x∈[0,6], C2 x∈[0,4], C3 x∈[5,6] → C3 chỉ chồng với C1 (2 mạch), C1 chồng C2 và C3 (3 mạch).
"""

from __future__ import annotations

from typing import Any

from contracts.common import EntityMeta, Point3
from contracts.panels import Circuit, Feeder, Panel, PanelPlanPayload, RcdGroup
from contracts.playbook import (
    CatalogItem,
    CircuitRule,
    DesignParameter,
    PlaybookSnapshot,
    SupplyProfile,
)
from contracts.routing import ContainmentRun, Route, RouteSegment, RoutingPayload
from contracts.sizing import SizingWorkspace

HASH = "0" * 64
STOREY = "0" * 21 + "S"
CXM = "Cần xác minh"
LIGHTING = "Chiếu sáng"
SOCKET = "Ổ cắm"


def meta() -> EntityMeta:
    return EntityMeta(origin="rule", inputs_fingerprint=HASH, updated_in_version=1)


def install_methods() -> list[dict[str, Any]]:
    return [
        {
            "ma_phuong_phap": "B1",
            "vung_ap_dung": ["wall_chase", "panel_entry", "device_entry"],
            "kieu_ong_mang": ["conduit"],
            "kieu_lap": ["embedded_wall", "embedded_ceiling"],
        },
        {
            "ma_phuong_phap": "B2",
            "vung_ap_dung": ["shaft"],
            "kieu_ong_mang": ["trunking"],
            "kieu_lap": ["in_shaft"],
        },
        {
            "ma_phuong_phap": "E",
            "vung_ap_dung": ["ceiling"],
            "kieu_ong_mang": ["tray"],
            "kieu_lap": ["above_ceiling"],
        },
    ]


def ambient_rules() -> list[dict[str, Any]]:
    temps = {"ceiling": 35, "wall_chase": 30, "shaft": 35, "panel_entry": 30, "device_entry": 30}
    return [
        {"vung": z, "cho_phep": True, "he_so_chi_phi": 1.0, "nhiet_do_moi_truong_c": t}
        for z, t in temps.items()
    ]


def temperature_factors() -> list[dict[str, Any]]:
    rows = {"PVC": {30: 1.0, 35: 0.94, 40: 0.87}, "XLPE": {30: 1.0, 35: 0.96, 40: 0.91}}
    return [
        {"cach_dien": ins, "moi_truong": "khong_khi", "nhiet_do_c": t, "he_so": k}
        for ins, by_t in rows.items()
        for t, k in by_t.items()
    ]


def grouping_factors() -> list[dict[str, Any]]:
    rows = {
        ("bo_chung_ong", ("B1", "B2")): {1: 1.0, 2: 0.8, 3: 0.7},
        ("mot_lop_tren_mang", ("E",)): {1: 1.0, 2: 0.88, 3: 0.82},
    }
    return [
        {"kieu_bo_tri": layout, "so_mach": n, "he_so": k, "ma_phuong_phap": list(methods)}
        for (layout, methods), by_n in rows.items()
        for n, k in by_n.items()
    ]


def ampacity() -> list[dict[str, Any]]:
    table = {
        ("PVC", "B1"): {1.5: 17.5, 2.5: 24, 4: 32, 6: 41, 10: 57},
        ("PVC", "B2"): {2.5: 22, 4: 30, 6: 38, 10: 52, 16: 69},
        ("PVC", "E"): {1.5: 22, 2.5: 30, 4: 40, 6: 51, 10: 70},
        ("XLPE", "E"): {1.5: 26, 2.5: 36, 4: 49},
    }
    return [
        {
            "vat_lieu": "Cu",
            "cach_dien": ins,
            "so_loi_mang_tai": 2,
            "ma_phuong_phap": m,
            "tiet_dien_mm2": s,
            "iz_a": iz,
        }
        for (ins, m), by_s in table.items()
        for s, iz in by_s.items()
    ]


def cable(section: float, insulation: str = "PVC") -> CatalogItem:
    code = f"CU-{insulation}-1C-{section:g}".replace(".", "_")
    return CatalogItem(
        catalog_id=code,
        category="cable",
        display_name=f"Cu/{insulation} 1×{section:g} mm²",
        specs={
            "material": "Cu",
            "insulation": insulation,
            "cores": 1,
            "phase_mm2": section,
            "neutral_mm2": None,
            "pe_mm2": None,
            "outer_diameter_mm": 3.0 + section / 4,
            "r20_ohm_km": 18.1 / section,
            "x_ohm_km": None,
            "k_factor": 115,
        },
        manufacturer=None,
        product_code=None,
        verification_status=CXM,
    )


def device(
    kind: str, poles: int, in_a: float, curve: str | None = None, **extra: Any
) -> CatalogItem:
    return CatalogItem(
        catalog_id=f"{kind.upper()}-{poles}P-{in_a:g}A",
        category="protective_device",
        display_name=f"{kind} {poles}P {in_a:g}A",
        specs={
            "kind": kind,
            "in_a": in_a,
            "poles": poles,
            "curve": curve,
            "breaking_capacity_ka": 6,
            "modules": poles,
            "idn_ma": extra.get("idn_ma"),
            "rcd_type": extra.get("rcd_type"),
            "i2_a": extra.get("i2_a"),
            "i2t_a2s": None,
        },
        manufacturer=None,
        product_code=None,
        verification_status=CXM,
    )


def cabinet(
    modules: int, busbar_a: float = 63, mounting: str = "surface", phases: int = 1, **extra: Any
) -> CatalogItem:
    return CatalogItem(
        catalog_id=f"TU-{phases}P-{modules}M-{mounting[:3].upper()}-{busbar_a:g}A",
        category="cabinet",
        display_name=f"Tủ {modules} module",
        specs={
            "roles": extra.get("roles", ["main", "storey"]),
            "phases": phases,
            "modules": modules,
            "busbar_a": busbar_a,
            "mounting": mounting,
            "width_mm": extra.get("width_mm", 18 * modules + 60),
            "height_mm": 300,
            "depth_mm": 90,
        },
        manufacturer=None,
        product_code=None,
        verification_status=CXM,
    )


def conduit(
    outer: float, inner: float, installs: tuple[str, ...] = ("embedded_wall",)
) -> CatalogItem:
    return CatalogItem(
        catalog_id=f"ONG-D{outer:g}",
        category="conduit",
        display_name=f"ONG-D{outer:g}",
        specs={
            "type": "PVC cứng",
            "outer_diameter_mm": outer,
            "inner_diameter_mm": inner,
            "install_kinds": list(installs),
        },
        manufacturer=None,
        product_code=None,
        verification_status=CXM,
    )


def tray(
    kind: str, width: float, height: float, usable: float, installs: tuple[str, ...]
) -> CatalogItem:
    return CatalogItem(
        catalog_id=f"MANG-{kind}-{width:g}x{height:g}",
        category="tray",
        display_name=f"{kind} {width:g}x{height:g}",
        specs={
            "kind": kind,
            "width_mm": width,
            "height_mm": height,
            "usable_area_mm2": usable,
            "install_kinds": list(installs),
        },
        manufacturer=None,
        product_code=None,
        verification_status=CXM,
    )


def catalog() -> list[CatalogItem]:
    items = [cable(s) for s in (1.5, 2.5, 4, 6, 10, 16)] + [cable(2.5, "XLPE")]
    items += [device("mcb", 1, i) for i in (6, 10, 16, 20, 25, 32, 40, 50, 63)]
    items += [device("rcbo", 2, i, idn_ma=30, rcd_type="A") for i in (16, 20, 25)]
    items += [device("rccb", 2, i, idn_ma=30, rcd_type="A") for i in (25, 40, 63)]
    items += [cabinet(m) for m in (4, 5, 6, 8, 12)]
    items += [conduit(16, 12), conduit(20, 16), conduit(25, 21)]
    items += [
        tray("tray", 60, 40, 2000, ("above_ceiling",)),
        tray("tray", 100, 50, 4000, ("above_ceiling",)),
    ]
    items += [tray("trunking", 40, 40, 1200, ("in_shaft",))]
    return items


def circuit_rule(
    group: str, kind: str, min_phase: float, min_in: float | None, curve: str
) -> CircuitRule:
    return CircuitRule(
        circuit_group=group,
        kind=kind,
        dedicated=False,
        max_points=None,
        max_p_w=None,  # type: ignore[arg-type]
        demand_factor=1.0,
        default_power_factor=0.9,
        min_phase_mm2=min_phase,
        min_in_a=min_in,
        default_curve=curve,
        allowed_curves=[curve],
        voltage_drop_limit_pct=None,  # type: ignore[arg-type,list-item]
        mixable_with=[],
        verification_status=CXM,
    )


PARAMETERS: dict[str, float] = {
    "LAMBDA_MAC_DINH_OHM_M": 0.00008,
    "SUT_AP_MAX_CHIEU_SANG_PCT": 3,
    "SUT_AP_MAX_KHAC_PCT": 5,
    "SUT_AP_PHAN_BO_TRUC_PCT": 1.5,
    "RHO_CU_LAM_VIEC_OHM_MM2_M": 0.0225,
    "RHO_CU_20_OHM_MM2_M": 0.0178,
    "RHO_AL_LAM_VIEC_OHM_MM2_M": 0.036,
    "RHO_AL_20_OHM_MM2_M": 0.0287,
    "HE_SO_C_MAX": 1.05,
    "HE_SO_C_MIN": 0.95,
    "HE_SO_RHO_NGAN_MACH": 1.5,
    "HE_SO_CAT_TUC_THOI_B": 5,
    "HE_SO_CAT_TUC_THOI_C": 10,
    "HE_SO_CAT_TUC_THOI_D": 20,
    "TIET_DIEN_TOI_DA_MACH_NHANH_MM2": 10,
    "TIET_DIEN_TOI_DA_FEEDER_MM2": 35,
    "SO_VONG_LAP_TOI_DA": 10,
    "TI_LE_CHON_LOC": 1.6,
    "DU_PHONG_MO_DUN_PCT": 20,
    "HE_SO_DONG_THOI_NHOM_RCD": 0.7,
    "HE_SO_LAP_DAY_ONG_PCT": 40,
    "HE_SO_LAP_DAY_MANG_PCT": 50,
    "HE_SO_DUONG_KINH_ONG": 1.5,
}


def parameter(code: str, value: float) -> DesignParameter:
    return DesignParameter(
        code=code,
        group="test",
        value_num=value,
        value_text=None,
        unit=None,
        description="test",
        standard_ref=None,
        verification_status=CXM,
    )


def parameters(**overrides: float | None) -> dict[str, DesignParameter]:
    values: dict[str, float | None] = {**PARAMETERS, **overrides}
    return {code: parameter(code, v) for code, v in values.items() if v is not None}


def supply(**overrides: Any) -> SupplyProfile:
    data: dict[str, Any] = {
        "supply_profile_id": "SP1",
        "name": "Nguồn test 1 pha",
        "phases": 1,
        "u0_v": 230.0,
        "un_v": 230.0,
        "frequency_hz": 50.0,
        "earthing_system": "TN-C-S",
        "ik3_ka": 6.0,
        "verification_status": CXM,
    }
    data.update(overrides)
    return SupplyProfile(**data)


def snapshot(**overrides: Any) -> PlaybookSnapshot:
    data: dict[str, Any] = {
        "playbook_revision": "a" * 64,
        "created_at": "2026-12-02T00:00:00Z",
        "supply_profiles": [supply()],
        "parameters": parameters(),
        "load_classes": [],
        "terminal_classes": [],
        "object_rules": [],
        "room_rules": [],
        "circuit_rules": [
            circuit_rule(LIGHTING, "lighting", 1.5, None, "B"),
            circuit_rule(SOCKET, "socket", 2.5, 16, "C"),
        ],
        "rcd_rules": [],
        "panel_location_rules": [],
        "panel_envelopes": [],
        "install_methods": install_methods(),
        "ampacity": ampacity(),
        "temperature_factors": temperature_factors(),
        "grouping_factors": grouping_factors(),
        "routing_rules": ambient_rules(),
        "catalog": catalog(),
    }
    data.update(overrides)
    return PlaybookSnapshot(**data)


def p(x: float, y: float, z: float) -> Point3:
    return Point3(x=x, y=y, z=z)


def seg(sid: str, a: Point3, b: Point3, zone: str, containment: str | None) -> RouteSegment:
    length = abs(b.x - a.x) + abs(b.y - a.y) + abs(b.z - a.z)
    return RouteSegment(
        segment_id=sid,
        start=a,
        end=b,
        zone=zone,
        storey_id=STOREY,  # type: ignore[arg-type]
        space_id=None,
        host_ids=[],
        containment_id=containment,
        length_m=length,
    )


def route(rid: str, owner_type: str, owner_id: str, segments: list[RouteSegment]) -> Route:
    length = sum(s.length_m for s in segments)
    return Route(
        route_id=rid,
        owner_type=owner_type,
        owner_id=owner_id,
        from_panel_id="P1",  # type: ignore[arg-type]
        stops=[],
        segments=segments,
        length_geometric_m=length,
        length_allowance_m=0.8,
        length_total_m=length + 0.8,
        meta=meta(),
    )


def containment(cid: str, kind: str, install: str, route_ids: list[str]) -> ContainmentRun:
    return ContainmentRun(
        containment_id=cid,
        kind=kind,
        install=install,  # type: ignore[arg-type]
        path=[p(0, 0, 0), p(1, 0, 0)],
        storey_id=STOREY,
        route_ids=route_ids,
        meta=meta(),
    )


def routing() -> RoutingPayload:
    top = 2.8
    routes = [
        route("R-F1", "feeder", "F1", [seg("F1-s", p(0, 1, 0), p(0, 1, 3), "shaft", "TR1")]),
        route(
            "R-C1",
            "circuit",
            "C1",
            [
                seg("C1-a", p(0, 0, 1.5), p(0, 0, top), "panel_entry", "K1"),
                seg("C1-b", p(0, 0, top), p(6, 0, top), "ceiling", "T1"),
                seg("C1-c", p(6, 0, top), p(6, 0, 1.2), "wall_chase", "K1"),
            ],
        ),
        route(
            "R-C2",
            "circuit",
            "C2",
            [
                seg("C2-a", p(0, 0, 1.5), p(0, 0, top), "panel_entry", "K2"),
                seg("C2-b", p(0, 0, top), p(4, 0, top), "ceiling", "T1"),
                seg("C2-c", p(4, 0, top), p(4, 0, 0.4), "wall_chase", "K2"),
            ],
        ),
        route(
            "R-C3",
            "circuit",
            "C3",
            [
                seg("C3-b", p(5, 0, top), p(6, 0, top), "ceiling", "T1"),
                seg("C3-c", p(5, 0, top), p(5, 0, 0.4), "wall_chase", "K3"),
            ],
        ),
    ]
    containments = [
        containment("TR1", "trunking", "in_shaft", ["R-F1"]),
        containment("T1", "tray", "above_ceiling", ["R-C1", "R-C2", "R-C3"]),
        containment("K1", "conduit", "embedded_wall", ["R-C1"]),
        containment("K2", "conduit", "embedded_wall", ["R-C2"]),
        containment("K3", "conduit", "embedded_wall", ["R-C3"]),
    ]
    return RoutingPayload(
        routing_graph_revision="b" * 64, risers=[], routes=routes, containments=containments
    )


def circuit(cid: str, group: str, kind: str, ib: float | None, rcd: str | None = None) -> Circuit:
    return Circuit(
        circuit_id=cid,
        panel_id="P1",
        name=cid,
        number=int(cid[1:]),
        kind=kind,  # type: ignore[arg-type]
        circuit_group=group,
        device_ids=["D"],
        phases=["L1"],
        p_installed_w=1000,
        demand_factor=1.0,
        p_demand_w=1000,
        power_factor=0.9,
        ib_a=ib,
        rcd_group_id=rcd,
        dedicated=False,
        meta=meta(),
    )


def panels(circuits: list[Circuit] | None = None, feeder_ib: float | None = 32) -> PanelPlanPayload:
    panel = Panel(
        panel_id="P1",
        name="TĐ-T1",
        role="main",
        storey_id=STOREY,
        served_storey_ids=[STOREY],
        phases=["L1"],
        envelope_m={"width_m": 0.3, "height_m": 0.4, "depth_m": 0.1},  # type: ignore[arg-type]
        location=None,
        meta=meta(),
    )
    feeder = Feeder(
        feeder_id="F1",
        name="F1",
        upstream_panel_id=None,
        downstream_panel_id="P1",
        phases=["L1"],
        p_installed_w=7000,
        simultaneity_factor=1.0,
        p_demand_w=7000,
        power_factor=0.9,
        ib_a=feeder_ib,
        meta=meta(),
    )
    rcd = RcdGroup(
        rcd_group_id="G1",
        panel_id="P1",
        name="RCD1",
        circuit_ids=["C2"],
        implementation="per_circuit_rcbo",
        required_idn_ma=30,
        required_type="A",
        reason="test",
        rule_ids=[],
        meta=meta(),
    )
    if circuits is None:
        circuits = [
            circuit("C1", LIGHTING, "lighting", 5.0),
            circuit("C2", SOCKET, "socket", 14.0, "G1"),
            circuit("C3", SOCKET, "socket", 18.0),
        ]
    return PanelPlanPayload(
        context_id="ctx",
        topology_mode="centralized",
        supply_profile_id="SP1",
        panels=[panel],
        feeders=[feeder],
        circuits=circuits,
        rcd_groups=[rcd],
        phase_loads=[],
    )


def workspace(
    *, snapshot_overrides: dict[str, Any] | None = None, **kwargs: Any
) -> SizingWorkspace:
    return SizingWorkspace(
        project_id="proj",
        panels=panels(**kwargs),
        routing=routing(),
        playbook=snapshot(**(snapshot_overrides or {})),
    )


def with_route_length(ws: SizingWorkspace, route_id: str, length_m: float) -> SizingWorkspace:
    """Đổi chiều dài tính toán của một route (giữ hình học) để thử sụt áp/ngắn mạch."""
    routes = [
        r.model_copy(update={"length_total_m": length_m}) if r.route_id == route_id else r
        for r in ws.routing.routes
    ]
    return ws.model_copy(update={"routing": ws.routing.model_copy(update={"routes": routes})})


def with_supply(ws: SizingWorkspace, **overrides: Any) -> SizingWorkspace:
    playbook = ws.playbook.model_copy(update={"supply_profiles": [supply(**overrides)]})
    return ws.model_copy(update={"playbook": playbook})


def with_playbook(ws: SizingWorkspace, **overrides: Any) -> SizingWorkspace:
    return ws.model_copy(update={"playbook": ws.playbook.model_copy(update=overrides)})


def with_device_specs(items: list[CatalogItem], catalog_id: str, **specs: Any) -> list[CatalogItem]:
    return [
        i.model_copy(update={"specs": {**i.specs, **specs}}) if i.catalog_id == catalog_id else i
        for i in items
    ]
