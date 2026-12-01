"""SLD sơ bộ (stage ``panels``) — SVG thuần, tất định (docs/architecture.md §15.2).

Mỗi tủ một trang (A3 ngang 420 × 297 mm, ``viewBox`` theo mm) + một trang cây tủ. Thanh cái ngang ở
trên, mạch ra dọc xuống, nhóm RCD là thanh cái phụ trong khung nét đứt. Tủ có nhiều mạch hơn một
trang thì chia trang; nhóm RCD không bị cắt ngang nếu còn vừa một trang.

Tất định: cùng payload → cùng byte (không timestamp, không id ngẫu nhiên, mọi danh sách được sắp,
số được định dạng cố định). Các hằng số ở đây chỉ là bố cục bản vẽ, không phải giá trị kỹ thuật điện.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html import escape

from contracts.panels import Circuit, Feeder, Panel, PanelPlanPayload, RcdGroup
from contracts.sld import SldPage

# --- bố cục (mm) ----------------------------------------------------------------------------
PAGE_W = 420.0
PAGE_H = 297.0
MARGIN = 10.0
LABEL_COL_X = 12.0  # cột nhãn bảng mạch
SLOT_X0 = 46.0  # tâm mạch đầu tiên
SLOT_PITCH = 24.0
BUS_X_END = PAGE_W - MARGIN - 4.0
MAX_CIRCUITS_PER_PAGE = int((BUS_X_END - SLOT_X0) // SLOT_PITCH) + 1

FEED_Y = 26.0
BUS_Y = 52.0
RCD_BOX_Y = 64.0
SUB_BUS_Y = 92.0
CIRCUIT_END_Y = 196.0
ROW_NO_Y = 204.0
NAME_TOP_Y = 210.0
NAME_BOTTOM_Y = 252.0
ROW_Y = {"phases": 260.0, "p_installed": 268.0, "p_demand": 276.0, "ib": 284.0}
ROW_LABELS = {
    "phases": "Pha",
    "p_installed": "Pb (kW)",
    "p_demand": "Ptt (kW)",
    "ib": "Ib (A)",
}

FONT = "Arial, Helvetica, sans-serif"
UNVERIFIED_NOTE = "Có giá trị playbook chưa kiểm chứng (PLAYBOOK_UNVERIFIED)"
PRELIMINARY_NOTE = "SLD sơ bộ — chưa chọn CB/RCD/cáp (Phase 3)"


def _n(value: float) -> str:
    """Số tọa độ: 2 chữ số thập phân, bỏ số 0 thừa (tất định)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _kw(watts: float | None) -> str:
    return "—" if watts is None else f"{watts / 1000:.2f}"


def _amps(amps: float | None) -> str:
    return "—" if amps is None else f"{amps:.1f}"


def _phases(phases: Sequence[str]) -> str:
    return "/".join(phases) if phases else "—"


def _role(role: str) -> str:
    return {"main": "Tủ tổng", "storey": "Tủ tầng", "sub": "Tủ phụ"}.get(role, role)


class _Svg:
    def __init__(self) -> None:
        self.parts: list[str] = []

    def line(
        self, x1: float, y1: float, x2: float, y2: float, width: float = 0.35, **kw: str
    ) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in sorted(kw.items()))
        self.parts.append(
            f'<line x1="{_n(x1)}" y1="{_n(y1)}" x2="{_n(x2)}" y2="{_n(y2)}" '
            f'stroke="#000" stroke-width="{_n(width)}"{extra}/>'
        )

    def rect(self, x: float, y: float, w: float, h: float, width: float = 0.35, **kw: str) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in sorted(kw.items()))
        self.parts.append(
            f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" fill="none" '
            f'stroke="#000" stroke-width="{_n(width)}"{extra}/>'
        )

    def text(
        self,
        x: float,
        y: float,
        content: str,
        size: float = 3.0,
        anchor: str = "start",
        rotate: bool = False,
        **kw: str,
    ) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in sorted(kw.items()))
        transform = f' transform="rotate(-90 {_n(x)} {_n(y)})"' if rotate else ""
        self.parts.append(
            f'<text x="{_n(x)}" y="{_n(y)}" font-size="{_n(size)}" text-anchor="{anchor}"'
            f"{transform}{extra}>{escape(content, quote=False)}</text>"
        )

    def document(self, title: str) -> str:
        head = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{_n(PAGE_W)}mm" '
            f'height="{_n(PAGE_H)}mm" viewBox="0 0 {_n(PAGE_W)} {_n(PAGE_H)}" '
            f'font-family="{FONT}">\n'
            f"<title>{escape(title, quote=False)}</title>\n"
            f'<rect x="0" y="0" width="{_n(PAGE_W)}" height="{_n(PAGE_H)}" fill="#fff"/>\n'
        )
        return head + "\n".join(self.parts) + "\n</svg>\n"


