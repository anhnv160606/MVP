"""``cable_schedule.csv`` (docs/architecture.md §15.3): một dòng cho mỗi ``LineSizing``.

Thứ tự: feeder trước, rồi mạch nhánh theo (tên tủ, số mạch). ``verification_status`` = ``verified``
khi cáp và thiết bị bảo vệ của tuyến đều là mục catalog "Đã phê duyệt", ngược lại ``unverified``.
"""

from __future__ import annotations

from collections.abc import Mapping

from contracts.panels import Circuit, Feeder, PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.playbook import APPROVED_STATUS, PlaybookSnapshot
from contracts.routing import Route, RoutingPayload
from contracts.sizing import LineSizing, ProtectionSpec, SizingPayload
from exports.csv_format import fmt, write_csv

CABLE_SCHEDULE_COLUMNS: tuple[str, ...] = (
    "line_id",
    "owner_type",
    "owner_id",
    "panel_name",
    "circuit_no",
    "circuit_name",
    "from",
    "to",
    "phases",
    "p_demand_kw",
    "power_factor",
    "ib_a",
    "protection",
    "in_a",
    "cable_designation",
    "material",
    "insulation",
    "cores",
    "phase_mm2",
    "neutral_mm2",
    "pe_mm2",
    "install_method",
    "k_temperature",
    "k_grouping",
    "iz_a",
    "length_m",
    "du_own_pct",
    "du_total_pct",
    "du_limit_pct",
    "ik_max_ka",
    "ik_min_ka",
    "containment_ids",
    "checks_ok",
    "verification_status",
)
SUPPLY_POINT = "Điểm đấu nối nguồn"


def protection_label(spec: ProtectionSpec) -> str:
    """Ví dụ ``MCB 1P C16 6kA``, ``RCBO 2P C16 30mA A 6kA``, ``RCCB 2P 40A 30mA A``."""
    parts = [spec.kind.upper(), f"{spec.poles}P"]
    parts.append(f"{spec.curve}{fmt(spec.in_a)}" if spec.curve else f"{fmt(spec.in_a)}A")
    if spec.idn_ma is not None:
        parts.append(f"{spec.idn_ma}mA")
    if spec.rcd_type is not None:
        parts.append(spec.rcd_type)
    if spec.breaking_capacity_ka is not None:
        parts.append(f"{fmt(spec.breaking_capacity_ka)}kA")
    return " ".join(parts)


def checks_ok(line: LineSizing) -> bool:
    sc = line.short_circuit
    return (
        line.overload.ok
        and line.voltage_drop.ok
        and sc.breaking_ok
        and sc.disconnection_ok
        and sc.thermal_ok is not False
    )


def line_verification(line: LineSizing, status: Mapping[tuple[str, str], str]) -> str:
    used = [("cable", line.cable.catalog_id), ("protective_device", line.protection.catalog_id)]
    return "verified" if all(status.get(k) == APPROVED_STATUS for k in used) else "unverified"


def containment_ids(route: Route | None) -> str:
    if route is None:
        return ""
    ordered: list[str] = []
    for seg in route.segments:
        if seg.containment_id and seg.containment_id not in ordered:
            ordered.append(seg.containment_id)
    return ";".join(ordered)


def cable_schedule_rows(
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    sizing: SizingPayload,
    placement: PlacementPayload,
    snapshot: PlaybookSnapshot,
) -> list[dict[str, object]]:
    panel_names = {p.panel_id: p.name for p in panels.panels}
    circuits: Mapping[str, Circuit] = {c.circuit_id: c for c in panels.circuits}
    feeders: Mapping[str, Feeder] = {f.feeder_id: f for f in panels.feeders}
    routes = {r.route_id: r for r in routing.routes}
    device_names = {d.device_id: d.proposed_id or d.device_id for d in placement.devices}
    status: dict[tuple[str, str], str] = {
        (i.category, i.catalog_id): i.verification_status for i in snapshot.catalog
    }
    rows: list[tuple[tuple[bool, str, int, str, str], dict[str, object]]] = []
    for line in sizing.lines:
        route = routes.get(line.route_id)
        circuit = circuits.get(line.owner_id) if line.owner_type == "circuit" else None
        feeder = feeders.get(line.owner_id) if line.owner_type == "feeder" else None
        number: int | None = None
        if circuit is not None:
            panel_name = panel_names.get(circuit.panel_id, circuit.panel_id)
            source, number, name = panel_name, circuit.number, circuit.name
            last = route.stops[-1] if route is not None and route.stops else None
            target = device_names.get(last, last) if last else ""
            p_demand_w, power_factor = circuit.p_demand_w, circuit.power_factor
        elif feeder is not None:
            up = feeder.upstream_panel_id
            panel_name = panel_names.get(up, up) if up else ""
            source, name = panel_name or SUPPLY_POINT, feeder.name
            target = panel_names.get(feeder.downstream_panel_id, feeder.downstream_panel_id)
            p_demand_w, power_factor = feeder.p_demand_w, feeder.power_factor
        else:  # tuyến không có trong bản panels đã ghim — vẫn xuất số liệu sizing
            panel_name, source, name, target = "", "", line.owner_id, ""
            p_demand_w, power_factor = None, None
        cable = line.cable
        row: dict[str, object] = {
            "line_id": line.sizing_id,
            "owner_type": line.owner_type,
            "owner_id": line.owner_id,
            "panel_name": panel_name,
            "circuit_no": number,
            "circuit_name": name,
            "from": source,
            "to": target,
            "phases": ";".join(line.phases),
            "p_demand_kw": None if p_demand_w is None else p_demand_w / 1000,
            "power_factor": power_factor,
            "ib_a": line.ib_a,
            "protection": protection_label(line.protection),
            "in_a": line.protection.in_a,
            "cable_designation": cable.designation,
            "material": cable.material,
            "insulation": cable.insulation,
            "cores": cable.cores,
            "phase_mm2": cable.phase_mm2,
            "neutral_mm2": cable.neutral_mm2,
            "pe_mm2": cable.pe_mm2,
            "install_method": line.installation.method,
            "k_temperature": line.installation.k_temperature,
            "k_grouping": line.installation.k_grouping,
            "iz_a": line.overload.iz_a,
            "length_m": line.length_m,
            "du_own_pct": line.voltage_drop.du_own_pct,
            "du_total_pct": line.voltage_drop.du_total_pct,
            "du_limit_pct": line.voltage_drop.limit_pct,
            "ik_max_ka": line.short_circuit.ik_max_origin_ka,
            "ik_min_ka": line.short_circuit.ik_min_end_ka,
            "containment_ids": containment_ids(route),
            "checks_ok": checks_ok(line),
            "verification_status": line_verification(line, status),
        }
        order = (line.owner_type != "feeder", panel_name, number or 0, name, line.sizing_id)
        rows.append((order, row))
    return [row for _, row in sorted(rows, key=lambda item: item[0])]


def build_cable_schedule(
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    sizing: SizingPayload,
    placement: PlacementPayload,
    snapshot: PlaybookSnapshot,
) -> bytes:
    """Nội dung ``cable_schedule.csv`` (UTF-8 BOM), tất định."""
    rows = cable_schedule_rows(panels, routing, sizing, placement, snapshot)
    return write_csv(CABLE_SCHEDULE_COLUMNS, rows)
