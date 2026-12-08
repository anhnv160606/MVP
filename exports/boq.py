"""``boq.csv`` (docs/architecture.md §15.4): một dòng cho mỗi ``(category, catalog_id)``, tổng theo tầng.

Quy tắc tính (§15.4):

- Thiết bị đầu cuối (``device``, theo ``terminal_class_id``), vỏ tủ (``cabinet``), thiết bị đóng cắt
  (``protective_device``: CB tổng, CB mỗi tuyến, RCCB nhóm) = đếm, gán tầng của thiết bị/tủ.
- Cáp = Σ ``Route.length_total_m`` theo mã cáp; dây đơn (``cores=1``) nhân số ruột pha + N + PE. Chia
  tầng theo tỉ lệ chiều dài đoạn tuyến trên từng tầng.
- Ống/máng = Σ chiều dài ``ContainmentRun.path`` × (1 + ``DU_PHONG_CHIEU_DAI_PCT``/100). Thiếu tham số →
  ``PLAYBOOK_MISSING_DATA`` (không xuất).
- Phụ kiện (``fitting``): số góc/nhánh của path (cùng thuật toán BEND/TEE/CROSS của ``layer_routing``)
  khớp mục ``phu_kien_tuyen`` theo (``applies_to`` = loại ống/máng, ``kind``, ``size_ref`` = mã/kích thước
  ống/máng); không có mục khớp → dòng không mã + issue ``PLAYBOOK_MISSING_DATA`` (warning). Mục có
  ``quantity_per_unit`` (``dinh_muc_so``) = định mức × lượng của vật tư mà nó áp dụng (``size_ref``).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from contracts.common import ErrorCode, Issue, Point3
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.playbook import CatalogItem, PlaybookSnapshot
from contracts.project import Storey
from contracts.routing import ContainmentRun, RoutingPayload
from contracts.sizing import ContainmentSizing, LineSizing, ProtectionSpec, SizingPayload
from exports.csv_format import ExportDataError, write_csv

BOQ_COLUMNS: tuple[str, ...] = (
    "item_no",
    "category",
    "catalog_id",
    "description",
    "unit",
    "quantity_total",
    "quantity_by_storey",
    "basis",
    "verification_status",
)
CATEGORY_ORDER: tuple[str, ...] = (
    "device",
    "cabinet",
    "protective_device",
    "cable",
    "conduit",
    "tray",
    "fitting",
    "accessory",
)
LENGTH_ALLOWANCE_PCT = "DU_PHONG_CHIEU_DAI_PCT"
UNIT_PIECE, UNIT_SET, UNIT_METRE = "cái", "bộ", "m"
MISSING_CATALOG = "missing"
# Từ khóa nhận loại phụ kiện hình học trong ``phu_kien_tuyen.loai`` (không phải giá trị kỹ thuật).
FITTING_KEYWORDS: dict[str, frozenset[str]] = {
    "BEND": frozenset({"co", "cút", "cut", "bend", "elbow"}),
    "TEE": frozenset({"tê", "te", "tee"}),
    "CROSS": frozenset({"thập", "thap", "cross"}),
}
_EPS = 1e-9


@dataclass
class BoqLine:
    category: str
    catalog_id: str
    description: str
    unit: str
    basis: str
    verification_status: str
    by_storey: dict[str, float] = field(default_factory=dict)

    def add(self, storey_id: str, quantity: float) -> None:
        if quantity > _EPS:
            self.by_storey[storey_id] = self.by_storey.get(storey_id, 0.0) + quantity


@dataclass(frozen=True)
class BoqResult:
    content: bytes
    rows: list[dict[str, object]]
    issues: list[Issue]


# --- hình học path ------------------------------------------------------------------------------

Vec = tuple[float, float, float]


def _vec(p: Point3) -> Vec:
    return (p.x, p.y, p.z)


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _unit(v: Vec) -> Vec:
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / n, v[1] / n, v[2] / n)


def _key(v: Vec) -> tuple[int, int, int]:
    return (round(v[0] * 1000), round(v[1] * 1000), round(v[2] * 1000))  # mm


def _between(p: Vec, a: Vec, b: Vec) -> bool:
    """p nằm trong (không trùng đầu mút) đoạn thẳng a–b (sai số 1 mm)."""
    ab, ap = _sub(b, a), _sub(p, a)
    length2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2
    if length2 <= _EPS:
        return False
    t = (ap[0] * ab[0] + ap[1] * ab[1] + ap[2] * ab[2]) / length2
    if t <= 1e-6 or t >= 1 - 1e-6:
        return False
    closest = (a[0] + t * ab[0], a[1] + t * ab[1], a[2] + t * ab[2])
    return math.dist(closest, p) <= 1e-3


def path_length_m(run: ContainmentRun) -> float:
    return sum(math.dist(_vec(a), _vec(b)) for a, b in zip(run.path, run.path[1:], strict=False))


@dataclass(frozen=True)
class CarrierFitting:
    kind: str  # BEND | TEE | CROSS
    containment_id: str  # ống/máng tham chiếu kích thước (mã nhỏ nhất trong các nhánh)
    storey_id: str


def carrier_fittings(runs: Sequence[ContainmentRun]) -> list[CarrierFitting]:
    """Góc/nhánh của path ống/máng: 2 nhánh lệch hướng → BEND, 3 → TEE, ≥4 → CROSS."""
    segments: list[tuple[Vec, Vec, ContainmentRun]] = []
    for run in runs:
        for pa, pb in zip(run.path, run.path[1:], strict=False):
            va, vb = _vec(pa), _vec(pb)
            if math.dist(va, vb) > _EPS:
                segments.append((va, vb, run))
    incidence: dict[tuple[int, int, int], list[tuple[Vec, Vec, ContainmentRun]]] = {}
    for a, b, run in segments:
        axis = _unit(_sub(b, a))
        incidence.setdefault(_key(a), []).append((a, axis, run))
        incidence.setdefault(_key(b), []).append((b, (-axis[0], -axis[1], -axis[2]), run))
    for key, arms in list(incidence.items()):
        p = arms[0][0]
        for a, b, run in segments:
            if _key(a) == key or _key(b) == key or not _between(p, a, b):
                continue
            axis = _unit(_sub(b, a))
            arms += [(p, axis, run), (p, (-axis[0], -axis[1], -axis[2]), run)]
    fittings: list[CarrierFitting] = []
    for key in sorted(incidence):
        arms = incidence[key]
        if len(arms) >= 4:
            kind = "CROSS"
        elif len(arms) == 3:
            kind = "TEE"
        elif len(arms) == 2 and math.dist(arms[0][1], tuple(-c for c in arms[1][1])) > 1e-6:
            kind = "BEND"
        else:
            continue
        main = min((arm[2] for arm in arms), key=lambda r: r.containment_id)
        fittings.append(CarrierFitting(kind, main.containment_id, main.storey_id))
    return fittings


# --- tổng hợp ------------------------------------------------------------------------------------


def _tokens(text: object) -> set[str]:
    return {t for t in re.split(r"[^\w]+", str(text or "").lower()) if t}


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) and number > 0 else None


class _Boq:
    def __init__(self, snapshot: PlaybookSnapshot):
        self.catalog: dict[tuple[str, str], CatalogItem] = {
            (i.category, i.catalog_id): i for i in snapshot.catalog
        }
        self.lines: dict[tuple[str, str, str], BoqLine] = {}
        self.issues: list[Issue] = []

    def line(
        self,
        category: str,
        catalog_id: str,
        unit: str,
        basis: str,
        *,
        description: str | None = None,
        verification: str | None = None,
    ) -> BoqLine:
        key = (category, catalog_id, "" if catalog_id else description or "")
        found = self.lines.get(key)
        if found is None:
            item = self.catalog.get((category, catalog_id))
            found = BoqLine(
                category=category,
                catalog_id=catalog_id,
                description=description or (item.display_name if item else catalog_id),
                unit=unit,
                basis=basis,
                verification_status=verification
                if verification is not None
                else (item.verification_status if item else MISSING_CATALOG),
            )
            self.lines[key] = found
        return found

    def protective(self, spec: ProtectionSpec, storey_id: str) -> None:
        self.line("protective_device", spec.catalog_id, UNIT_PIECE, "đếm").add(storey_id, 1)


def _conductors(line: LineSizing) -> int:
    if line.cable.cores > 1:
        return 1
    return len(line.phases) + (line.cable.neutral_mm2 is not None) + (line.cable.pe_mm2 is not None)


def _quantity_json(line: BoqLine, storey_order: Mapping[str, tuple[int, str]]) -> str:
    def order(storey_id: str) -> tuple[int, str]:
        return storey_order.get(storey_id, (len(storey_order), storey_id))

    data: dict[str, float | int] = {}
    for storey_id in sorted(line.by_storey, key=order):
        value = line.by_storey[storey_id]
        name = storey_order[storey_id][1] if storey_id in storey_order else storey_id
        data[name] = int(round(value)) if line.unit != UNIT_METRE else round(value, 3)
    return json.dumps(data, ensure_ascii=False)


def build_boq(
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    sizing: SizingPayload,
    placement: PlacementPayload,
    snapshot: PlaybookSnapshot,
    storeys: Iterable[Storey],
) -> BoqResult:
    """Nội dung ``boq.csv`` (UTF-8 BOM, tất định) + issue cảnh báo (phụ kiện thiếu catalog)."""
    boq = _Boq(snapshot)
    storey_order = {s.storey_id: (i, s.name) for i, s in enumerate(storeys)}
    panel_by_id = {p.panel_id: p for p in panels.panels}
    circuits = {c.circuit_id: c for c in panels.circuits}
    feeders = {f.feeder_id: f for f in panels.feeders}
    rcd_panels = {g.rcd_group_id: g.panel_id for g in panels.rcd_groups}
    routes = {r.route_id: r for r in routing.routes}
    terminal = {t.terminal_class_id: t for t in snapshot.terminal_classes}

    def panel_storey(panel_id: str | None) -> str:
        panel = panel_by_id.get(panel_id or "")
        return panel.storey_id if panel is not None else ""

    # thiết bị đầu cuối
    device_counts: dict[str, dict[str, float]] = {}
    for device in placement.devices:
        code = device.terminal_class_id or device.device_type
        tc = terminal.get(device.terminal_class_id or "")
        boq.line(
            "device",
            code,
            UNIT_PIECE,
            "đếm thiết bị đã duyệt",
            description=tc.name if tc else str(device.device_type),
            verification=tc.verification_status if tc else MISSING_CATALOG,
        ).add(device.storey_id, 1)
        counts = device_counts.setdefault(code, {})
        counts[device.storey_id] = counts.get(device.storey_id, 0.0) + 1
    # vỏ tủ + CB tổng
    for selection in sizing.panel_selections:
        storey_id = panel_storey(selection.panel_id)
        boq.line("cabinet", selection.cabinet_catalog_id, UNIT_SET, "đếm").add(storey_id, 1)
        boq.protective(selection.main_protection, storey_id)
    # CB mỗi tuyến (mạch: tủ của mạch; feeder: tủ phía trên, từ điểm đấu nối nguồn → tủ dưới)
    cable_meters: dict[str, dict[str, float]] = {}
    for line in sizing.lines:
        if line.owner_type == "circuit":
            circuit = circuits.get(line.owner_id)
            panel_id = circuit.panel_id if circuit else None
        else:
            feeder = feeders.get(line.owner_id)
            panel_id = (feeder.upstream_panel_id or feeder.downstream_panel_id) if feeder else None
        storey_id = panel_storey(panel_id)
        boq.protective(line.protection, storey_id)
        route = routes.get(line.route_id)
        if route is None:
            continue
        factor = _conductors(line)
        geometric = sum(s.length_m for s in route.segments)
        cable = boq.line(
            "cable",
            line.cable.catalog_id,
            UNIT_METRE,
            "Σ length_total_m × số ruột (dây đơn: pha + N + PE)",
        )
        shares = (
            [(s.storey_id, s.length_m / geometric) for s in route.segments]
            if geometric > _EPS
            else [(storey_id, 1.0)]
        )
        meters = cable_meters.setdefault(line.cable.catalog_id, {})
        for seg_storey, share in shares:
            quantity = route.length_total_m * share * factor
            cable.add(seg_storey, quantity)
            meters[seg_storey] = meters.get(seg_storey, 0.0) + quantity
    for rcd in sizing.rcd_selections:
        if rcd.protection is not None:
            boq.protective(rcd.protection, panel_storey(rcd_panels.get(rcd.rcd_group_id)))
    # ống/máng
    sizings: dict[str, ContainmentSizing] = {
        s.containment_id: s for s in sizing.containment_sizings
    }
    runs = [run for run in routing.containments if run.containment_id in sizings]
    carrier_meters: dict[tuple[str, str], dict[str, float]] = {}
    if runs:
        parameter = snapshot.parameters.get(LENGTH_ALLOWANCE_PCT)
        pct = parameter.value_num if parameter is not None else None
        if pct is None:
            raise ExportDataError(
                ErrorCode.PLAYBOOK_MISSING_DATA,
                f"Playbook thiếu tham số {LENGTH_ALLOWANCE_PCT} để tính chiều dài ống/máng",
                {"parameter": LENGTH_ALLOWANCE_PCT, "table": "tham_so_thiet_ke"},
            )
        for run in sorted(runs, key=lambda r: r.containment_id):
            s = sizings[run.containment_id]
            category = "conduit" if s.kind == "conduit" else "tray"
            quantity = path_length_m(run) * (1 + pct / 100)
            boq.line(
                category,
                s.catalog_id,
                UNIT_METRE,
                f"Σ chiều dài path × (1 + {LENGTH_ALLOWANCE_PCT}/100)",
            ).add(run.storey_id, quantity)
            for ref in {s.catalog_id, s.size_label}:
                meters = carrier_meters.setdefault((s.kind, ref), {})
                meters[run.storey_id] = meters.get(run.storey_id, 0.0) + quantity
    # phụ kiện
    fitting_items = sorted(
        (i for i in snapshot.catalog if i.category == "fitting" and i.specs.get("applies_to")),
        key=lambda i: i.catalog_id,
    )
    geometric_items = {
        i.catalog_id: kind
        for i in fitting_items
        for kind, words in FITTING_KEYWORDS.items()
        if _tokens(i.specs.get("kind")) & words
    }
    run_by_id = {run.containment_id: run for run in runs}
    missing: set[tuple[str, str]] = set()
    for fit in carrier_fittings(runs):
        s = sizings[fit.containment_id]
        kind = run_by_id[fit.containment_id].kind
        item = next(
            (
                i
                for i in fitting_items
                if geometric_items.get(i.catalog_id) == fit.kind
                and i.specs.get("applies_to") == kind
                and str(i.specs.get("size_ref")) in (s.catalog_id, s.size_label)
            ),
            None,
        )
        basis = "đếm góc/nhánh của path (BEND/TEE/CROSS)"
        if item is not None:
            unit = str(item.specs.get("unit") or UNIT_PIECE)
            boq.line("fitting", item.catalog_id, unit, basis).add(fit.storey_id, 1)
            continue
        label = f"{fit.kind} {kind} {s.size_label}"
        boq.line(
            "fitting",
            "",
            UNIT_PIECE,
            basis,
            description=f"{label} (chưa có mã trong phu_kien_tuyen)",
            verification=MISSING_CATALOG,
        ).add(fit.storey_id, 1)
        missing.add((fit.kind, f"{kind}:{s.catalog_id}"))
    for fit_kind, ref in sorted(missing):
        boq.issues.append(
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity="warning",
                message=f"Không có phụ kiện {fit_kind} cho {ref} trong phu_kien_tuyen; BOQ ghi dòng "
                "không mã",
                entity_type="fitting",
                entity_id=ref,
                data={"table": "phu_kien_tuyen", "kind": fit_kind},
            )
        )
    for item in fitting_items:
        per = _number(item.specs.get("quantity_per_unit"))
        if per is None or item.catalog_id in geometric_items:
            continue
        applies, ref = str(item.specs.get("applies_to")), str(item.specs.get("size_ref"))
        if applies == "cable":
            base = cable_meters.get(ref, {})
        elif applies == "device":
            base = device_counts.get(ref, {})
        else:
            base = carrier_meters.get((applies, ref), {})
        if not base:
            continue
        unit = str(item.specs.get("unit") or UNIT_PIECE)
        basis = str(item.specs.get("quantity_rule") or f"{per:g} × lượng {applies} {ref}")
        target = boq.line("fitting", item.catalog_id, unit, basis)
        for storey_id, amount in sorted(base.items()):
            quantity = per * amount
            target.add(storey_id, quantity if unit == UNIT_METRE else math.ceil(quantity - 1e-6))
    # dòng CSV
    ordered = sorted(
        boq.lines.values(),
        key=lambda b: (CATEGORY_ORDER.index(b.category), b.catalog_id, b.description),
    )
    rows: list[dict[str, object]] = []
    for number, entry in enumerate((b for b in ordered if b.by_storey), start=1):
        total = sum(entry.by_storey.values())
        rows.append(
            {
                "item_no": number,
                "category": entry.category,
                "catalog_id": entry.catalog_id,
                "description": entry.description,
                "unit": entry.unit,
                "quantity_total": int(round(total)) if entry.unit != UNIT_METRE else total,
                "quantity_by_storey": _quantity_json(entry, storey_order),
                "basis": entry.basis,
                "verification_status": entry.verification_status,
            }
        )
    return BoqResult(content=write_csv(BOQ_COLUMNS, rows), rows=rows, issues=boq.issues)