def _frame(svg: _Svg, title: str, subtitle: str, unverified: bool) -> None:
    svg.rect(MARGIN / 2, MARGIN / 2, PAGE_W - MARGIN, PAGE_H - MARGIN, width=0.5)
    svg.text(MARGIN, 13.0, title, size=5.0, font_weight="bold")
    svg.text(MARGIN, 19.0, subtitle, size=3.0)
    svg.text(PAGE_W - MARGIN, 13.0, PRELIMINARY_NOTE, size=3.0, anchor="end")
    if unverified:
        svg.text(PAGE_W - MARGIN, 19.0, UNVERIFIED_NOTE, size=3.0, anchor="end", fill="#c00000")


# --- trang tủ --------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Block:
    group: RcdGroup | None
    circuits: tuple[Circuit, ...]
    continued: bool = False  # phần tiếp của nhóm RCD bị chia trang


def _circuit_key(c: Circuit) -> tuple[int, str]:
    return (c.number, c.circuit_id)


def _blocks(circuits: Sequence[Circuit], groups: Sequence[RcdGroup]) -> list[_Block]:
    """Mạch theo số thứ tự; mạch cùng nhóm RCD gom liền nhau tại vị trí mạch đầu của nhóm."""
    ordered = sorted(circuits, key=_circuit_key)
    by_group: dict[str, RcdGroup] = {g.rcd_group_id: g for g in groups}
    members: dict[str, list[Circuit]] = {}
    for c in ordered:
        if c.rcd_group_id is not None and c.rcd_group_id in by_group:
            members.setdefault(c.rcd_group_id, []).append(c)
    blocks: list[_Block] = []
    for c in ordered:
        gid = c.rcd_group_id
        if gid is not None and gid in by_group:
            if gid in members:
                blocks.append(_Block(by_group[gid], tuple(members.pop(gid))))
        else:
            blocks.append(_Block(None, (c,)))
    return blocks


def paginate(blocks: Iterable[_Block], per_page: int = MAX_CIRCUITS_PER_PAGE) -> list[list[_Block]]:
    """Chia trang tham lam; nhóm RCD vừa một trang thì không bị cắt, lớn hơn thì cắt có đánh dấu."""
    pages: list[list[_Block]] = [[]]
    used = 0
    for block in blocks:
        size = len(block.circuits)
        if used and used + size > per_page and size <= per_page:
            pages.append([])
            used = 0
        rest, continued = block.circuits, block.continued
        while rest:
            room = per_page - used
            if room == 0:
                pages.append([])
                used, room = 0, per_page
            chunk, rest = rest[:room], rest[room:]
            pages[-1].append(_Block(block.group, chunk, continued))
            used += len(chunk)
            continued = True
    return pages


def _incoming_label(feeder: Feeder | None, panels: dict[str, Panel]) -> list[str]:
    if feeder is None:
        return ["Nguồn: chưa có feeder cấp"]
    source = (
        "Điểm đấu nối nguồn"
        if feeder.upstream_panel_id is None
        else panels[feeder.upstream_panel_id].name
        if feeder.upstream_panel_id in panels
        else feeder.upstream_panel_id
    )
    return [
        f"{feeder.name} — từ {source}",
        f"Pha {_phases(feeder.phases)} · Pb {_kw(feeder.p_installed_w)} kW · "
        f"Ptt {_kw(feeder.p_demand_w)} kW · Ib {_amps(feeder.ib_a)} A",
    ]


