"""Layer ``routing`` (docs/architecture.md §6.2, §6.3, §12.6 ``design_apply`` bước 2).

- Mỗi ``RouteSegment`` của tuyến đã có ``LineSizing`` → một ``IfcCableSegment`` (``CABLESEGMENT``),
  ``IfcExtrudedAreaSolid`` profile tròn đường kính ``cable.outer_diameter_mm`` đùn dọc đoạn. Nhiều cáp
  chung một ống/máng: mỗi cáp vẫn là thực thể riêng, đặt lệch nhau theo phương ngang tiết diện
  (cạnh nhau, tâm cụm trùng trục ống/máng).
- Điểm đổi hướng giữa hai đoạn liên tiếp → ``IfcCableFitting(JUNCTION)`` (khối
  ``IfcTriangulatedFaceSet`` cạnh bằng đường kính cáp).
- Mỗi ``ContainmentRun`` → chuỗi ``IfcCableCarrierSegment`` theo ``path`` (ống: ``CONDUITSEGMENT``,
  ``IfcCircleHollowProfileDef`` hoặc ``IfcCircleProfileDef``; máng: ``CABLETRAYSEGMENT`` /
  trunking: ``CABLETRUNKINGSEGMENT``, ``IfcRectangleProfileDef``), kích thước theo
  ``ContainmentSizing`` (tra catalog ở tầng tool). ``IfcCableCarrierFitting`` tại điểm nối: 2 nhánh
  đổi hướng → ``BEND``, 3 → ``TEE``, ≥ 4 → ``CROSS``.
- Mỗi mạch/feeder → ``IfcDistributionCircuit(ELECTRICAL)``, gán CB, cáp, fitting cáp, thiết bị (mạch) hoặc
  tủ phía dưới (feeder) bằng ``IfcRelAssignsToGroup``; ``IfcRelServicesBuildings`` → ``IfcBuilding``;
  các mạch gom vào một ``IfcDistributionSystem(ELECTRICAL)`` (``IfcRelAggregates``).
- Port: mỗi đoạn cáp/fitting cáp có ``in``/``out``; ``IfcRelConnectsPorts`` nối CB (out) → đoạn đầu →
  … → đoạn cuối → thiết bị cuối tuyến (mạch) hoặc CB tổng tủ phía dưới (in, feeder). CB, thiết bị, tủ
  thuộc layer khác → cuống ``EXTERNAL_REF`` cùng GlobalId (merger ánh xạ).

Hàm thuần (không I/O); GlobalId và thứ tự ghi tất định.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from contracts.common import ErrorCode, Issue, Point3, Severity
from contracts.panels import PanelPlanPayload
from contracts.routing import ContainmentRun, Route, RoutingPayload
from contracts.sizing import LineSizing, SizingPayload
from ifc_engine.writers.common import (
    LayerFile,
    body_shape,
    direction,
    external_ref,
    nest_ports,
    point,
    property_set,
)
from ifc_engine.writers.panels import (
    FINAL,
    PORT_IN,
    PORT_OUT,
    board_global_id,
    protective_device_global_id,
    protective_port_global_id,
)

Vec = tuple[float, float, float]
EPS_M = 1e-6  # dung sai hình học so trùng điểm (mét), không phải giá trị kỹ thuật điện
CARRIER_TYPE = {
    "conduit": "CONDUITSEGMENT",
    "tray": "CABLETRAYSEGMENT",
    "trunking": "CABLETRUNKINGSEGMENT",
}


@dataclass(frozen=True)
class CarrierSection:
    """Tiết diện ống/máng (m): ống ``width_m = height_m`` = đường kính ngoài."""

    kind: Literal["conduit", "tray", "trunking"]
    width_m: float
    height_m: float
    inner_diameter_m: float | None = None
    catalog_id: str | None = None
    size_label: str | None = None


@dataclass(frozen=True)
class DeviceRef:
    """Thiết bị đầu cuối ở layer ``devices``: GlobalId, lớp IFC, GlobalId port."""

    global_id: str
    ifc_class: str
    port_global_id: str


@dataclass
class RoutingLayerResult:
    written: list[str]
    circuits: int
    connections: int
    issues: list[Issue]


def _v(p: Point3) -> Vec:
    return (p.x, p.y, p.z)


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Vec, b: Vec, s: float = 1.0) -> Vec:
    return (a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s)


def _norm(a: Vec) -> float:
    return math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec) -> Vec:
    n = _norm(a)
    return (a[0] / n, a[1] / n, a[2] / n)


def _round(a: Vec) -> Vec:
    return (round(a[0], 9) + 0.0, round(a[1], 9) + 0.0, round(a[2], 9) + 0.0)


def _key(a: Vec) -> tuple[int, int, int]:
    return (round(a[0] / EPS_M), round(a[1] / EPS_M), round(a[2] / EPS_M))


def _frame(axis: Vec) -> tuple[Vec, Vec]:
    """(X cục bộ, Y cục bộ) vuông góc với trục đùn: đoạn ngang → X thẳng đứng; đứng → X theo trục X."""
    ref: Vec = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)
    x = _unit(
        _sub(ref, (axis[0] * _dot(ref, axis), axis[1] * _dot(ref, axis), axis[2] * _dot(ref, axis)))
    )
    return _round(x), _round(_cross(axis, x))


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class _Writer:
    def __init__(
        self,
        layer: LayerFile,
        project_key: str,
        devices: Mapping[str, DeviceRef],
        carriers: Mapping[str, CarrierSection],
    ):
        self.layer, self.model, self.k = layer, layer.file, 1.0 / layer.scale
        self.project_key, self.devices, self.carriers = project_key, devices, carriers
        self.by_storey: dict[str, list[Any]] = {}
        self.written: list[str] = []
        self.connections = 0
        self.issues: list[Issue] = []

    # --- hình học ------------------------------------------------------------------------------

    def placement(self, origin: Vec, axis: Vec | None = None, ref: Vec | None = None) -> Any:
        m, k = self.model, self.k
        return m.create_entity(
            "IfcLocalPlacement",
            PlacementRelTo=None,
            RelativePlacement=m.create_entity(
                "IfcAxis2Placement3D",
                Location=point(m, _round((origin[0] * k, origin[1] * k, origin[2] * k))),
                Axis=None if axis is None else direction(m, axis),
                RefDirection=None if ref is None else direction(m, ref),
            ),
        )

    def extrusion(self, profile: Any, length_m: float) -> Any:
        m = self.model
        solid = m.create_entity(
            "IfcExtrudedAreaSolid",
            SweptArea=profile,
            Position=m.create_entity("IfcAxis2Placement3D", Location=point(m, (0.0, 0.0, 0.0))),
            ExtrudedDirection=direction(m, (0.0, 0.0, 1.0)),
            Depth=round(length_m * self.k, 9),
        )
        return body_shape(self.layer, [solid], "SweptSolid")

    def circle(self, diameter_m: float, inner_m: float | None = None) -> Any:
        m, k = self.model, self.k
        position = m.create_entity("IfcAxis2Placement2D", Location=point(m, (0.0, 0.0)))
        if inner_m is not None and 0 < inner_m < diameter_m:
            return m.create_entity(
                "IfcCircleHollowProfileDef",
                ProfileType="AREA",
                Position=position,
                Radius=round(diameter_m * k / 2, 9),
                WallThickness=round((diameter_m - inner_m) * k / 2, 9),
            )
        return m.create_entity(
            "IfcCircleProfileDef",
            ProfileType="AREA",
            Position=position,
            Radius=round(diameter_m * k / 2, 9),
        )

    def rectangle(self, x_m: float, y_m: float) -> Any:
        m, k = self.model, self.k
        return m.create_entity(
            "IfcRectangleProfileDef",
            ProfileType="AREA",
            Position=m.create_entity("IfcAxis2Placement2D", Location=point(m, (0.0, 0.0))),
            XDim=round(x_m * k, 9),
            YDim=round(y_m * k, 9),
        )

    def cube(self, side_m: float) -> Any:
        """Khối lập phương tâm tại gốc: ``IfcTriangulatedFaceSet`` (fitting, §6.3)."""
        h = round(side_m * self.k / 2, 9)
        coords = [
            (sx * h, sy * h, sz * h)
            for sz in (-1.0, 1.0)
            for sy in (-1.0, 1.0)
            for sx in (-1.0, 1.0)
        ]
        faces = [
            (1, 3, 4), (1, 4, 2), (5, 6, 8), (5, 8, 7),  # đáy, đỉnh
            (1, 2, 6), (1, 6, 5), (3, 7, 8), (3, 8, 4),  # y−, y+
            (1, 5, 7), (1, 7, 3), (2, 4, 8), (2, 8, 6),  # x−, x+
        ]  # fmt: skip
        m = self.model
        mesh = m.create_entity(
            "IfcTriangulatedFaceSet",
            Coordinates=m.create_entity("IfcCartesianPointList3D", CoordList=coords),
            Closed=True,
            CoordIndex=faces,
        )
        return body_shape(self.layer, [mesh], "Tessellation")

    def contain(self, storey_id: str, element: Any) -> None:
        if storey_id not in self.layer.storeys:
            raise ValueError(f"Tầng {storey_id} không có trong base")
        self.by_storey.setdefault(storey_id, []).append(element)
        self.written.append(element.GlobalId)

    def connect(self, relating: Any, related: Any, *parts: str) -> None:
        self.model.create_entity(
            "IfcRelConnectsPorts",
            GlobalId=self.layer.gid("connects", *parts),
            RelatingPort=relating,
            RelatedPort=related,
        )
        self.connections += 1

    # --- cáp -----------------------------------------------------------------------------------

    def cable_route(
        self, route: Route, line: LineSizing, offsets: Mapping[tuple[str, str], float]
    ) -> tuple[list[Any], Any | None, Any | None]:
        """Đoạn cáp + junction của một tuyến; trả (phần tử, port vào đầu tuyến, port ra cuối tuyến)."""
        m, layer = self.model, self.layer
        diameter = line.cable.outer_diameter_mm / 1000
        elements: list[Any] = []
        first_in = last_out = None
        previous: tuple[Vec, Vec, Any] | None = None  # (điểm cuối gốc, hướng, port out)
        for seg in route.segments:
            start, end = _v(seg.start), _v(seg.end)
            length = _norm(_sub(end, start))
            if length <= EPS_M:
                continue
            axis = _round(_unit(_sub(end, start)))
            x, y = _frame(axis)
            shift = offsets.get((seg.containment_id or "", route.route_id), 0.0)
            origin = _add(start, y, shift)
            placement = self.placement(origin, axis, x)
            key = f"cable:{route.route_id}:{seg.segment_id}"
            element = m.create_entity(
                "IfcCableSegment",
                GlobalId=layer.gid(key, "element"),
                Name=f"{line.cable.designation} {route.owner_id}",
                ObjectType=line.cable.designation,
                ObjectPlacement=placement,
                Representation=self.extrusion(self.circle(diameter), length),
                PredefinedType="CABLESEGMENT",
            )
            port_in, port_out = nest_ports(
                layer, element, key, [(PORT_IN, "SINK"), (PORT_OUT, "SOURCE")], placement
            )
            if seg.space_id:
                property_set(layer, element, "Pset_MVP_Link", {"SpaceGlobalId": seg.space_id})
            property_set(
                layer,
                element,
                "Pset_MVP_Design",
                {
                    "OwnerType": route.owner_type,
                    "OwnerId": route.owner_id,
                    "RouteId": route.route_id,
                    "SegmentId": seg.segment_id,
                    "Zone": seg.zone,
                    "ContainmentId": seg.containment_id,
                    "SizingId": line.sizing_id,
                    "CableCatalogId": line.cable.catalog_id,
                    "Designation": line.cable.designation,
                    "Cores": line.cable.cores,
                    "PhaseMm2": line.cable.phase_mm2,
                    "OuterDiameterMm": line.cable.outer_diameter_mm,
                    "IbA": line.ib_a,
                    "InA": line.protection.in_a,
                    "IzA": line.overload.iz_a,
                    "VoltageDropTotalPct": line.voltage_drop.du_total_pct,
                    "LengthM": round(length, 6),
                    "Status": FINAL,
                },
            )
            self.contain(seg.storey_id, element)
            elements.append(element)
            if previous is None:
                first_in = port_in
            else:
                prev_end, prev_axis, prev_out = previous
                if _key(prev_end) == _key(start) and _key(prev_axis) != _key(axis):
                    fit_key = f"cable_fitting:{route.route_id}:{seg.segment_id}"
                    fitting = m.create_entity(
                        "IfcCableFitting",
                        GlobalId=layer.gid(fit_key, "element"),
                        Name=f"Junction {route.owner_id}",
                        ObjectPlacement=(fit_placement := self.placement(start)),
                        Representation=self.cube(diameter),
                        PredefinedType="JUNCTION",
                    )
                    f_in, f_out = nest_ports(
                        layer,
                        fitting,
                        fit_key,
                        [(PORT_IN, "SINK"), (PORT_OUT, "SOURCE")],
                        fit_placement,
                    )
                    property_set(
                        layer,
                        fitting,
                        "Pset_MVP_Design",
                        {"OwnerId": route.owner_id, "RouteId": route.route_id, "Status": FINAL},
                    )
                    self.contain(seg.storey_id, fitting)
                    elements.append(fitting)
                    self.connect(prev_out, f_in, fit_key, "in")
                    self.connect(f_out, port_in, fit_key, "out")
                elif _key(prev_end) == _key(start):
                    self.connect(prev_out, port_in, key, "in")
            previous = (end, axis, port_out)
            last_out = port_out
        return elements, first_in, last_out

    # --- ống/máng ------------------------------------------------------------------------------

    def carrier_runs(self, runs: Sequence[ContainmentRun]) -> None:
        m, layer = self.model, self.layer
        incidence: dict[tuple[int, int, int], list[tuple[Vec, Vec, str, float]]] = {}
        sized = [
            r
            for r in sorted(runs, key=lambda r: r.containment_id)
            if r.containment_id in self.carriers
        ]
        segments: list[tuple[Vec, Vec, ContainmentRun, float]] = []
        for run in sized:
            section = self.carriers[run.containment_id]
            points = [_v(p) for p in run.path]
            for i, (a, b) in enumerate(zip(points, points[1:], strict=False)):
                length = _norm(_sub(b, a))
                if length <= EPS_M:
                    continue
                axis = _round(_unit(_sub(b, a)))
                x, _y = _frame(axis)
                key = f"carrier:{run.containment_id}:{i}"
                if section.kind == "conduit":
                    profile = self.circle(section.width_m, section.inner_diameter_m)
                else:
                    profile = self.rectangle(section.height_m, section.width_m)
                element = m.create_entity(
                    "IfcCableCarrierSegment",
                    GlobalId=layer.gid(key, "element"),
                    Name=f"{run.kind} {section.size_label or ''}".strip(),
                    ObjectType=run.kind,
                    ObjectPlacement=self.placement(a, axis, x),
                    Representation=self.extrusion(profile, length),
                    PredefinedType=CARRIER_TYPE[section.kind],
                )
                property_set(
                    layer,
                    element,
                    "Pset_MVP_Design",
                    {
                        "ContainmentId": run.containment_id,
                        "Kind": run.kind,
                        "Install": run.install,
                        "CatalogId": section.catalog_id,
                        "SizeLabel": section.size_label,
                        "LengthM": round(length, 6),
                        "Status": FINAL,
                    },
                )
                self.contain(run.storey_id, element)
                segments.append((a, b, run, max(section.width_m, section.height_m)))
        for a, b, run, size in segments:
            axis = _unit(_sub(b, a))
            incidence.setdefault(_key(a), []).append((a, axis, run.storey_id, size))
            incidence.setdefault(_key(b), []).append(
                (b, (-axis[0], -axis[1], -axis[2]), run.storey_id, size)
            )
        # đoạn đi xuyên qua một đầu mút của run khác (nhánh rẽ giữa đoạn) → thêm 2 nhánh
        for key, arms in list(incidence.items()):
            p = arms[0][0]
            for a, b, run, size in segments:
                if _key(a) == key or _key(b) == key or not _between(p, a, b):
                    continue
                axis = _unit(_sub(b, a))
                arms += [
                    (p, axis, run.storey_id, size),
                    (p, (-axis[0], -axis[1], -axis[2]), run.storey_id, size),
                ]
        for key in sorted(incidence):
            arms = incidence[key]
            directions = {_key(_round(a[1])) for a in arms}
            if len(arms) >= 4:
                kind = "CROSS"
            elif len(arms) == 3:
                kind = "TEE"
            elif len(arms) == 2 and len(directions) == 2 and not _opposite(arms[0][1], arms[1][1]):
                kind = "BEND"
            else:
                continue
            p, storey_id = arms[0][0], arms[0][2]
            fit_key = "carrier_fitting:" + ":".join(f"{v:.6f}" for v in _round(p))
            fitting = m.create_entity(
                "IfcCableCarrierFitting",
                GlobalId=layer.gid(fit_key, "element"),
                Name=kind.lower(),
                ObjectPlacement=self.placement(p),
                Representation=self.cube(max(a[3] for a in arms)),
                PredefinedType=kind,
            )
            property_set(
                layer, fitting, "Pset_MVP_Design", {"Branches": len(arms), "Status": FINAL}
            )
            self.contain(storey_id, fitting)

    def finish(self) -> None:
        for storey_id, elements in sorted(self.by_storey.items()):
            self.model.create_entity(
                "IfcRelContainedInSpatialStructure",
                GlobalId=self.layer.gid(storey_id, "contained"),
                RelatedElements=elements,
                RelatingStructure=self.layer.storeys[storey_id],
            )


def _between(p: Vec, a: Vec, b: Vec) -> bool:
    ab, ap = _sub(b, a), _sub(p, a)
    length = _norm(ab)
    if length <= EPS_M or _norm(_cross(ab, ap)) / length > EPS_M:
        return False
    t = _dot(ap, ab) / (length * length)
    return EPS_M < t * length < length - EPS_M


def _opposite(a: Vec, b: Vec) -> bool:
    return _dot(a, b) < -1 + 1e-9


def _offsets(
    routing: RoutingPayload, lines: Mapping[str, LineSizing]
) -> dict[tuple[str, str], float]:
    """Lệch tâm (m) của mỗi cáp trong ống/máng chung: xếp cạnh nhau theo ``route_id``, cụm cân giữa."""
    members: dict[str, set[str]] = {}
    for route in routing.routes:
        if route.route_id not in lines:
            continue
        for seg in route.segments:
            if seg.containment_id:
                members.setdefault(seg.containment_id, set()).add(route.route_id)
    offsets: dict[tuple[str, str], float] = {}
    for cid, route_ids in members.items():
        ordered = sorted(route_ids)
        widths = [lines[r].cable.outer_diameter_mm / 1000 for r in ordered]
        left = -sum(widths) / 2
        for rid, w in zip(ordered, widths, strict=True):
            offsets[(cid, rid)] = round(left + w / 2, 9) + 0.0
            left += w
    return offsets


def write_routing(
    layer: LayerFile,
    *,
    project_key: str,
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    sizing: SizingPayload,
    devices: Mapping[str, DeviceRef],
    carriers: Mapping[str, CarrierSection],
) -> RoutingLayerResult:
    """Ghi cáp, ống/máng, mạch và quan hệ port vào ``layer`` (§12.6 bước 2).

    Tuyến không có ``LineSizing`` → bỏ qua kèm cảnh báo ``NO_ROUTE``; ống/máng không có tiết diện
    (``carriers``) → bỏ qua kèm cảnh báo ``PLAYBOOK_MISSING_DATA``."""
    w = _Writer(layer, project_key, devices, carriers)
    m = layer.file
    lines = {line.route_id: line for line in sizing.lines}
    circuits = {c.circuit_id: c for c in panels.circuits}
    feeders = {f.feeder_id: f for f in panels.feeders}
    offsets = _offsets(routing, lines)
    building = m.by_type("IfcBuilding")[0]
    groups: list[Any] = []
    for route in sorted(routing.routes, key=lambda r: (r.owner_type, r.owner_id, r.route_id)):
        line = lines.get(route.route_id)
        if line is None:
            w.issues.append(
                Issue(
                    code=ErrorCode.NO_ROUTE,
                    severity=Severity.WARNING,
                    message="Tuyến không có kết quả sizing, không ghi cáp vào layer_routing",
                    entity_type="route",
                    entity_id=route.route_id,
                )
            )
            continue
        elements, first_in, last_out = w.cable_route(route, line, offsets)
        owner_key = f"{route.owner_type}:{route.owner_id}"
        members = list(elements)
        if route.owner_type == "circuit":
            circuit = circuits.get(route.owner_id)
            name = circuit.name if circuit else route.owner_id
            cb_role, end_device = "circuit", route.stops[-1] if route.stops else None
            downstream_panel = None
        else:
            feeder = feeders.get(route.owner_id)
            name = feeder.name if feeder else route.owner_id
            cb_role, end_device, circuit = "feeder", None, None
            downstream_panel = feeder.downstream_panel_id if feeder else None
        cb = external_ref(
            layer,
            "IfcProtectiveDevice",
            protective_device_global_id(project_key, cb_role, route.owner_id),
        )
        members.insert(0, cb)
        if first_in is not None:
            cb_out = external_ref(
                layer,
                "IfcDistributionPort",
                protective_port_global_id(project_key, cb_role, route.owner_id, PORT_OUT),
            )
            w.connect(cb_out, first_in, owner_key, "origin")
        if circuit is not None:
            for device_id in circuit.device_ids:
                ref = devices.get(device_id)
                if ref is not None:
                    members.append(external_ref(layer, ref.ifc_class, ref.global_id))
            ref = devices.get(end_device) if end_device else None
            if ref is not None and last_out is not None:
                port = external_ref(layer, "IfcDistributionPort", ref.port_global_id)
                w.connect(last_out, port, owner_key, "end")
        if downstream_panel is not None:
            members.append(
                external_ref(
                    layer,
                    "IfcElectricDistributionBoard",
                    board_global_id(project_key, downstream_panel),
                )
            )
            if last_out is not None:
                main_in = external_ref(
                    layer,
                    "IfcDistributionPort",
                    protective_port_global_id(project_key, "main", downstream_panel, PORT_IN),
                )
                w.connect(last_out, main_in, owner_key, "end")
        group = m.create_entity(
            "IfcDistributionCircuit",
            GlobalId=layer.gid(owner_key, "circuit"),
            Name=name,
            ObjectType=route.owner_type,
            PredefinedType="ELECTRICAL",
        )
        property_set(
            layer,
            group,
            "Pset_MVP_Design",
            {
                "OwnerType": route.owner_type,
                "OwnerId": route.owner_id,
                "RouteId": route.route_id,
                "SizingId": line.sizing_id,
                "IbA": line.ib_a,
                "InA": line.protection.in_a,
                "VoltageDropTotalPct": line.voltage_drop.du_total_pct,
                "LengthM": line.length_m,
                "Status": FINAL,
            },
        )
        m.create_entity(
            "IfcRelAssignsToGroup",
            GlobalId=layer.gid(owner_key, "assigns"),
            RelatedObjects=members,
            RelatingGroup=group,
        )
        m.create_entity(
            "IfcRelServicesBuildings",
            GlobalId=layer.gid(owner_key, "services"),
            RelatingSystem=group,
            RelatedBuildings=[building],
        )
        groups.append(group)
    missing = sorted(
        c.containment_id for c in routing.containments if c.containment_id not in carriers
    )
    for cid in missing:
        w.issues.append(
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity=Severity.WARNING,
                message="Ống/máng không có kích thước (ContainmentSizing/catalog), không ghi vào layer",
                entity_type="containment",
                entity_id=cid,
            )
        )
    w.carrier_runs(routing.containments)
    if groups:
        system = m.create_entity(
            "IfcDistributionSystem",
            GlobalId=layer.gid("system", "electrical"),
            Name="Hệ thống điện",
            PredefinedType="ELECTRICAL",
        )
        m.create_entity(
            "IfcRelAggregates",
            GlobalId=layer.gid("system", "aggregates"),
            RelatingObject=system,
            RelatedObjects=groups,
        )
        m.create_entity(
            "IfcRelServicesBuildings",
            GlobalId=layer.gid("system", "services"),
            RelatingSystem=system,
            RelatedBuildings=[building],
        )
    w.finish()
    return RoutingLayerResult(
        written=w.written, circuits=len(groups), connections=w.connections, issues=w.issues
    )
