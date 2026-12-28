"""M59 — ảnh một phòng: PNG hợp lệ, đúng phòng, số trên ảnh khớp bảng."""

from __future__ import annotations

import io
import threading

import pytest
from PIL import Image

from tests.evals.world import BEDROOM, LIVING, EvalHouse
from tools.views import room_view
from tools.views.room_view import MAX_SIDE_PX, MAX_SYMBOLS, RoomScene, draw_room, swing
from workflow import floor_plan_cache, host_tools
from workflow.host_tools import agent_registry


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("room")).world("designed")


def scene_of(world, space_id):
    return world.host._room_scene(world.project_id, space_id)[0]


@pytest.mark.parametrize("space_id", [LIVING, BEDROOM])
def test_picture_is_a_small_png_of_that_room(world, space_id):
    png, versions = world.host.room_image(world.project_id, space_id)
    picture = Image.open(io.BytesIO(png))
    picture.verify()
    assert picture.format == "PNG" and max(picture.size) <= MAX_SIDE_PX and len(png) < 300_000
    assert versions == {s: world.draft_version(s) for s in ("devices", "panels", "routing")}


def test_table_lists_the_devices_of_the_room_and_no_other(world):
    result = world.host.room_view(world.project_id, LIVING)
    assert result.status == "ok"
    rows = result.data["symbols"]
    wanted = {i for i, d in world.devices().items() if d["space_id"] == LIVING}
    kinds = {r["type"] for r in rows}
    assert {r["entity_id"] for r in rows if r["type"] not in ("panel", "furniture")} == wanted
    assert {"panel", "furniture", "outlet", "light"} <= kinds  # tủ tổng và bàn ghế cũng có số
    assert [r["n"] for r in rows] == list(range(1, len(rows) + 1))
    devices = world.devices()
    for row in rows:
        if row["entity_id"] in devices:
            assert row["x_m"] == pytest.approx(
                devices[row["entity_id"]]["position_m"]["x"], abs=0.01
            )


def test_every_number_in_the_table_is_drawn_once_at_its_symbol(world, monkeypatch):
    drawn = []
    real = room_view._Paper.label

    def spy(self, point, number, colour, gap, **more):
        drawn.append((number, point))
        return real(self, point, number, colour, gap, **more)

    monkeypatch.setattr(room_view._Paper, "label", spy)
    scene = scene_of(world, LIVING)
    draw_room(scene)
    assert sorted(drawn) == [(s.number, s.at) for s in scene.symbols]
    rows = scene.table()["symbols"]
    assert [(r["n"], r["entity_id"]) for r in rows] == [
        (s.number, s.entity_id) for s in scene.symbols
    ]


def test_drawing_twice_gives_the_same_picture(world):
    first, _ = world.host.room_image(world.project_id, BEDROOM)
    assert world.host.room_image(world.project_id, BEDROOM)[0] == first


def test_names_from_the_drawing_are_never_written_on_the_picture(world, monkeypatch):
    texts = []
    real = room_view._Paper.text

    def spy(self, at, text, *more):
        texts.append(text)
        return real(self, at, text, *more)

    monkeypatch.setattr(room_view._Paper, "text", spy)
    draw_room(scene_of(world, LIVING))
    assert {"x", "y"} <= set(texts) and all(
        t in ("x", "y") or t.isdigit() or t.endswith(" m") for t in texts
    )


def test_doors_open_into_the_right_room(world):
    """Cửa giữa hai phòng: cung mở nằm hẳn trong một phòng, và hai ảnh vẽ giống nhau."""
    found = {}
    for space_id in (LIVING, BEDROOM):
        for opening in scene_of(world, space_id).openings:
            if (arc := swing(opening)) is not None:
                found.setdefault(opening.element_id, []).append(arc)
    assert found
    for arcs in found.values():
        assert all(arc == arcs[0] for arc in arcs)
        _hinge, handle, towards, width = arcs[0]
        assert handle[0] * towards[0] + handle[1] * towards[1] == pytest.approx(0, abs=1e-6)
        assert 0.5 < width < 1.5


def test_too_many_symbols_are_counted_not_dropped_silently(world, monkeypatch):
    monkeypatch.setattr(room_view, "MAX_SYMBOLS", 5)
    table = scene_of(world, LIVING).table()
    assert len(table["symbols"]) == 5 and table["not_numbered"] > 0 and MAX_SYMBOLS == 50


def test_unknown_room_is_a_clear_error(world):
    world.host.settings = world.settings.model_copy(update={"agent_room_images": True})
    result = agent_registry(world.host).execute(
        "room_view", {"project_id": world.project_id, "space_id": "0000000000000000000000"}
    )
    assert result["status"] == "error" and "IfcSpace" in result["issues"][0]["message"]


# --- kiến trúc vẽ bằng hình thật của mặt bằng Workbench -----------------------------------------


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def element(guid, layer, *rings, mode="footprint", **more):
    return {
        "guid": guid,
        "name": guid,
        "layer": layer,
        "geometry_mode": mode,
        "geometry": [{"exterior": rings[0], "holes": list(rings[1:])}],
        **more,
    }


def room_with(*elements, own=()):
    """Phòng 4 x 4 m."""
    outline = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
    return RoomScene("p", "Phòng", outline, [], elements=list(elements), own=set(own))


def colour_at(scene, x, y):
    px, py = room_view._Paper(scene).at((x, y))
    picture = Image.open(io.BytesIO(draw_room(scene))).convert("RGB")
    found = picture.getpixel((round(px / room_view.SMOOTH), round(py / room_view.SMOOTH)))
    return "#" + "".join(f"{c:02x}" for c in found)