def _draw_circuit(svg: _Svg, x: float, top_y: float, c: Circuit, rcbo: bool) -> None:
    svg.line(x, top_y, x, CIRCUIT_END_Y)
    if rcbo:  # RCBO từng mạch: ký hiệu ô nhỏ trên đường mạch
        svg.rect(x - 2.5, top_y + 8.0, 5.0, 6.0)
        svg.text(x, top_y + 12.2, "R", size=2.5, anchor="middle")
    svg.line(x - 1.5, CIRCUIT_END_Y, x + 1.5, CIRCUIT_END_Y, width=0.5)
    svg.text(x, ROW_NO_Y, str(c.number), size=3.2, anchor="middle", font_weight="bold")
    svg.text(x + 1.0, NAME_BOTTOM_Y, c.name, size=2.8, rotate=True)
    values = {
        "phases": _phases(c.phases),
        "p_installed": _kw(c.p_installed_w),
        "p_demand": _kw(c.p_demand_w),
        "ib": _amps(c.ib_a),
    }
    for key, y in ROW_Y.items():
        svg.text(x, y, values[key], size=2.6, anchor="middle")


def _draw_group(svg: _Svg, block: _Block, x_first: float, x_last: float) -> None:
    group = block.group
    assert group is not None
    left, right = x_first - SLOT_PITCH / 2 + 1.0, x_last + SLOT_PITCH / 2 - 1.0
    svg.rect(
        left, RCD_BOX_Y - 6.0, right - left, CIRCUIT_END_Y - RCD_BOX_Y + 9.0, stroke_dasharray="2 1"
    )
    idn = "?" if group.required_idn_ma is None else str(group.required_idn_ma)
    kind = "?" if group.required_type is None else group.required_type
    impl = "RCCB chung" if group.implementation == "shared_rccb" else "RCBO từng mạch"
    name = group.name + (" (tiếp)" if block.continued else "")
    svg.text(left + 1.0, RCD_BOX_Y - 2.0, name, size=2.6, font_weight="bold")
    svg.text(left + 1.0, RCD_BOX_Y + 22.0, f"{impl} · IΔn {idn} mA · loại {kind}", size=2.4)
    if group.implementation == "shared_rccb":
        center = (x_first + x_last) / 2
        svg.line(center, BUS_Y, center, RCD_BOX_Y)
        svg.rect(center - 4.0, RCD_BOX_Y, 8.0, 10.0, width=0.5)
        svg.text(center, RCD_BOX_Y + 6.5, "RCD", size=2.6, anchor="middle")
        svg.line(center, RCD_BOX_Y + 10.0, center, SUB_BUS_Y)
        svg.line(min(x_first, center - 3.0), SUB_BUS_Y, max(x_last, center + 3.0), SUB_BUS_Y, 1.0)


