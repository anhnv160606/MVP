"""F039 — bộ sinh điểm chờ tất định (``engines/terminals/points.py``)."""

from __future__ import annotations

from contracts.common import ErrorCode, Point3
from contracts.project import SpaceGeometry, WallFace
from contracts.questionnaire import InventoryElement
from database.playbook_store import build_snapshot
from engines.terminals.points import (
    check_terminal_points,
    match_ifc_equipment,
    place_terminal_points,
    point_key,
)
from tests.support.playbook_fixture import playbook_tables

SPACE = "S" * 22


def snapshot():
    tables = playbook_tables()
    tables["quy_tac_doi_tuong"] += [
        {
            "ma_quy_tac": key,
            "ten_quy_tac": key,
            "truong_ifc_doi_chieu": "Name",
            "tu_khoa_nhan_dien": words,
            "phuong_thuc_khop": "ci",
            "lop_dau_cuoi_ma": terminal,
            "khong_gian_thuong_gap": None,
            "dieu_kien_bo_sung": "",
            "xu_ly_canh_bao": "",
            "tinh_trang_kiem_chung": "Tham khảo",
            "ghi_chu_gia_dinh": None,
        }
        for key, words, terminal in (
            ("NHẬN-001", ["đèn"], "ĐIỂM-001"),
            ("NHẬN-007", ["điều hòa", "máy lạnh"], "ĐIỂM-006"),
        )
    ]
    return build_snapshot(tables)


def element(gid, name, space=SPACE):
    return InventoryElement(
        element_id=gid,
        ifc_class="IfcBuildingElementProxy",
        name=name,
        object_type=None,
        type_name=None,
        predefined_type=None,
        storey_id="T" * 22,
        space_id=space,
    )


def geometry():
    def wall(gid, a, b):
        return WallFace(
            wall_id=gid * 22,
            start=Point3(x=a[0], y=a[1], z=0),
            end=Point3(x=b[0], y=b[1], z=0),
            thickness_m=0.2,
            height_m=3,
            is_external=None,
            openings=[],
        )

    return SpaceGeometry(
        space_id=SPACE,
        footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (5, 0), (5, 4), (0, 4))],
        floor_z_m=0.0,
        ceiling_z_m=3.0,
        slab_above_bottom_z_m=3.0,
        walls=[wall("A", (0, 0), (5, 0)), wall("B", (5, 0), (5, 4)), wall("C", (5, 4), (0, 4))],
    )


def test_only_equipment_with_terminal_point_rule_is_matched():
    snap = snapshot()
    elements = [
        (element("E" * 22, "Máy lạnh treo tường"), Point3(x=4.6, y=2.0, z=2.3)),
        (
            element("L" * 22, "Đèn trần"),
            Point3(x=2.0, y=2.0, z=3.0),
        ),  # đèn: không có quy tắc điểm chờ
        (element("N" * 22, "Điều hòa", space=None), Point3(x=1, y=1, z=1)),  # không thuộc phòng
    ]
    found = match_ifc_equipment(elements, snap.object_rules, snap.mounting_rules)
    assert [(e.equipment_id, e.terminal_class_id, e.rule_ids) for e in found] == [
        ("E" * 22, "ĐIỂM-006", ["NHẬN-007"])
    ]


def test_point_on_nearest_wall_at_playbook_height():
    snap = snapshot()
    equipment = match_ifc_equipment(
        [(element("E" * 22, "Máy lạnh"), Point3(x=4.6, y=2.0, z=2.3))],
        snap.object_rules,
        snap.mounting_rules,
    )
    specs, issues = place_terminal_points(
        equipment, {SPACE: geometry()}, {}, snap.mounting_rules, snap.terminal_classes
    )
    assert issues == []
    (spec,) = specs
    assert spec.key == point_key("E" * 22) and spec.serves == "E" * 22
    assert spec.host_id == "B" * 22  # tường x = 5 gần nhất
    assert spec.position == Point3(x=5.0, y=2.0, z=2.2)  # CDL-TP-AC 2,2 m
    assert spec.load_class_id == "TẢI-006"
    assert spec.rule_ids == ["NHẬN-007", "CDL-TP-AC"]
    again, _ = place_terminal_points(
        equipment, {SPACE: geometry()}, {}, snap.mounting_rules, snap.terminal_classes
    )
    assert again == specs  # tất định


def test_missing_rule_and_missing_point_are_errors():
    snap = snapshot()
    equipment = match_ifc_equipment(
        [(element("E" * 22, "Máy lạnh"), Point3(x=4.6, y=2.0, z=2.3))],
        snap.object_rules,
        snap.mounting_rules,
    )
    rules = [r for r in snap.mounting_rules if r.device_type != "junction_box"]
    specs, issues = place_terminal_points(
        equipment, {SPACE: geometry()}, {}, rules, snap.terminal_classes
    )
    assert specs == [] and issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    missing = check_terminal_points([], ["E" * 22])
    assert [(i.code, i.data["count"]) for i in missing] == [(ErrorCode.TERMINAL_POINT_MISSING, 0)]


def test_point_on_exterior_wall_stays_inside_the_room():
    """N6: đường tường ngoài nằm ở trục/mặt ngoài (x = 5,1), thiết bị kỹ sư thêm sát tường → điểm chờ ở
    mặt tường phía trong phòng (x = 5), không ra ngoài nhà."""
    snap = snapshot()
    geo = geometry()
    outer = geo.walls[1].model_copy(
        update={"start": Point3(x=5.1, y=0, z=0), "end": Point3(x=5.1, y=4, z=0)}
    )
    geo = geo.model_copy(update={"walls": [geo.walls[0], outer, geo.walls[2]]})
    equipment = match_ifc_equipment(
        [(element("E" * 22, "Máy lạnh"), Point3(x=5.15, y=2.0, z=2.3))],
        snap.object_rules,
        snap.mounting_rules,
    )
    specs, issues = place_terminal_points(
        equipment, {SPACE: geo}, {}, snap.mounting_rules, snap.terminal_classes
    )
    assert issues == []
    (spec,) = specs
    assert spec.host_id == "B" * 22
    assert spec.position == Point3(x=5.0, y=2.0, z=2.2)
