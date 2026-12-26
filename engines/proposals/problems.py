"""Tìm chỗ đáng cải thiện trong bộ bản nháp (docs/agent-flow.md §5.4, M42). Engine thuần, không I/O.

Chỉ *phát hiện* và đo. Phương án nằm ở ``plans.py``; đáng đề xuất hay không do tính thử quyết định.
Mọi ngưỡng lấy từ playbook (``DE_XUAT_*``), không ghi cứng.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from contracts.common import ErrorCode, Issue, Point3, Severity, canonical_hash
from contracts.panels import Circuit, Panel, PanelPlanPayload
from contracts.placement import PlacedDevice
from contracts.playbook import DesignParameter
from contracts.routing import Route
from contracts.sizing import LineSizing
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter

DETOUR_RATIO = "DE_XUAT_TI_SO_VONG_TUYEN"
NEAR_LIMIT_PCT = "DE_XUAT_SUT_AP_CANH_BAO_PCT"
MOVE_RADIUS_M = "DE_XUAT_BAN_KINH_DOI_M"
MIN_CABLE_M = "DE_XUAT_LOI_ICH_DAY_M"
MIN_DROP_PCT = "DE_XUAT_LOI_ICH_SUT_AP_PCT"


@dataclass(frozen=True)
class Thresholds:
    detour_ratio: float
    near_limit_pct: float
    move_radius_m: float
    min_cable_m: float
    min_drop_pct: float

    @classmethod
    def of(cls, parameters: Sequence[DesignParameter]) -> Thresholds:
        """Thiếu tham số nào thì báo đủ một lần (``PlaybookBlocked``)."""
        codes = {
            DETOUR_RATIO: "Thiếu tỉ số coi là tuyến đi vòng",
            NEAR_LIMIT_PCT: "Thiếu mức coi là gần giới hạn sụt áp",
            MOVE_RADIUS_M: "Thiếu khoảng dời thiết bị tối đa",
            MIN_CABLE_M: "Thiếu mức giảm chiều dài dây tối thiểu",
            MIN_DROP_PCT: "Thiếu mức giảm sụt áp tối thiểu",
        }
        found = {code: num_parameter(parameters, code) for code in codes}
        missing = [missing_parameter(c, codes[c]) for c, value in found.items() if value is None]
        if missing:
            raise PlaybookBlocked(missing)
        values = [value for value in found.values() if value is not None]
        return cls(*values)


@dataclass
class Design:
    """Bộ bản nháp đang khớp nhau, tra theo id."""

    devices: dict[str, PlacedDevice]
    plan: PanelPlanPayload
    route_list: list[Route]
    lines: list[LineSizing]
    issues: list[Issue]  # của mọi stage
    panels: dict[str, Panel] = field(init=False)
    circuits: dict[str, Circuit] = field(init=False)
    routes: dict[str, Route] = field(init=False)  # theo owner_id

    def __post_init__(self) -> None:
        self.panels = {p.panel_id: p for p in self.plan.panels}
        self.circuits = {c.circuit_id: c for c in self.plan.circuits}
        self.routes = {r.owner_id: r for r in self.route_list}

    def panel_point(self, panel_id: str | None) -> Point3 | None:
        panel = self.panels.get(panel_id or "")
        return panel.location.position_m if panel and panel.location else None

    def stop_points(self, circuit: Circuit) -> list[tuple[str, Point3]]:
        """Điểm dừng theo thứ tự đi dây; chưa có tuyến thì theo thứ tự trong mạch."""
        route = self.routes.get(circuit.circuit_id)
        order = route.stops if route else circuit.device_ids
        return [(i, self.devices[i].position_m) for i in order if i in self.devices]


@dataclass(frozen=True)
class Problem:
    issue: Issue
    circuit_id: str | None = None
    panel_id: str | None = None
    situation_hash: str = ""


def manhattan(a: Point3, b: Point3) -> float:
    return abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z)


def shortest_m(points: Iterable[Point3]) -> float:
    """Chiều dài ngắn nhất đi song song trục qua các điểm theo đúng thứ tự."""
    chain = list(points)
    return sum(manhattan(a, b) for a, b in zip(chain, chain[1:], strict=False))


def _vi(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _problem(
    code: str,
    message: str,
    *,
    level: float | str,
    data: dict[str, float],
    severity: Severity = Severity.WARNING,
    circuit: Circuit | None = None,
    panel: Panel | None = None,
) -> Problem:
    """``level``: mức lệch đã làm tròn. Tình hình chỉ coi là đổi khi vấn đề, phần tử liên quan hoặc mức này đổi."""
    entity_type = "circuit" if circuit else "panel"
    entity_id = circuit.circuit_id if circuit else panel.panel_id if panel else ""
    members = sorted(circuit.device_ids) if circuit else []
    return Problem(
        issue=Issue(
            code=code,
            severity=severity,
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            data=dict(data),
        ),
        circuit_id=circuit.circuit_id if circuit else None,
        panel_id=panel.panel_id if panel else None,
        situation_hash=canonical_hash(
            {"code": code, "entity": entity_id, "members": members, "level": level}
        ),
    )


def _no_route(design: Design) -> list[Problem]:
    found = []
    for issue in design.issues:
        circuit = design.circuits.get(issue.entity_id or "")
        if issue.code == ErrorCode.NO_ROUTE and circuit is not None:
            found.append(
                _problem(
                    ErrorCode.NO_ROUTE,
                    f"Mạch {circuit.name} chưa có đường đi dây",
                    level="none",
                    data={},
                    severity=Severity.ERROR,
                    circuit=circuit,
                )
            )
    return found


def _overloaded(design: Design) -> list[Problem]:
    found = []
    for issue in design.issues:
        circuit = design.circuits.get(issue.entity_id or "")
        if issue.code == ErrorCode.CIRCUIT_OVERLOADED and circuit is not None:
            found.append(
                _problem(
                    ErrorCode.CIRCUIT_OVERLOADED,
                    f"Mạch {circuit.name} quá tải: {issue.message}",
                    level=round(circuit.ib_a or 0.0),
                    data={"ib_a": circuit.ib_a} if circuit.ib_a is not None else {},
                    severity=Severity.ERROR,
                    circuit=circuit,
                )
            )
    return found


def _voltage(design: Design, limits: Thresholds) -> list[Problem]:
    found = []
    for line in design.lines:
        circuit = design.circuits.get(line.owner_id)
        drop = line.voltage_drop
        if circuit is None or drop.limit_pct <= 0:
            continue
        used = drop.du_total_pct / drop.limit_pct * 100
        if used < limits.near_limit_pct:
            continue
        over = used > 100
        text = "vượt" if over else "gần"
        found.append(
            _problem(
                ErrorCode.VOLTAGE_DROP_NEAR_LIMIT,
                f"Mạch {circuit.name} sụt áp {_vi(drop.du_total_pct, 2)} %, {text} giới hạn "
                f"{drop.limit_pct:g} %",
                level=round(used / 5) * 5,
                data={
                    "voltage_drop_pct": round(drop.du_total_pct, 3),
                    "limit_pct": drop.limit_pct,
                    "threshold_pct_of_limit": limits.near_limit_pct,
                },
                severity=Severity.ERROR if over else Severity.WARNING,
                circuit=circuit,
            )
        )
    return found


def _detours(design: Design, limits: Thresholds) -> list[Problem]:
    found = []
    for circuit in design.plan.circuits:
        route = design.routes.get(circuit.circuit_id)
        start = design.panel_point(circuit.panel_id)
        if route is None or start is None:
            continue
        shortest = shortest_m([start, *(p for _, p in design.stop_points(circuit))])
        extra = route.length_geometric_m - shortest
        # đường vòng ngắn hơn mức đáng đề xuất thì không phải vấn đề
        if shortest <= 0 or extra < limits.min_cable_m:
            continue
        ratio = route.length_geometric_m / shortest
        if ratio <= limits.detour_ratio:
            continue
        found.append(
            _problem(
                ErrorCode.ROUTE_DETOUR,
                f"Tuyến {circuit.name} dài {_vi(route.length_geometric_m, 1)} m, gấp {_vi(ratio, 1)} lần "
                f"đường ngắn nhất {_vi(shortest, 1)} m",
                level=round(ratio, 1),
                data={
                    "length_m": round(route.length_geometric_m, 3),
                    "shortest_m": round(shortest, 3),
                    "ratio": round(ratio, 3),
                    "threshold_ratio": limits.detour_ratio,
                },
                circuit=circuit,
            )
        )
    return found


def branch_length_m(design: Design, panel_id: str, at: Point3) -> float:
    """Ước lượng dây nối tới tủ nếu tủ ở ``at``: điểm đầu mỗi mạch và tủ nối trực tiếp với nó."""
    total = 0.0
    for circuit in design.plan.circuits:
        stops = design.stop_points(circuit) if circuit.panel_id == panel_id else []
        if stops:
            total += min(manhattan(at, p) for _, p in stops)
    for feeder in design.plan.feeders:
        ends = {feeder.upstream_panel_id, feeder.downstream_panel_id}
        if panel_id in ends:
            for other in ends - {panel_id}:
                point = design.panel_point(other)
                total += manhattan(at, point) if point else 0.0
    return total


def wall_points(design: Design, storey_id: str) -> list[Point3]:
    """Chỗ có thể đặt tủ: điểm trên mặt tường đã có thiết bị của tầng. Hợp lệ hay không do tính thử xét."""
    found = {
        (round(d.position_m.x, 2), round(d.position_m.y, 2)): d.position_m
        for d in design.devices.values()
        if d.storey_id == storey_id and d.device_type in ("outlet", "switch")
    }
    return [found[key] for key in sorted(found)]


def panel_savings(design: Design, panel: Panel) -> list[tuple[float, Point3]]:
    """(mét dây ước giảm, điểm) cho mọi chỗ tốt hơn chỗ hiện tại, tốt nhất trước."""
    if panel.location is None:
        return []
    now = branch_length_m(design, panel.panel_id, panel.location.position_m)
    level = panel.location.position_m.z
    found = []
    for point in wall_points(design, panel.storey_id):
        at = Point3(x=point.x, y=point.y, z=level)
        saving = now - branch_length_m(design, panel.panel_id, at)
        if saving > 0:
            found.append((round(saving, 3), at))
    return sorted(found, key=lambda f: (-f[0], f[1].x, f[1].y))


def _off_center(design: Design, limits: Thresholds) -> list[Problem]:
    found = []
    for panel in design.plan.panels:
        if panel.role == "main" or "location" in panel.meta.locked_fields:
            continue  # tủ tổng do kỹ sư đặt, không bao giờ đề xuất dời
        savings = panel_savings(design, panel)
        if not savings or savings[0][0] < limits.min_cable_m:
            continue
        found.append(
            _problem(
                ErrorCode.PANEL_OFF_CENTER,
                f"Tủ {panel.name} lệch khỏi tâm tải; đặt gần hơn có thể bớt khoảng "
                f"{_vi(savings[0][0], 1)} m dây",
                level=round(savings[0][0]),
                data={"estimated_saving_m": savings[0][0], "threshold_m": limits.min_cable_m},
                panel=panel,
            )
        )
    return found


def measure(design: Design, limits: Thresholds) -> list[Problem]:
    """Mọi vấn đề, nặng trước; một mạch có thể có nhiều vấn đề (danh sách tự rà cần đủ, M47)."""
    return [
        *_no_route(design),
        *_overloaded(design),
        *sorted(_voltage(design, limits), key=lambda p: p.issue.severity != Severity.ERROR),
        *_detours(design, limits),
        *_off_center(design, limits),
    ]


def find_problems(design: Design, limits: Thresholds) -> list[Problem]:
    """Nặng trước: lỗi, rồi sụt áp, tuyến vòng, tủ lệch tâm. Một mạch chỉ nêu vấn đề nặng nhất."""
    found: list[Problem] = []
    seen: set[str] = set()
    for problem in measure(design, limits):
        key = problem.circuit_id or problem.panel_id or ""
        if key not in seen:
            seen.add(key)
            found.append(problem)
    return found