def _panel_page(
    panel: Panel,
    blocks: list[_Block],
    feeder: Feeder | None,
    panels: dict[str, Panel],
    page_no: int,
    page_count: int,
    unverified: bool,
) -> str:
    svg = _Svg()
    paging = f" · Trang {page_no}/{page_count}" if page_count > 1 else ""
    _frame(
        svg,
        f"SLD sơ bộ — {panel.name}",
        f"{_role(panel.role)} · {len(panel.phases)} pha ({_phases(panel.phases)}){paging}",
        unverified,
    )
    # feeder vào + thanh cái
    svg.line(SLOT_X0 - 16.0, FEED_Y, SLOT_X0 - 16.0, BUS_Y)
    for i, label in enumerate(_incoming_label(feeder, panels)):
        svg.text(SLOT_X0 - 13.0, FEED_Y + 4.0 + i * 4.5, label, size=2.8)
    slots = sum(len(b.circuits) for b in blocks)
    bus_end = max(SLOT_X0 + (slots - 1) * SLOT_PITCH + 6.0, SLOT_X0 + 20.0)
    svg.line(SLOT_X0 - 20.0, BUS_Y, bus_end, BUS_Y, width=1.4)
    svg.text(SLOT_X0 - 20.0, BUS_Y - 2.0, f"{panel.name} · {_phases(panel.phases)} + N", size=2.8)
    # bảng nhãn
    svg.text(LABEL_COL_X, ROW_NO_Y, "Mạch", size=2.6, font_weight="bold")
    svg.text(
        LABEL_COL_X, (NAME_TOP_Y + NAME_BOTTOM_Y) / 2, "Tên mạch", size=2.6, font_weight="bold"
    )
    for key, y in ROW_Y.items():
        svg.text(LABEL_COL_X, y, ROW_LABELS[key], size=2.6, font_weight="bold")
    svg.line(LABEL_COL_X, ROW_NO_Y + 2.0, BUS_X_END, ROW_NO_Y + 2.0, width=0.2)
    if not blocks:
        svg.text(SLOT_X0, BUS_Y + 20.0, "Chưa có mạch", size=3.0)
    slot = 0
    for block in blocks:
        xs = [SLOT_X0 + (slot + i) * SLOT_PITCH for i in range(len(block.circuits))]
        group = block.group
        shared = group is not None and group.implementation == "shared_rccb"
        if group is not None:
            _draw_group(svg, block, xs[0], xs[-1])
        for x, c in zip(xs, block.circuits, strict=True):
            _draw_circuit(
                svg, x, SUB_BUS_Y if shared else BUS_Y, c, rcbo=group is not None and not shared
            )
        slot += len(block.circuits)
    return svg.document(f"SLD sơ bộ — {panel.name}{paging}")


# --- trang cây tủ ---------------------------------------------------------------------------


def _tree_page(payload: PanelPlanPayload, unverified: bool) -> str:
    panels = {p.panel_id: p for p in payload.panels}
    feeders = sorted(payload.feeders, key=lambda f: f.feeder_id)
    children: dict[str | None, list[tuple[Feeder, str]]] = {}
    for f in feeders:
        if f.downstream_panel_id in panels:
            children.setdefault(f.upstream_panel_id, []).append((f, f.downstream_panel_id))
    for items in children.values():
        items.sort(key=lambda item: (panels[item[1]].name, item[1]))
    fed = {f.downstream_panel_id for f in feeders}
    orphans = sorted(
        (p for p in payload.panels if p.panel_id not in fed), key=lambda p: (p.name, p.panel_id)
    )

    # bố trí: lá theo DFS, nút cha ở giữa các con; chống chu trình bằng visited
    depth: dict[str, int] = {}
    x_pos: dict[str, float] = {}
    edges: list[tuple[str | None, str, Feeder]] = []
    leaf = 0

    def visit(pid: str, level: int) -> float:
        nonlocal leaf
        depth[pid] = level
        xs = []
        for f, child in children.get(pid, []):
            if child in depth:
                continue
            edges.append((pid, child, f))
            xs.append(visit(child, level + 1))
        if not xs:
            xs = [float(leaf)]
            leaf += 1
        x_pos[pid] = sum(xs) / len(xs)
        return x_pos[pid]

    for f, root in children.get(None, []):
        if root not in depth:
            edges.append((None, root, f))
            visit(root, 0)
    for p in orphans:
        if p.panel_id not in depth:
            visit(p.panel_id, 0)
    for p in sorted(payload.panels, key=lambda p: (p.name, p.panel_id)):  # chu trình không gốc
        if p.panel_id not in depth:
            visit(p.panel_id, 0)

    leaves = max(leaf, 1)
    max_depth = max(depth.values(), default=0)
    usable = PAGE_W - 2 * MARGIN - 10.0
    pitch = usable / leaves
    box_w = min(64.0, pitch - 4.0)
    box_h = 16.0
    top = 52.0
    level_h = min(56.0, (PAGE_H - 30.0 - top - box_h) / max(max_depth, 1))
    font = min(3.2, max(1.6, box_w / 13.0))

    def cx(pid: str) -> float:
        return MARGIN + 5.0 + pitch * (x_pos[pid] + 0.5)

    def cy(pid: str) -> float:
        return top + depth[pid] * level_h

    svg = _Svg()
    _frame(
        svg,
        "SLD sơ bộ — Cây tủ điện",
        f"Sơ đồ {payload.topology_mode} · {len(panels)} tủ",
        unverified,
    )
    roots = [cx(child) for parent, child, _ in edges if parent is None]
    source_x = sum(roots) / len(roots) if roots else None
    if source_x is not None:
        svg.rect(source_x - 18.0, 26.0, 36.0, 8.0, width=0.5)
        svg.text(source_x, 31.2, "Điểm đấu nối nguồn", size=2.6, anchor="middle")
    for parent, child, link in edges:
        x2, y2 = cx(child), cy(child)
        if parent is None:
            x1, y1 = (source_x if source_x is not None else x2), 34.0
        else:
            x1, y1 = cx(parent), cy(parent) + box_h
        mid = (y1 + y2) / 2
        svg.line(x1, y1, x1, mid)
        svg.line(x1, mid, x2, mid)
        svg.line(x2, mid, x2, y2)
        svg.text(x2 + 1.0, mid + 3.2, f"{link.name} · {_phases(link.phases)}", size=font * 0.8)
        svg.text(
            x2 + 1.0,
            mid + 3.2 + font,
            f"Ptt {_kw(link.p_demand_w)} kW · Ib {_amps(link.ib_a)} A",
            size=font * 0.8,
        )
    for pid in sorted(depth, key=lambda k: (depth[k], x_pos[k], k)):
        p = panels[pid]
        x, y = cx(pid), cy(pid)
        svg.rect(x - box_w / 2, y, box_w, box_h, width=0.6)
        svg.text(x, y + 6.0, p.name, size=font * 1.1, anchor="middle", font_weight="bold")
        n_circuits = sum(1 for c in payload.circuits if c.panel_id == pid)
        svg.text(
            x,
            y + 11.5,
            f"{_role(p.role)} · {len(p.phases)}P · {n_circuits} mạch",
            size=font * 0.85,
            anchor="middle",
        )
    return svg.document("SLD sơ bộ — Cây tủ điện")


