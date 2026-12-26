"""Form sửa tuyến và ống/máng cho kỹ sư (docs/architecture.md §8.3.1, §12.4, M11).

Feeder: chọn trục. Mạch nhánh: thứ tự thiết bị, điểm đi qua, trục nếu mạch qua tầng. Ống/máng: loại. Không thêm/xóa tuyến vì tuyến
sinh ra từ mạch. Form không đọc IFC: chỉ cần draft routing và phương án tủ/thiết bị mà draft ghim.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import DraftOperation
from contracts.editing import EditField, EditOption, EntityForm
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacedDevice
from contracts.routing import RiserCandidate, Route, RouteSegment, RoutingPayload
from engines.routing.run import crosses_storeys

FORM_PATH = "form"
G_ROUTE = "Tuyến"
RISER_KINDS = {
    "shaft_space": "hộp kỹ thuật",
    "wall_chase": "rãnh tường",
    "stair_wall": "tường cầu thang",
    "engineer": "kỹ sư đặt",
}
RUN_KINDS = {"conduit": "Ống luồn dây", "tray": "Máng cáp", "trunking": "Hộp cáp (trunking)"}
_AXIS_TOL_M = 1e-6


class RoutingForms:
    def __init__(
        self,
        payload: RoutingPayload,
        version: int,
        plan: PanelPlanPayload,
        devices: Sequence[PlacedDevice],
    ):
        self.payload = payload
        self.version = version
        self.plan = plan
        self.devices = {d.device_id: d for d in devices}
        self.panels = {p.panel_id: p for p in plan.panels}

    def _route(self, entity_id: str) -> Route:
        for route in self.payload.routes:
            if entity_id in (route.route_id, route.owner_id):
                return route
        raise ValueError(f"Không có tuyến {entity_id} trong bản nháp")

    def form(
        self, entity_type: str | None, entity_id: str | None, values: Mapping[str, Any]
    ) -> EntityForm:
        if entity_id is None:
            raise ValueError("Tuyến sinh ra từ mạch: thêm hoặc xóa mạch ở giai đoạn Tủ và mạch")
        notes: list[str] = []
        if entity_type == "route":
            route = self._route(entity_id)
            entity_id = route.route_id
            if route.owner_type == "feeder":
                title, fields, base, notes = self._feeder(route)
            else:
                title, fields, base = self._circuit(route)
        elif entity_type == "containment":
            run = next(
                (c for c in self.payload.containments if c.containment_id == entity_id), None
            )
            if run is None:
                raise ValueError(f"Không có ống/máng {entity_id} trong bản nháp")
            title, base = "Sửa ống / máng", {"kind": run.kind}
            fields = [
                EditField(
                    key="kind",
                    label="Loại",
                    kind="select",
                    group="Ống / máng",
                    required=True,
                    nullable=False,
                    options=[EditOption(value=k, label=v) for k, v in RUN_KINDS.items()],
                )
            ]
        else:
            raise ValueError("Form có cho: route, containment")
        return EntityForm(
            entity_type=entity_type,
            entity_id=entity_id,
            title=title,
            draft_version=self.version,
            fields=fields,
            values={**base, **{k: v for k, v in values.items() if k in base}},
            notes=notes,
        )

    def _feeder(self, route: Route) -> tuple[str, list[EditField], dict[str, Any], list[str]]:
        feeder = next((f for f in self.plan.feeders if f.feeder_id == route.owner_id), None)
        title = f"Sửa tuyến {feeder.name if feeder else route.owner_id}"
        storeys = {p.panel_id: p.storey_id for p in self.plan.panels}
        if feeder is None or not crosses_storeys(feeder, storeys):
            return title, [], {}, ["Cáp trục nối hai tủ cùng tầng nên không đi qua trục đứng."]
        return title, [self._riser_field("Chỉ đổi cáp trục này")], {"riser_id": route.riser_id}, []

    def _riser_field(self, scope: str) -> EditField:
        return EditField(
            key="riser_id",
            label="Trục đứng",
            kind="select",
            group=G_ROUTE,
            required=True,
            nullable=False,
            options=[self._riser(n, c) for n, c in enumerate(self._risers(), start=1)],
            help=f"Xếp theo điểm của engine (thấp là tốt). {scope}",
        )

    def _risers(self) -> list[RiserCandidate]:
        found = {c.riser_id: c for c in self.payload.riser_candidates}
        for riser in self.payload.risers:
            found.setdefault(riser.riser_id, riser)
        return list(found.values())

    @staticmethod
    def _riser(rank: int, riser: RiserCandidate) -> EditOption:
        point = riser.axis_point_m
        kind = RISER_KINDS.get(riser.kind, riser.kind)
        label = f"#{rank} · {kind} · ({point.x:.2f}; {point.y:.2f}) · điểm {riser.score:.1f}"
        return EditOption(value=riser.riser_id, label=label, space_id=riser.space_id)

    def _circuit(self, route: Route) -> tuple[str, list[EditField], dict[str, Any]]:
        circuit = next((c for c in self.plan.circuits if c.circuit_id == route.owner_id), None)
        options = []
        for device_id in route.stops:
            device = self.devices.get(device_id)
            options.append(
                EditOption(
                    value=device_id,
                    label=(device.name if device and device.name else device_id),
                    space_id=device.space_id if device else None,
                )
            )
        fields = [
            EditField(
                key="stops",
                label="Thứ tự thiết bị (từ tủ)",
                kind="order",
                group=G_ROUTE,
                required=True,
                nullable=False,
                options=options,
            ),
            EditField(
                key="via_points",
                label="Điểm đi qua",
                kind="points",
                group=G_ROUTE,
                unit="m",
                help="Bấm trên mặt bằng để thêm điểm. Để trống Z: lấy theo cao độ tuyến gần đó",
            ),
        ]
        base: dict[str, Any] = {
            "stops": list(route.stops),
            "via_points": [p.model_dump(mode="json") for p in route.via_points],
        }
        if route.riser_id is not None:  # mạch có thiết bị khác tầng với tủ
            fields.insert(0, self._riser_field("Chỉ đổi mạch này"))
            base["riser_id"] = route.riser_id
        return f"Sửa tuyến {circuit.name if circuit else route.owner_id}", fields, base

    # --- thao tác ------------------------------------------------------------------------------

    def operations(self, operations: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for raw in operations:
            op = DraftOperation.model_validate(raw)
            if op.op != "set" or op.path != FORM_PATH:
                out.append(op.model_dump(mode="json"))
                continue
            if not isinstance(op.value, dict) or not op.entity_id:
                raise ValueError("Form cần entity_id và value là object các ô nhập")
            form = self.form(op.entity_type, op.entity_id, {})
            fields = {f.key: f for f in form.fields}
            for key, value in op.value.items():
                field = fields.get(key)
                if field is None:
                    raise ValueError(f"Trường không sửa được: {key}")
                if field.kind == "select" and value not in [o.value for o in field.options]:
                    raise ValueError(f"{field.label}: lựa chọn không hợp lệ")
                if field.kind == "order" and (
                    not isinstance(value, list)
                    or sorted(map(str, value)) != sorted(str(o.value) for o in field.options)
                ):
                    raise ValueError(f"{field.label}: phải giữ đủ các thiết bị của mạch")
                if field.kind == "points":
                    value = self._points(self._route(op.entity_id), value)
                out.append(
                    {
                        "op": "set",
                        "entity_type": op.entity_type,
                        "entity_id": form.entity_id,
                        "path": key,
                        "value": value,
                        "reason": op.reason,
                    }
                )
        return out

    def _points(self, route: Route, value: Any) -> list[dict[str, float]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("Điểm đi qua phải là danh sách {x, y, z}")
        points = []
        for n, point in enumerate(value, start=1):
            numbers = {k: point.get(k) for k in ("x", "y", "z")} if isinstance(point, dict) else {}
            for key in ("x", "y"):
                if isinstance(numbers.get(key), bool) or not isinstance(
                    numbers.get(key), int | float
                ):
                    raise ValueError(f"Điểm đi qua {n}: thiếu {key.upper()}")
            z = numbers["z"]
            if z is None:
                z = self._height(route, numbers["x"], numbers["y"], point.get("storey_id"))
            elif isinstance(z, bool) or not isinstance(z, int | float):
                raise ValueError(f"Điểm đi qua {n}: Z không phải là số")
            points.append({"x": float(numbers["x"]), "y": float(numbers["y"]), "z": float(z)})
        return points

    @staticmethod
    def _height(route: Route, x: float, y: float, storey_id: str | None) -> float:
        """Cao độ đoạn đi ngang gần điểm nhất của chính tuyến đó (ưu tiên đúng tầng đang xem)."""

        def flat(segment: RouteSegment) -> bool:
            return abs(segment.start.z - segment.end.z) < _AXIS_TOL_M

        def distance(segment: RouteSegment) -> float:
            ax, bx = sorted((segment.start.x, segment.end.x))
            ay, by = sorted((segment.start.y, segment.end.y))
            return math.hypot(max(ax - x, 0.0, x - bx), max(ay - y, 0.0, y - by))

        level = [s for s in route.segments if flat(s)]
        here = [s for s in level if s.storey_id == storey_id] or level
        if not here:
            raise ValueError("Tuyến không có đoạn đi ngang; nhập Z cho điểm đi qua")
        return min(here, key=lambda s: (distance(s), s.segment_id)).start.z
