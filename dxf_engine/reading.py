"""Đọc file DXF: đơn vị, nét, chữ, block; tách mặt bằng theo tiêu đề và chồng tầng theo trục."""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from statistics import median
from typing import Any, cast

from ezdxf import recover
from ezdxf.disassemble import recursive_decompose
from ezdxf.lldxf.const import DXFError as EzdxfError
from ezdxf.path import make_path

from contracts.building_draft import XY, DraftIssue, DraftLayer, LayerRole, Measure
from dxf_engine import defaults
from dxf_engine.layers import ROLES, guess_role, plain

_UNITS = {
    1: ("inch", 0.0254),
    2: ("foot", 0.3048),
    4: ("mm", 0.001),
    5: ("cm", 0.01),
    6: ("m", 1.0),
}
_DOOR_RANGE_M = (0.4, 6.0)  # ngoài khoảng này thì đơn vị khai báo chắc chắn sai
_FLATTEN_RATIO = 0.002
_AXIS_TOL_M = 0.01
_NUMBER = r"([+-]?\d+(?:[.,]\d+)?)"


class DxfError(ValueError):
    """Không đọc được bản vẽ; ``message`` là câu tiếng Việt cho kỹ sư."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Line:
    layer: str
    points: tuple[XY, ...]
    closed: bool = False
    # cung tròn: tâm và bán kính, để nhận cánh cửa
    center: XY | None = None
    radius: float = 0.0

    def moved(self, dx: float, dy: float) -> Line:
        c = self.center
        return Line(
            self.layer,
            tuple((x + dx, y + dy) for x, y in self.points),
            self.closed,
            None if c is None else (c[0] + dx, c[1] + dy),
            self.radius,
        )


@dataclass(frozen=True)
class Text:
    layer: str
    value: str
    at: XY
    height: float

    def moved(self, dx: float, dy: float) -> Text:
        return Text(self.layer, self.value, (self.at[0] + dx, self.at[1] + dy), self.height)


@dataclass(frozen=True)
class Block:
    layer: str
    name: str
    at: XY
    x_axis: XY  # hướng +X của block trên bản vẽ (đã tính lật)
    y_axis: XY
    attribs: Mapping[str, str]
    lines: tuple[Line, ...]

    def moved(self, dx: float, dy: float) -> Block:
        at = (self.at[0] + dx, self.at[1] + dy)
        lines = tuple(i.moved(dx, dy) for i in self.lines)
        return Block(self.layer, self.name, at, self.x_axis, self.y_axis, self.attribs, lines)


@dataclass
class Plan:
    """Một mặt bằng, tọa độ mét so với giao trục gốc chung."""

    name: str
    key: str = ""
    roof: bool = False
    elevation: Measure | None = None
    height: Measure | None = None
    slab_thickness: Measure | None = None
    axes_x: dict[str, float] = field(default_factory=dict)
    axes_y: dict[str, float] = field(default_factory=dict)
    lines: list[Line] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Reading:
    plans: list[Plan]
    layers: list[DraftLayer]
    issues: list[DraftIssue]

    def role(self, layer: str) -> LayerRole:
        return self._roles.get(layer, "ignore")

    def __post_init__(self) -> None:
        self._roles: dict[str, LayerRole] = {i.name: i.role for i in self.layers}

    def lines(self, plan: Plan, *roles: LayerRole) -> list[Line]:
        return [i for i in plan.lines if self.role(i.layer) in roles]

    def blocks(self, plan: Plan, *roles: LayerRole) -> list[Block]:
        return [i for i in plan.blocks if self.role(i.layer) in roles]

    def texts(self, plan: Plan, *roles: LayerRole) -> list[Text]:
        return [i for i in plan.texts if self.role(i.layer) in roles]


def read_plans(
    files: Sequence[tuple[str, bytes]], layer_roles: Mapping[str, str] | None = None
) -> Reading:
    """``files``: (tên file, nội dung). ``layer_roles``: vai trò layer do kỹ sư sửa."""
    if not files:
        raise DxfError("NO_FILE", "Chưa có file DXF nào.")
    overrides = dict(layer_roles or {})
    if bad := sorted(set(overrides.values()) - set(ROLES)):
        raise DxfError("LAYER_ROLE_UNKNOWN", f"Vai trò layer không hợp lệ: {', '.join(bad)}.")
    issues: list[DraftIssue] = []
    plans: list[Plan] = []
    counts: Counter[str] = Counter()

    def role_of(layer: str) -> LayerRole:
        return cast(LayerRole, overrides.get(layer) or guess_role(layer))

    for name, data in files:
        content = _read_file(name, data, role_of, counts, issues)
        plans.extend(_split(name, content, role_of, issues))
    if unknown := sorted(set(overrides) - set(counts)):
        raise DxfError("LAYER_UNKNOWN", f"Bản vẽ không có layer: {', '.join(unknown)}.")
    layers = [
        DraftLayer(name=n, role=role_of(n), guessed=n not in overrides, entity_count=c)
        for n, c in sorted(counts.items())
    ]
    if not any(i.role == "wall" for i in layers):
        issues.append(
            _error("WALL_LAYER_MISSING", "Không nhận ra layer tường. Hãy chọn layer nào là tường.")
        )
    for plan in plans:
        _levels(plan, issues)
    _stack(plans, issues)
    _heights(plans, issues)
    return Reading(plans, layers, issues)


def _error(code: str, message: str) -> DraftIssue:
    return DraftIssue(code=code, severity="error", message=message)


def _warn(code: str, message: str, key: str | None = None) -> DraftIssue:
    return DraftIssue(code=code, severity="warning", message=message, storey_key=key)


# --- đọc file ----------------------------------------------------------------------------------


@dataclass
class _Content:
    lines: list[Line] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)


def _read_file(
    name: str, data: bytes, role_of: Any, counts: Counter[str], issues: list[DraftIssue]
) -> _Content:
    if data[:4] == b"AC10":
        raise DxfError(
            "DWG_NOT_SUPPORTED", f"{name} là file DWG. Hãy lưu thành DXF trong AutoCAD rồi tải lại."
        )
    try:
        doc, _auditor = recover.read(io.BytesIO(data))
        entities = list(doc.modelspace())
    except (EzdxfError, OSError, ValueError, LookupError) as exc:
        raise DxfError("DXF_INVALID", f"{name} không phải file DXF đọc được.") from exc
    if not entities:
        raise DxfError("DXF_EMPTY", f"{name} không có nét vẽ nào trong không gian Model.")
    content = _Content()
    for e in entities:
        counts[e.dxf.layer] += 1
        _collect(e, content)
    scale = _unit_scale(name, int(doc.header.get("$INSUNITS", 0)), content, role_of, issues)
    return _scaled(content, scale)


def _collect(e: Any, out: _Content) -> None:
    kind, layer = e.dxftype(), e.dxf.layer
    if kind == "TEXT":
        _align, at, _ = e.get_placement()
        out.texts.append(Text(layer, e.plain_text(), (at.x, at.y), float(e.dxf.height)))
    elif kind == "MTEXT":
        at = e.dxf.insert
        out.texts.append(Text(layer, e.plain_text(), (at.x, at.y), float(e.dxf.char_height)))
    elif kind == "INSERT":
        lines = [
            line for part in recursive_decompose([e]) if (line := _line(part, layer)) is not None
        ]
        m = e.matrix44()
        x_axis, y_axis = m.transform_direction((1, 0, 0)), m.transform_direction((0, 1, 0))
        out.blocks.append(
            Block(
                layer,
                e.dxf.name,
                (e.dxf.insert.x, e.dxf.insert.y),
                _unit(x_axis.x, x_axis.y),
                _unit(y_axis.x, y_axis.y),
                {a.dxf.tag.upper(): a.dxf.text.strip() for a in e.attribs},
                tuple(lines),
            )
        )
    elif (line := _line(e, layer)) is not None:
        out.lines.append(line)


def _line(e: Any, layer: str) -> Line | None:
    kind = e.dxftype()
    if kind == "LINE":
        a, b = e.dxf.start, e.dxf.end
        return Line(layer, ((a.x, a.y), (b.x, b.y)))
    if kind not in ("LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
        return None
    path = make_path(e)
    box = [(p.x, p.y) for p in path.control_vertices()]
    if not box:
        return None
    # sai số xấp xỉ cung theo bề rộng nét, không phụ thuộc đơn vị bản vẽ
    span = max(
        max(x for x, _ in box) - min(x for x, _ in box),
        max(y for _, y in box) - min(y for _, y in box),
    )
    points = [(p.x, p.y) for p in path.flattening(max(span * _FLATTEN_RATIO, 1e-9))]
    closed = (
        kind == "CIRCLE"
        or bool(getattr(e, "is_closed", False))
        or bool(getattr(e, "closed", False))
    )
    if closed and len(points) > 1 and math.dist(points[0], points[-1]) < 1e-9 + span * 1e-6:
        points.pop()
    if len(points) < 2:
        return None
    if kind == "ARC":
        c = e.ocs().to_wcs(e.dxf.center)
        return Line(layer, tuple(points), False, (c.x, c.y), float(e.dxf.radius))
    return Line(layer, tuple(points), closed)


def _unit(x: float, y: float) -> XY:
    size = math.hypot(x, y) or 1.0
    return (x / size, y / size)


def _unit_scale(
    name: str, code: int, content: _Content, role_of: Any, issues: list[DraftIssue]
) -> float:
    """Đơn vị từ ``$INSUNITS``, kiểm lại bằng bề rộng cửa."""
    widths = []
    for b in content.blocks:
        if role_of(b.layer) in ("door", "window") and (
            pts := [p for i in b.lines for p in i.points]
        ):
            ax = [p[0] * b.x_axis[0] + p[1] * b.x_axis[1] for p in pts]
            widths.append(max(ax) - min(ax))
    widths += [i.radius for i in content.lines if role_of(i.layer) == "door" and i.radius]
    width = median(widths) if widths else None
    low, high = _DOOR_RANGE_M

    def fits(scale: float) -> bool:
        return width is not None and low <= width * scale <= high

    if code in _UNITS:
        unit, scale = _UNITS[code]
        if width is None or fits(scale):
            return scale
        likely = next((u for u, s in _UNITS.values() if u in ("mm", "cm", "m") and fits(s)), None)
        hint = f" Có thể bản vẽ dùng đơn vị {likely}." if likely else ""
        raise DxfError(
            "UNIT_MISMATCH",
            f"{name} khai báo đơn vị {unit} nhưng bề rộng cửa đọc được là {width * scale:.4g} m."
            f"{hint} Hãy đặt lại đơn vị bằng lệnh UNITS trong AutoCAD.",
        )
    if code != 0:
        raise DxfError("UNIT_UNSUPPORTED", f"{name} dùng đơn vị không hỗ trợ (INSUNITS = {code}).")
    for unit, scale in (_UNITS[4], _UNITS[5], _UNITS[6]):
        if fits(scale):
            issues.append(
                _warn(
                    "UNIT_GUESSED", f"{name} không khai báo đơn vị; suy từ bề rộng cửa là {unit}."
                )
            )
            return scale
    raise DxfError(
        "UNIT_UNKNOWN",
        f"{name} không khai báo đơn vị. Hãy đặt đơn vị bằng lệnh UNITS trong AutoCAD.",
    )


def _scaled(c: _Content, s: float) -> _Content:
    def pt(p: XY) -> XY:
        return (p[0] * s, p[1] * s)

    def line(i: Line) -> Line:
        center = None if i.center is None else pt(i.center)
        return Line(i.layer, tuple(map(pt, i.points)), i.closed, center, i.radius * s)

    return _Content(
        [line(i) for i in c.lines],
        [Text(t.layer, t.value, pt(t.at), t.height * s) for t in c.texts],
        [
            Block(
                b.layer, b.name, pt(b.at), b.x_axis, b.y_axis, b.attribs, tuple(map(line, b.lines))
            )
            for b in c.blocks
        ],
    )


# --- tách mặt bằng -----------------------------------------------------------------------------


@dataclass
class _Frame:
    """Hệ trục của một mặt bằng: các đường trục cắt nhau và hộp bao của chúng."""

    xs: dict[str, float]
    ys: dict[str, float]
    box: tuple[float, float, float, float]

    def gap(self, p: XY) -> float:
        x0, y0, x1, y1 = self.box
        return math.hypot(max(x0 - p[0], 0, p[0] - x1), max(y0 - p[1], 0, p[1] - y1))


def _split(name: str, c: _Content, role_of: Any, issues: list[DraftIssue]) -> list[Plan]:
    frames = _frames(c, role_of)
    titles = [
        (t, re.sub(r"^\s*\S+\s+\S+\s*", "", t.value).strip())
        for t in c.texts
        if re.match(r"MAT BANG \S", plain(t.value))
    ]
    if not frames:
        raise DxfError(
            "AXES_MISSING",
            f"{name} không có lưới trục đọc được (cần trục đứng và trục ngang có tên) để chồng các tầng.",
        )
    if len(titles) > len(frames):
        raise DxfError(
            "AXES_MISSING",
            f"{name} có {len(titles)} tiêu đề mặt bằng nhưng chỉ {len(frames)} lưới trục;"
            " mỗi mặt bằng cần lưới trục riêng.",
        )
    named: dict[int, str] = {}
    for text, title in sorted(titles, key=lambda i: min(f.gap(i[0].at) for f in frames)):
        free = [k for k in range(len(frames)) if k not in named]
        named[min(free, key=lambda k: frames[k].gap(text.at))] = title
    if not titles and len(frames) == 1:
        named[0] = PurePath(name).stem
        issues.append(
            _warn(
                "TITLE_MISSING", f'{name} không có tiêu đề "MẶT BẰNG …"; lấy tên file làm tên tầng.'
            )
        )
    elif not titles:
        raise DxfError(
            "TITLE_MISSING", f'{name} có nhiều mặt bằng nhưng không có tiêu đề "MẶT BẰNG …".'
        )
    elif len(named) < len(frames):
        issues.append(
            _warn(
                "PLAN_IGNORED", f"{name}: bỏ qua {len(frames) - len(named)} hình không có tiêu đề."
            )
        )
    plans = {
        k: Plan(
            name=title,
            roof=bool(re.search(r"\bMAI\b", plain(title))),
            axes_x=frames[k].xs,
            axes_y=frames[k].ys,
        )
        for k, title in named.items()
    }

    def owner(points: Iterable[XY]) -> Plan | None:
        pts = list(points)
        if not pts:
            return None
        mid = (
            (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2,
            (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2,
        )
        return plans.get(min(range(len(frames)), key=lambda k: frames[k].gap(mid)))

    for line in c.lines:
        if plan := owner(line.points):
            plan.lines.append(line)
    for text in c.texts:
        if plan := owner([text.at]):
            plan.texts.append(text)
    for block in c.blocks:
        if plan := owner([p for i in block.lines for p in i.points] or [block.at]):
            plan.blocks.append(block)
    return [plans[k] for k in sorted(plans)]


def _frames(c: _Content, role_of: Any) -> list[_Frame]:
    labels = [t for t in c.texts if role_of(t.layer) == "axis"]
    axes: list[tuple[str, str, XY, XY]] = []  # (hướng, nhãn, đầu, cuối)
    for line in c.lines:
        if role_of(line.layer) != "axis" or line.closed or line.center:
            continue
        a, b = line.points[0], line.points[-1]
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        if max(dx, dy) < 1 or min(dx, dy) > _AXIS_TOL_M:
            continue
        near = [
            (min(math.dist(t.at, a), math.dist(t.at, b)), t.value.strip())
            for t in labels
            if abs(t.at[0] - a[0] if dy > dx else t.at[1] - a[1]) < 0.3
        ]
        if near and min(near)[0] < 1.5:
            axes.append(("x" if dy > dx else "y", min(near)[1], a, b))
    groups: list[list[tuple[str, str, XY, XY]]] = []
    for axis in axes:
        touching = [g for g in groups if any(_overlap(axis, o) for o in g)]
        groups = [g for g in groups if g not in touching]
        groups.append([axis, *(o for g in touching for o in g)])
    frames = []
    for g in groups:
        xs = {tag: a[0] for d, tag, a, _ in g if d == "x"}
        ys = {tag: a[1] for d, tag, a, _ in g if d == "y"}
        if xs and ys:
            pts = [p for _, _, a, b in g for p in (a, b)]
            px, py = [p[0] for p in pts], [p[1] for p in pts]
            frames.append(_Frame(xs, ys, (min(px), min(py), max(px), max(py))))
    return sorted(frames, key=lambda f: (-f.box[1], f.box[0]))


def _overlap(p: tuple[str, str, XY, XY], q: tuple[str, str, XY, XY]) -> bool:
    return all(
        min(p[2][i], p[3][i]) <= max(q[2][i], q[3][i]) + _AXIS_TOL_M
        and min(q[2][i], q[3][i]) <= max(p[2][i], p[3][i]) + _AXIS_TOL_M
        for i in (0, 1)
    )


# --- cao độ, chồng tầng ------------------------------------------------------------------------


def _number(text: str, pattern: str) -> float | None:
    m = re.search(pattern + _NUMBER, text)
    return None if m is None else float(m[1].replace(",", "."))


def _levels(plan: Plan, issues: list[DraftIssue]) -> None:
    marks = []
    for b in plan.blocks:
        value = b.attribs.get("CAO_DO") or b.attribs.get("CAODO") or b.attribs.get("ELEV")
        found = value and re.fullmatch(r"(?:%%[pP]|±)?\s*" + _NUMBER, value.strip())
        inside = min(plan.axes_x.values()) <= b.at[0] <= max(plan.axes_x.values()) and min(
            plan.axes_y.values()
        ) <= b.at[1] <= max(plan.axes_y.values())
        if found and inside:  # cao độ ngoài lưới trục là sân, vỉa hè
            marks.append(float(found[1].replace(",", ".")))
    noted: float | None = None
    for t in plan.texts:
        s = plain(t.value)
        if noted is None and (v := _number(s, r"CAO DO SAN[^:\d]*:\s*")) is not None:
            noted = v
        if (v := _number(s, r"CHIEU CAO TANG\s*:?\s*")) is not None:
            plan.height = Measure(value_m=v / 1000, source="drawing", note=t.value)
        if (v := _number(s, r"\bSAN\b.*\bDAY\s*:?\s*")) is not None:
            plan.slab_thickness = Measure(value_m=v / 1000, source="drawing", note=t.value)
        if plan.roof and (v := _number(s, r"TUONG CHAN MAI\s*:?\s*")) is not None:
            plan.height = Measure(value_m=v / 1000, source="drawing", note=t.value)
    elevation = noted if noted is not None else marks[0] if len(set(marks)) == 1 else None
    if elevation is not None:
        plan.elevation = Measure(value_m=elevation, source="drawing")
    if any(abs(m - elevation) > 1e-3 for m in marks if elevation is not None) or (
        elevation is None and marks
    ):
        issues.append(
            _warn(
                "ELEVATION_CONFLICT",
                f"{plan.name}: các ký hiệu cao độ không thống nhất; hãy kiểm tra cao độ tầng.",
            )
        )


def _storey_rank(plan: Plan) -> tuple[int, str]:
    s = plain(plan.name)
    if plan.roof:
        return (1000, s)
    if re.search(r"\bTRET\b", s):
        return (0, s)
    m = re.search(r"\d+", s)
    return (int(m[0]) if m else 500, s)


def _stack(plans: list[Plan], issues: list[DraftIssue]) -> None:
    """Đưa mọi tầng về chung gốc = giao trục đứng và trục ngang nhỏ nhất có ở mọi tầng."""
    names = Counter(plain(p.name) for p in plans)
    if twice := [p.name for p in plans if names[plain(p.name)] > 1]:
        raise DxfError("STOREY_DUPLICATE", f"Mặt bằng {twice[0]} xuất hiện hai lần.")
    xs = set.intersection(*(set(p.axes_x) for p in plans))
    ys = set.intersection(*(set(p.axes_y) for p in plans))
    if not xs or not ys:
        raise DxfError(
            "AXES_NO_COMMON",
            "Các mặt bằng không có chung tên trục đứng và trục ngang để chồng tầng.",
        )
    first = plans[0]
    ox = min(xs, key=lambda k: first.axes_x[k])
    oy = min(ys, key=lambda k: first.axes_y[k])
    for p in plans:
        dx, dy = -p.axes_x[ox], -p.axes_y[oy]
        p.axes_x = {k: v + dx for k, v in p.axes_x.items()}
        p.axes_y = {k: v + dy for k, v in p.axes_y.items()}
        p.lines = [i.moved(dx, dy) for i in p.lines]
        p.texts = [i.moved(dx, dy) for i in p.texts]
        p.blocks = [i.moved(dx, dy) for i in p.blocks]
    for p in plans[1:]:
        wrong = [k for k in xs if abs(p.axes_x[k] - first.axes_x[k]) > _AXIS_TOL_M]
        wrong += [k for k in ys if abs(p.axes_y[k] - first.axes_y[k]) > _AXIS_TOL_M]
        if wrong:
            issues.append(
                _error(
                    "AXES_MISMATCH",
                    f"Trục {', '.join(sorted(wrong))} ở {p.name} lệch so với {first.name}.",
                )
            )


def _heights(plans: list[Plan], issues: list[DraftIssue]) -> None:
    if all(p.elevation for p in plans):
        plans.sort(key=lambda p: p.elevation.value_m if p.elevation else 0.0)
    else:
        plans.sort(key=_storey_rank)
    for n, p in enumerate(plans):
        p.key = f"s{n + 1}"
        if p.elevation is None:
            below = plans[n - 1] if n else None
            value = 0.0
            if below and below.elevation:
                value = below.elevation.value_m + (
                    below.height.value_m if below.height else defaults.STOREY_HEIGHT_M
                )
            p.elevation = Measure(value_m=round(value, 4), source="assumed")
    for n, p in enumerate(plans):
        above = plans[n + 1] if n + 1 < len(plans) else None
        if above and above.elevation and p.elevation and not p.roof:
            rise = round(above.elevation.value_m - p.elevation.value_m, 4)
            if rise <= 0:
                issues.append(
                    _error("ELEVATION_ORDER", f"Cao độ {above.name} không cao hơn {p.name}.")
                )
                rise = defaults.STOREY_HEIGHT_M
            if p.height and abs(p.height.value_m - rise) > 1e-3:
                issues.append(
                    _warn(
                        "STOREY_HEIGHT_CONFLICT",
                        f"{p.name}: ghi chú cao tầng {p.height.value_m:g} m khác hiệu cao độ {rise:g} m;"
                        " dùng hiệu cao độ.",
                        p.key,
                    )
                )
            source = (
                "assumed" if "assumed" in (p.elevation.source, above.elevation.source) else None
            )
            p.height = Measure(value_m=rise, source=source or "drawing")
        if p.height is None:
            value = defaults.PARAPET_HEIGHT_M if p.roof else defaults.STOREY_HEIGHT_M
            p.height = Measure(value_m=value, source="assumed")
        if p.slab_thickness is None:
            p.slab_thickness = Measure(value_m=defaults.SLAB_THICKNESS_M, source="assumed")