# --- API ------------------------------------------------------------------------------------


def render_preliminary_sld(payload: PanelPlanPayload, *, unverified: bool = False) -> list[SldPage]:
    """SLD sơ bộ: trang cây tủ + các trang của từng tủ (sắp theo tên tủ, rồi ``panel_id``).

    ``unverified`` = có issue ``PLAYBOOK_UNVERIFIED`` → in chú thích "giá trị chưa kiểm chứng".
    """
    panels = {p.panel_id: p for p in payload.panels}
    incoming: dict[str, Feeder] = {}
    for f in sorted(payload.feeders, key=lambda f: f.feeder_id):
        incoming.setdefault(f.downstream_panel_id, f)
    pages = [
        SldPage(
            page_id="tree",
            panel_id=None,
            page_no=1,
            page_count=1,
            svg=_tree_page(payload, unverified),
        )
    ]
    for panel in sorted(payload.panels, key=lambda p: (p.name, p.panel_id)):
        circuits = [c for c in payload.circuits if c.panel_id == panel.panel_id]
        groups = sorted(
            (g for g in payload.rcd_groups if g.panel_id == panel.panel_id),
            key=lambda g: g.rcd_group_id,
        )
        chunks = paginate(_blocks(circuits, groups))
        for i, blocks in enumerate(chunks, start=1):
            page_id = panel.panel_id if len(chunks) == 1 else f"{panel.panel_id}-p{i}"
            pages.append(
                SldPage(
                    page_id=page_id,
                    panel_id=panel.panel_id,
                    page_no=i,
                    page_count=len(chunks),
                    svg=_panel_page(
                        panel,
                        blocks,
                        incoming.get(panel.panel_id),
                        panels,
                        i,
                        len(chunks),
                        unverified,
                    ),
                )
            )
    return pages