def near(found, wanted):
    """Nét 1 px bị làm mịn khi thu nhỏ nên màu lệch chút ít."""
    return all(abs(int(found[i : i + 2], 16) - int(wanted[i : i + 2], 16)) < 60 for i in (1, 3, 5))


def test_a_wall_around_the_room_does_not_fill_the_room():
    wall = element("w", "wall", box(-0.2, -0.2, 4.2, 4.2), box(0, 0, 4, 4), mode="section")
    scene = room_with(wall)
    assert colour_at(scene, 2, 2) == room_view.FLOOR
    assert colour_at(scene, -0.1, 2) == room_view.WALL


def test_furniture_with_lines_is_drawn_by_them_not_by_its_outline():
    chair = element("c", "furniture", box(1, 1, 3, 3), lines=[[[1.5, 2], [2.5, 2]]], z_level=0.5)
    scene = room_with(chair, own=["c"])
    assert near(colour_at(scene, 2, 2), room_view.FURNITURE)
    assert not near(colour_at(scene, 1, 2), room_view.FURNITURE)  # mép dấu chân không có nét
    assert colour_at(scene, 2, 1.5) == room_view.FURNITURE_FILL


def test_furniture_without_lines_gets_its_real_outline_not_a_box():
    corner = [[1, 1], [3, 1], [3, 2], [2, 2], [2, 3], [1, 3], [1, 1]]
    scene = room_with(element("s", "kitchen", corner), own=["s"])
    assert colour_at(scene, 2.5, 2.5) == room_view.FLOOR  # góc khuyết của chữ L
    assert colour_at(scene, 1.5, 1.5) == room_view.FURNITURE_FILL
    assert near(colour_at(scene, 2.5, 2), room_view.FURNITURE)


def test_the_higher_piece_covers_the_lower_one():
    table = element("t", "furniture", box(1, 1, 3, 3), lines=[[[1, 1], [3, 1]]], z_level=0.7)
    chair = element(
        "c", "furniture", box(2, 1.5, 3.5, 2.5), lines=[[[2, 2], [3.5, 2]]], z_level=0.4
    )
    for order in ((table, chair), (chair, table)):
        scene = room_with(*order, own=["t", "c"])
        assert colour_at(scene, 2.5, 2) == room_view.FURNITURE_FILL
        assert near(colour_at(scene, 3.2, 2), room_view.FURNITURE)


def test_slabs_ceilings_and_beams_overhead_are_left_out():
    left_out = [
        element("s", "slab", box(0, 0, 4, 4)),
        element("t", "covering", box(0, 0, 4, 4)),
        element("b", "structure", box(1, 0, 1.3, 4)),
    ]
    assert draw_room(room_with(*left_out)) == draw_room(room_with())
    column = element("c", "structure", box(1, 1, 1.5, 1.5), mode="section")
    assert colour_at(room_with(column), 1.25, 1.25) == room_view.WALL


def test_real_sofa_and_chairs_are_drawn_with_all_their_lines(world, monkeypatch):
    drawn = []
    real = room_view._Paper.line

    def spy(self, points, colour, width):
        drawn.append((colour, [tuple(p) for p in points]))
        return real(self, points, colour, width)

    monkeypatch.setattr(room_view._Paper, "line", spy)
    scene = scene_of(world, LIVING)
    draw_room(scene)
    pieces = [e for e in scene.elements if any(w in e["name"] for w in ("Couch", "Chair"))]
    assert len(pieces) >= 3
    for piece in pieces:
        assert piece["lines"]
        for line in piece["lines"]:
            assert (room_view.FURNITURE, [tuple(p) for p in line]) in drawn


def test_every_kind_of_fixture_in_the_room_is_numbered_and_no_other(world, monkeypatch):
    low_x, low_y, high_x, high_y = scene_of(world, LIVING).window
    x, y = (low_x + high_x) / 2, (low_y + high_y) / 2
    beyond = high_x - 0.3  # trong khung nhìn, ngoài phòng
    kinds = sorted(room_view.LINE_LAYERS)
    added = [element(f"in-{k}", k, box(x, y, x + 0.4, y + 0.4)) for k in kinds]
    added += [
        element("next-door", "sanitary", box(beyond, y, beyond + 0.2, y + 0.2)),
        element("slab", "slab", box(x, y, x + 1, y + 1)),
    ]
    monkeypatch.setattr(host_tools, "storey_elements", lambda *_: added)
    scene = scene_of(world, LIVING)
    rows = {s.entity_id for s in scene.symbols if s.type == "furniture"}
    assert rows == {f"in-{k}" for k in kinds} == scene.own
    assert "next-door" in {e["guid"] for e in scene.elements}


def test_the_plan_already_saved_is_not_extracted_again(world, monkeypatch):
    first, _ = world.host.room_image(world.project_id, LIVING)

    def boom(*_a, **_k):
        raise AssertionError("không được trích lại khi đã có cache")

    monkeypatch.setattr(floor_plan_cache, "extract_floor_plan", boom)
    assert world.host.room_image(world.project_id, LIVING)[0] == first
    # Đúng file mà Workbench đọc cho mặt bằng.
    state = world.host.backend.runtime_state(world.project_id)
    plan, _props = floor_plan_cache.load_floor_plan(
        state["architecture_path"], state["model_revision"]
    )
    assert plan["storeys"]


def test_other_work_on_the_project_goes_on_during_the_first_extraction(world, monkeypatch):
    _revision, _service, lock = world.host._devices_service(world.project_id)
    free = []

    def slow(*_args):
        def take():
            if lock.acquire(timeout=1):
                free.append(True)
                lock.release()

        other = threading.Thread(target=take)
        other.start()
        other.join()
        return []

    monkeypatch.setattr(host_tools, "storey_elements", slow)
    scene_of(world, LIVING)
    assert free == [True]
