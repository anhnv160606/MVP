"""F044 — vẽ ứng viên ổ cắm mỗi phòng thành SVG (chế độ test, §10.9).

Chỉ dùng engine + playbook fixture (fake Supabase): không mạng, không LLM.

    uv run python scripts/render_candidates.py tests/fixtures/ctr.ifc out/candidates

Kết quả: một file SVG mỗi phòng + ``index.html`` xem tất cả. Vòng rỗng xanh = ứng viên giữ (nhãn O*,
tag trong tooltip), × xám = bị loại (lý do trong tooltip), đoạn xanh dương = cửa đi, cyan = cửa sổ.
"""

from __future__ import annotations

import html
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from contracts.common import SourceRefs  # noqa: E402
from database.playbook_store import PlaybookRepository  # noqa: E402
from database.revision_store import RevisionStore  # noqa: E402
from ifc_engine.reader import BuildingReader  # noqa: E402
from tests.support.playbook_fixture import fake_playbook_client  # noqa: E402
from tools.phase1.candidate_view import candidate_view  # noqa: E402
from tools.phase1.placement_drafts import PlacementService  # noqa: E402
from tools.phase1.room_tools import RoomTools  # noqa: E402

PAD_M = 0.6
SCALE = 50  # px / m


def build_tools(ifc_path: Path) -> RoomTools:
    client = fake_playbook_client()
    project_id = client.table("projects").insert({"name": "render"}).execute().data[0]["id"]
    snapshot = PlaybookRepository(client).snapshot(project_id)
    reader = BuildingReader(str(ifc_path), "m" * 64, snapshot.object_rules)
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id="f",
        model_revision="m" * 64,
        questionnaire_revision=1,
        playbook_revision=snapshot.playbook_revision,
    )
    service = PlacementService(
        project_id,
        reader=reader,
        snapshot=snapshot,
        revisions=RevisionStore(client),
        source_refs=refs,
        requirements=[],
    )
    return RoomTools(service)


def render_svg(view: dict[str, Any]) -> str:
    xs = [p[0] for p in view["footprint"]] or [0.0]
    ys = [p[1] for p in view["footprint"]] or [0.0]
    x0, y0 = min(xs) - PAD_M, min(ys) - PAD_M
    width, height = max(xs) - x0 + PAD_M, max(ys) - y0 + PAD_M

    def p(x: float, y: float) -> str:  # trục y hướng lên như mặt bằng
        return f"{(x - x0) * SCALE:.1f},{(y0 + height - y) * SCALE:.1f}"

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width * SCALE:.0f}" '
        f'height="{height * SCALE + 40:.0f}" font-family="sans-serif" font-size="11">',
        f'<text x="6" y="{height * SCALE + 16:.0f}" font-size="13">'
        f"{html.escape(str(view['name']))} — giữ {len(view['kept'])}, loại "
        f"{len(view['rejected'])}</text>",
    ]
    if view["notes"]:
        out.append(
            f'<text x="6" y="{height * SCALE + 32:.0f}" fill="#b00">'
            f"{html.escape('; '.join(view['notes']))}</text>"
        )
    if view["footprint"]:
        pts = " ".join(p(x, y) for x, y in view["footprint"])
        out.append(f'<polygon points="{pts}" fill="#f6f6f2" stroke="#999"/>')
    for w in view["walls"]:
        (ax, ay), (bx, by) = w["start"], w["end"]
        colour = "#555" if w["external"] else "#999"
        out.append(
            f'<line x1="{p(ax, ay).split(",")[0]}" y1="{p(ax, ay).split(",")[1]}" '
            f'x2="{p(bx, by).split(",")[0]}" y2="{p(bx, by).split(",")[1]}" '
            f'stroke="{colour}" stroke-width="{max(w["thickness_m"] * SCALE, 2):.1f}" '
            'stroke-opacity="0.35"/>'
        )
        mx, my = p((ax + bx) / 2, (ay + by) / 2).split(",")
        out.append(f'<text x="{mx}" y="{my}" fill="#444">{w["label"]}</text>')
    for o in view["openings"]:
        colour = "#1f5fbf" if o["kind"] == "door" else "#16a0b5"
        a, b = p(o["min"][0], o["min"][1]), p(o["max"][0], o["max"][1])
        (ax, ay), (bx, by) = map(float, a.split(",")), map(float, b.split(","))
        out.append(
            f'<rect x="{min(ax, bx):.1f}" y="{min(ay, by):.1f}" width="{abs(bx - ax):.1f}" '
            f'height="{abs(by - ay):.1f}" fill="{colour}" fill-opacity="0.5">'
            f"<title>{o['label']} {o['kind']} {o['wall']} {o['span_m']}</title></rect>"
        )
        out.append(f'<text x="{ax:.1f}" y="{ay - 4:.1f}" fill="{colour}">{o["label"]}</text>')
    for r in view["rejected"]:
        cx, cy = map(float, p(r["x_m"], r["y_m"]).split(","))
        out.append(
            f'<g stroke="#aaa"><title>{r["wall_ref"]}: {r["reason"]}</title>'
            f'<line x1="{cx - 4}" y1="{cy - 4}" x2="{cx + 4}" y2="{cy + 4}"/>'
            f'<line x1="{cx - 4}" y1="{cy + 4}" x2="{cx + 4}" y2="{cy - 4}"/></g>'
        )
    for c in view["kept"]:
        cx, cy = map(float, p(c["x_m"], c["y_m"]).split(","))
        tags = "|".join(c["tags"])
        out.append(
            f"<g><title>{c['label']} {c['wall_ref']} {html.escape(tags)}</title>"
            f'<circle cx="{cx}" cy="{cy}" r="6" fill="white" stroke="#1a8f3c" stroke-width="2"/>'
            f'<text x="{cx + 7}" y="{cy - 6}" fill="#1a8f3c">{c["label"]}</text></g>'
        )
    out.append("</svg>")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    ifc_path, out_dir = Path(argv[0]), Path(argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    tools = build_tools(ifc_path)
    index = ["<html><meta charset='utf-8'><body style='font-family:sans-serif'>"]
    for space in sorted(tools.service.spaces(), key=lambda s: (s.storey_id, s.name)):
        try:
            view = candidate_view(tools, space.space_id)
        except ValueError as error:
            print(f"{space.space_id} {space.name}: lỗi {error}")
            continue
        name = f"{space.space_id}.svg"
        (out_dir / name).write_text(render_svg(view), encoding="utf-8")
        index.append(
            f"<h3>{html.escape(str(view['name']))}</h3><img src='{name}' style='max-width:100%'>"
        )
        print(
            f"{view['name']}: giữ {len(view['kept'])}, loại {len(view['rejected'])}"
            + (f" — {'; '.join(view['notes'])}" if view["notes"] else "")
        )
    index.append("</body></html>")
    (out_dir / "index.html").write_text("\n".join(index), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
