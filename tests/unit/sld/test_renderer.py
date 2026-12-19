"""F016 — ``render_preliminary_sld()`` (sld/renderer.py): SVG tất định, chia trang, nhóm RCD."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from contracts.panels import Circuit, PanelPlanPayload, RcdGroup
from contracts.sld import SldPage
from sld.renderer import MAX_CIRCUITS_PER_PAGE, UNVERIFIED_NOTE, render_preliminary_sld
from tests.unit.engines.panel_context import T2, T3, circuit, feeder, meta, panel

SVG_NS = "{http://www.w3.org/2000/svg}"


def plan(
    circuits: list[Circuit] | None = None, rcd_groups: list[RcdGroup] | None = None
) -> PanelPlanPayload:
    panels = [
        panel("P", phases=3),
        panel("Q", role="storey", phases=3, storey=T2),
        panel("R", role="storey", storey=T3),
    ]
    feeders = [feeder("P", phases=3), feeder("Q", "P", phases=3), feeder("R", "P")]
    if circuits is None:
        circuits = [
            circuit(1, "P", phases=("L1",)),
            circuit(2, "P", phases=("L2",), group="Chiếu sáng", kind="lighting"),
            circuit(1, "Q", phases=("L1", "L2", "L3"), group="Bơm nước", kind="dedicated"),
            circuit(1, "R"),
        ]
    return PanelPlanPayload(
        context_id="ctx-1",
        topology_mode="per_storey",
        supply_profile_id="sp-1",
        panels=panels,
        feeders=feeders,
        circuits=circuits,
        rcd_groups=rcd_groups or [],
        phase_loads=[],
    )


def rcd(gid: str, panel_id: str, ids: list[str], impl: str = "shared_rccb") -> RcdGroup:
    return RcdGroup(
        rcd_group_id=gid,
        panel_id=panel_id,
        name=f"{gid} – Ổ cắm khu ướt",
        circuit_ids=ids,
        implementation=impl,
        required_idn_ma=30,
        required_type="A",
        reason="khu ướt",
        rule_ids=["rcd-wet"],
        meta=meta(),
    )


def with_rcd(circuits: list[Circuit], group: RcdGroup) -> list[Circuit]:
    return [
        c.model_copy(update={"rcd_group_id": group.rcd_group_id})
        if c.circuit_id in group.circuit_ids
        else c
        for c in circuits
    ]


def texts(page: SldPage) -> list[str]:
    root = ET.fromstring(page.svg.encode("utf-8"))
    return [t.text or "" for t in root.iter(f"{SVG_NS}text")]


def circuit_numbers(page: SldPage) -> list[int]:
    """Số mạch: text đậm cỡ 3.2 ở hàng số thứ tự."""
    root = ET.fromstring(page.svg.encode("utf-8"))
    return [
        int(t.text or "0")
        for t in root.iter(f"{SVG_NS}text")
        if t.get("font-size") == "3.2" and t.get("font-weight") == "bold"
    ]


def test_same_payload_gives_same_bytes_regardless_of_list_order():
    a = plan()
    shuffled = a.model_copy(
        update={
            "panels": list(reversed(a.panels)),
            "feeders": list(reversed(a.feeders)),
            "circuits": list(reversed(a.circuits)),
        }
    )
    roundtrip = PanelPlanPayload.model_validate_json(a.model_dump_json())
    first = render_preliminary_sld(a)
    for other in (
        render_preliminary_sld(a),
        render_preliminary_sld(shuffled),
        render_preliminary_sld(roundtrip),
    ):
        assert [p.svg.encode("utf-8") for p in other] == [p.svg.encode("utf-8") for p in first]
    # một trang cây tủ + một trang mỗi tủ; A3 ngang, viewBox theo mm
    assert [p.page_id for p in first] == ["tree", "P", "Q", "R"]
    root = ET.fromstring(first[1].svg.encode("utf-8"))
    assert root.get("viewBox") == "0 0 420 297"
    assert root.get("width") == "420mm"


def test_panel_page_shows_busbar_circuits_currents_and_phases():
    circuits = [
        circuit(1, "P", phases=("L1",)).model_copy(update={"ib_a": 4.83, "p_demand_w": 1000.0}),
        circuit(2, "P", phases=("L2",), group="Chiếu sáng", kind="lighting"),
    ]
    pages = {p.page_id: p for p in render_preliminary_sld(plan(circuits))}
    content = texts(pages["P"])
    assert "SLD sơ bộ — TĐ-P" in content
    assert "TĐ-P · L1/L2/L3 + N" in content
    assert {"C1", "C2", "L1", "L2", "1.00", "4.8", "—"} <= set(content)
    assert circuit_numbers(pages["P"]) == [1, 2]
    assert "Chưa có mạch" in texts(pages["Q"])
    assert UNVERIFIED_NOTE not in content


def test_more_circuits_than_one_page_are_split_into_pages():
    n = MAX_CIRCUITS_PER_PAGE * 2 + 3
    circuits = [circuit(i, "P") for i in range(1, n + 1)]
    pages = [p for p in render_preliminary_sld(plan(circuits)) if p.panel_id == "P"]
    assert [p.page_id for p in pages] == ["P-p1", "P-p2", "P-p3"]
    assert {p.page_count for p in pages} == {3}
    numbers = [circuit_numbers(p) for p in pages]
    assert [len(x) for x in numbers] == [MAX_CIRCUITS_PER_PAGE, MAX_CIRCUITS_PER_PAGE, 3]
    assert sum(numbers, []) == list(range(1, n + 1))
    assert any("Trang 2/3" in t for t in texts(pages[1]))


def test_rcd_group_is_kept_together_on_next_page():
    n = MAX_CIRCUITS_PER_PAGE - 2
    circuits = [circuit(i, "P") for i in range(1, n + 5)]
    group = rcd("RCD1", "P", [f"c-P-{i:02d}" for i in range(n + 1, n + 5)])
    pages = [
        p
        for p in render_preliminary_sld(plan(with_rcd(circuits, group), [group]))
        if p.panel_id == "P"
    ]
    assert [circuit_numbers(p) for p in pages] == [list(range(1, n + 1)), list(range(n + 1, n + 5))]
    content = texts(pages[1])
    assert "RCD1 – Ổ cắm khu ướt" in content
    assert "RCCB chung · IΔn 30 mA · loại A" in content
    assert "RCD" in content  # khối RCD trên thanh cái phụ


def test_rcd_group_members_are_drawn_contiguously():
    circuits = [circuit(i, "P") for i in range(1, 5)]
    group = rcd("RCD1", "P", ["c-P-01", "c-P-03"], impl="per_circuit_rcbo")
    page = next(
        p
        for p in render_preliminary_sld(plan(with_rcd(circuits, group), [group]))
        if p.page_id == "P"
    )
    assert circuit_numbers(page) == [1, 3, 2, 4]
    assert "RCBO từng mạch · IΔn 30 mA · loại A" in texts(page)


def test_rcd_group_larger_than_a_page_is_split_and_marked_continued():
    n = MAX_CIRCUITS_PER_PAGE + 2
    circuits = [circuit(i, "P") for i in range(1, n + 1)]
    group = rcd("RCD1", "P", [c.circuit_id for c in circuits])
    pages = [
        p
        for p in render_preliminary_sld(plan(with_rcd(circuits, group), [group]))
        if p.panel_id == "P"
    ]
    assert [len(circuit_numbers(p)) for p in pages] == [MAX_CIRCUITS_PER_PAGE, 2]
    assert "RCD1 – Ổ cắm khu ướt (tiếp)" in texts(pages[1])


def test_tree_page_lists_panels_and_feeders():
    tree = render_preliminary_sld(plan())[0]
    content = texts(tree)
    assert tree.panel_id is None
    assert "Điểm đấu nối nguồn" in content
    for name in ("TĐ-P", "TĐ-Q", "TĐ-R", "Nguồn → P · L1/L2/L3", "P → R · L1"):
        assert name in content
    assert "Tủ tổng · 3P · 2 mạch" in content


def test_unverified_note_and_xml_escaping():
    circuits = [circuit(1, "P").model_copy(update={"name": 'C1 <bếp> & "ổ"'})]
    pages = render_preliminary_sld(plan(circuits), unverified=True)
    assert all(UNVERIFIED_NOTE in texts(p) for p in pages)
    p_page = next(p for p in pages if p.page_id == "P")
    assert 'C1 <bếp> & "ổ"' in texts(p_page)  # parse được → đã escape đúng


def test_feeder_cycle_without_source_still_renders():
    a = plan()
    looped = a.model_copy(
        update={"feeders": [feeder("Q", "R"), feeder("R", "Q"), feeder("P", phases=3)]}
    )
    tree = render_preliminary_sld(looped)[0]
    assert {"TĐ-P", "TĐ-Q", "TĐ-R"} <= set(texts(tree))


# --- M21: phần tử bấm được trên Workbench -------------------------------------------------------


def groups(page: SldPage) -> list[tuple[str | None, str | None]]:
    root = ET.fromstring(page.svg.encode("utf-8"))
    return [(g.get("data-kind"), g.get("data-ref")) for g in root.iter(f"{SVG_NS}g")]


def test_every_entity_has_one_clickable_group_with_its_id():
    base = [circuit(1, "P"), circuit(2, "P"), circuit(3, "P")]
    group = rcd("G1", "P", [base[0].circuit_id, base[1].circuit_id])
    pages = {p.page_id: p for p in render_preliminary_sld(plan(with_rcd(base, group), [group]))}
    found = groups(pages["P"])
    assert sorted(r for k, r in found if k == "circuit") == sorted(c.circuit_id for c in base)
    assert [r for k, r in found if k == "rcd"] == ["G1"]
    assert [r for k, r in found if k == "panel"] == ["P"]
    assert [r for k, r in found if k == "feeder"] == ["f-P"]
    tree = groups(pages["tree"])
    assert sorted(r for k, r in tree if k == "panel") == ["P", "Q", "R"]
    assert sorted(r for k, r in tree if k == "feeder") == ["f-P", "f-Q", "f-R"]
    # trang mang id trang/tủ để Workbench xếp trang; mỗi nhóm có khung bấm trong suốt
    root = ET.fromstring(pages["P"].svg.encode("utf-8"))
    assert (root.get("data-page-id"), root.get("data-panel-id")) == ("P", "P")
    assert ET.fromstring(pages["tree"].svg.encode("utf-8")).get("data-page-id") == "tree"
    for g in root.iter(f"{SVG_NS}g"):
        hit = g.find(f"{SVG_NS}rect")
        assert hit is not None and hit.get("class") == "hit" and hit.get("stroke") == "none"


def test_entity_ids_are_escaped_and_output_stays_deterministic():
    odd = circuit(1, "P").model_copy(update={"circuit_id": 'c"<&>1'})
    payload = plan([odd])
    first = render_preliminary_sld(payload)
    assert [p.svg for p in render_preliminary_sld(payload)] == [p.svg for p in first]
    page = next(p for p in first if p.page_id == "P")
    assert ("circuit", 'c"<&>1') in groups(page)  # parse được → đã escape đúng
