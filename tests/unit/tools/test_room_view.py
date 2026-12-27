"""M59 — ảnh một phòng: PNG hợp lệ, đúng phòng, số trên ảnh khớp bảng."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from tests.evals.world import BEDROOM, LIVING, EvalHouse
from tools.views import room_view
from tools.views.room_view import MAX_SIDE_PX, MAX_SYMBOLS, draw_room, swing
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
