"""Phiếu khảo sát Phase 0 theo Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx (docs/architecture.md §9.4).

Dữ liệu phiếu đọc thẳng từ migration 20261208000000_questionnaire_survey.sql (fake Supabase, không mạng).
"""

from __future__ import annotations

import pytest

from contracts.common import BBox3, ErrorCode, Point3
from contracts.project import Space, Storey
from contracts.questionnaire import (
    Answer,
    InventoryElement,
    ModelInventory,
    QuestionnaireSubmitInput,
    QuestionnaireTemplateInput,
)
from database.playbook_store import PlaybookRepository, snapshot_revision
from database.questionnaire_store import QuestionnaireStore
from engines.questionnaire.prefill import compute_prefill, matches
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.survey_seed import migration_rows
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.phase0.questionnaire_get_template import questionnaire_get_template
from tools.phase0.questionnaire_submit import questionnaire_submit

MODEL = "a" * 64
STOREY = "1o0c33arXF9AEePDYchjCY"
LIVING, KITCHEN, WC = "3w0zWKm7n8SB1qbfwUzt0U", "3w0zWKm7n8SB1qbfwUzt0J", "3w0zWKm7n8SB1qbfwUzt0X"
BOX = BBox3(min=Point3(x=0, y=0, z=0), max=Point3(x=1, y=1, z=1))

# Nguyên văn phiếu (sheet 1 cột STT/Hạng mục; sheet 2 tiêu đề cột; phần đầu phiếu).
XLSX_ITEMS = {
    "1.1": "Nguồn điện lưới",
    "1.2": "Mặt bằng nội thất",
    "1.3": "Trần và kết cấu",
    "1.4": "Nguồn dự phòng",
    "2.1": "Phạm vi lắp đặt",
    "2.2": "Chủng loại & Công suất",
    "2.3": "Vị trí dàn nóng",
    "2.4": "Thông gió & Hút mùi",
    "3.1": "Thiết bị nước nóng",
    "3.2": "Máy bơm cấp nước",
    "3.3": "Thiết bị lọc & Xử lý",
    "4.1": "Khu vực bếp",
    "4.2": "Khu vực giặt phơi",
    "4.3": "Thiết bị WC hiện đại",
    "5.1": "Chiếu sáng trang trí",
    "5.2": "Hệ thống cơ điện khác",
    "5.3": "Sạc xe điện",
    "6.1": "Mạng Internet & Tivi",
    "6.2": "An ninh & Liên lạc",
    "6.3": "Nhà thông minh",
    "6.4": "Tiếp địa & Chống sét",
    "7.1": "Thương hiệu vật tư",
    "7.2": "Hồ sơ bàn giao",
}
XLSX_ROOM_COLUMNS = [
    "Điều hòa (Số lượng & Công suất BTU)",
    "Bình nóng lạnh (Loại & Dung tích)",
    "Số lượng Tivi / Mạng LAN",
    "Thiết bị công suất lớn khác (Bếp từ, Máy giặt, Lò nướng...)",
    "Loại trần (Bê tông / Thạch cao)",
    "Ghi chú vị trí đặt đầu chờ đặc biệt",
]
XLSX_HEADER = [
    "Tên công trình / Dự án",
    "Chủ đầu tư",
    "Địa điểm xây dựng",
    "Số tầng",
    "Diện tích sàn",
    "Đơn vị / KTS thiết kế",
    "Ngày khảo sát",
]


def space(space_id: str, name: str, area: float = 10) -> Space:
    return Space(
        space_id=space_id,
        storey_id=STOREY,
        name=name,
        long_name=name,
        space_type=None,
        area_m2=area,
        bbox=BOX,
    )


SPACES = [space(LIVING, "PHÒNG KHÁCH", 18), space(KITCHEN, "BẾP + ĂN", 20), space(WC, "WC", 3)]


def element(
    gid: str, name: str, space_id: str | None, cls: str = "IfcFurniture"
) -> InventoryElement:
    return InventoryElement(
        element_id=gid,
        ifc_class=cls,
        name=name,
        object_type=None,
        type_name=None,
        predefined_type=None,
        storey_id=STOREY,
        space_id=space_id,
    )


def inventory(*elements: InventoryElement) -> ModelInventory:
    return ModelInventory(
        model_revision=MODEL,
        project_name="Nhà phố test",
        storeys=[Storey(storey_id=STOREY, name="TẦNG 1", elevation_m=0, height_m=3.3)],
        elements=list(elements),
    )


@pytest.fixture
def env():
    client = fake_playbook_client(survey=True)
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    repo = PlaybookRepository(client)
    return project_id, QuestionnaireStore(client), repo.snapshot(project_id)


def template(env, inv=None, spaces=SPACES):
    project_id, store, snapshot = env
    return questionnaire_get_template(
        QuestionnaireTemplateInput(model_revision=MODEL),
        spaces=spaces,
        model_revision=MODEL,
        snapshot=snapshot,
        current_revision=store.current_revision(project_id),
        inventory=inv,
    ).data


def submit(env, answers, expected=None):
    project_id, store, snapshot = env
    return questionnaire_submit(
        project_id,
        QuestionnaireSubmitInput(model_revision=MODEL, expected_revision=expected, answers=answers),
        spaces=SPACES,
        model_revision=MODEL,
        snapshot=snapshot,
        store=store,
    )


def a(qid, value, scope=None):
    return Answer(question_id=qid, scope_id=scope, value=value)


SUPPLY = [a("supply.phases", "1"), a("supply.earthing_system", "TT")]


# --- dữ liệu phiếu trong migration --------------------------------------------------------


def test_migration_asks_exactly_the_xlsx_items():
    rows = migration_rows()
    items = {r["ma_muc"]: r["hang_muc"] for r in rows["muc_khao_sat"]}
    assert items == XLSX_ITEMS
    questions = rows["cau_hoi_khao_sat"]
    header = [q["noi_dung"] for q in questions if q["pham_vi"] == "thong_tin_chung"]
    assert header == XLSX_HEADER
    columns = [
        q["cot_bang_ke"]
        for q in sorted(questions, key=lambda q: q["thu_tu"])
        if q["pham_vi"] == "phong"
    ]
    assert list(dict.fromkeys(columns)) == XLSX_ROOM_COLUMNS
    # Mỗi mục có ít nhất một câu hỏi con hoặc một lựa chọn trong bảng kê theo phòng.
    covered = {q["ma_muc"] for q in questions} | {o["ma_muc"] for o in rows["lua_chon_khao_sat"]}
    assert set(XLSX_ITEMS) <= covered
    # Trả lời bằng lựa chọn / số nguyên; chữ tự do chỉ ở phần đầu phiếu và cột ghi chú.
    free = {q["ma_cau_hoi"] for q in questions if q["kieu_tra_loi"] in ("van_ban", "ngay")}
    assert free == {
        "TT.ten_cong_trinh",
        "TT.chu_dau_tu",
        "TT.dia_diem",
        "TT.don_vi_thiet_ke",
        "TT.ngay_khao_sat",
        "P.ghi_chu",
    }


def test_migration_references_are_consistent():
    rows = migration_rows()
    qids = {q["ma_cau_hoi"]: q for q in rows["cau_hoi_khao_sat"]}
    options = {(o["ma_cau_hoi"], o["gia_tri"]) for o in rows["lua_chon_khao_sat"]}
    loads = {r["ma_lop_phu_tai"] for r in rows["lop_phu_tai"]}
    for q in qids.values():
        if q["kieu_tra_loi"] in ("chon_mot", "chon_nhieu", "so_luong_theo_lua_chon"):
            assert any(o[0] == q["ma_cau_hoi"] for o in options), q["ma_cau_hoi"]
        if q["cong_suat_tu_cau_hoi"]:
            assert q["cong_suat_tu_cau_hoi"] in qids
        if q["ghi_de_cho"]:
            assert tuple(q["ghi_de_cho"].split(":")) in options
        if q["hien_khi"]:
            assert q["hien_khi"]["cau_hoi"] in qids
    for rule in rows["quy_tac_dien_san"]:
        assert rule["ma_cau_hoi"] in qids, rule["ma_quy_tac"]
        if rule["cach_dien"] in ("chon", "them", "dem") and rule["gia_tri"] is not None:
            assert (rule["ma_cau_hoi"], rule["gia_tri"]) in options, rule["ma_quy_tac"]
    assert {"TẢI-022", "TẢI-029"} <= loads


def test_snapshot_revision_unchanged_when_no_survey_rows():
    """Snapshot đã ghim trước khi có phiếu (trường survey_* rỗng) giữ nguyên playbook_revision."""
    from contracts.common import canonical_hash

    client = fake_playbook_client()
    snap = PlaybookRepository(client).snapshot(
        client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    )
    legacy = snap.model_dump(
        mode="json",
        exclude={
            "playbook_revision",
            "created_at",
            "survey_items",
            "survey_questions",
            "survey_options",
            "prefill_rules",
            "appliance_rules",  # F051: bảng rỗng → không vào hash
            "supply_rules",  # M12–M15: như trên
            "ceiling_luminaires",
            "switch_types",
            "switch_room_rules",
        },
    )
    assert snap.appliance_rules == []
    for lamp in legacy["luminaires"]:  # M18: cột hình đèn để trống → không vào hash
        assert [lamp.pop(name) for name in ("mounting", "diameter_m", "depth_m")] == [None] * 3
    assert snapshot_revision(snap) == canonical_hash(legacy) == snap.playbook_revision


# --- template ----------------------------------------------------------------------------


def test_template_follows_xlsx_sections_and_rooms(env):
    data = template(env, inventory())
    assert data.mode == "survey"
    assert [len(s.items) for s in data.sections] == [4, 4, 3, 3, 3, 4, 2]
    assert data.sections[0].title.startswith("I. THÔNG TIN CHUNG")
    assert data.statuses == ["Đã chốt", "Chưa rõ", "Không áp dụng"]
    phases = next(q for q in data.questions if q.question_id == "supply.phases")
    assert phases.required and [c.label for c in phases.choices] == ["1 pha (220V)", "3 pha (380V)"]
    item_41 = next(i for s in data.sections for i in s.items if i.item_no == "4.1")
    assert "KS.4_1.loai_bep" in item_41.question_ids
    assert "P.thiet_bi_khac:lo_nuong" in item_41.room_options
    assert [r.storey_name for r in data.rooms] == ["TẦNG 1"] * 3
    assert data.room_question_ids[0] == "P.dieu_hoa_so_luong"


def test_template_without_inventory_has_no_prefill(env):
    assert template(env).prefill == []


def test_legacy_template_when_snapshot_has_no_survey():
    client = fake_playbook_client()
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    data = questionnaire_get_template(
        QuestionnaireTemplateInput(model_revision=MODEL),
        spaces=SPACES,
        model_revision=MODEL,
        snapshot=PlaybookRepository(client).snapshot(project_id),
        current_revision=0,
        inventory=inventory(),
    ).data
    assert data.mode == "legacy" and any(q.question_id == "load.TẢI-001" for q in data.questions)


# --- điền sẵn từ IFC -----------------------------------------------------------------------


def test_keyword_matching_accents_and_word_boundaries():
    assert matches(["TuLanh2Canh:TuLanh2Canh"], "tulanh")
    assert matches(["BAN AN 6N:Rectangular"], "bàn ăn")  # tên không dấu
    assert matches(["BỂ"], "bể")
    assert not matches(["Phòng bé"], "bể")  # có dấu: so giữ dấu
    assert not matches(["Bedroom"], "bể")  # ranh giới chữ
    assert not matches(["Sàn bê tông"], "bể")
    assert matches(["Kệ tivi1:K-Kệ tivi"], "tivi")


def by_key(prefill):
    return {(p.question_id, p.scope_id): p for p in prefill}


def test_prefill_ac_count_and_capacity_by_area(env):
    data = template(
        env,
        inventory(
            element(
                "0AAAAAAAAAAAAAAAAAAAA1", "Điều hòa treo tường 12000", LIVING, "IfcUnitaryEquipment"
            ),
            element("0AAAAAAAAAAAAAAAAAAAA2", "Dàn lạnh Daikin", LIVING, "IfcUnitaryEquipment"),
            element("0AAAAAAAAAAAAAAAAAAAA3", "Dàn nóng điều hòa", None, "IfcUnitaryEquipment"),
        ),
    )
    found = by_key(data.prefill)
    count = found[("P.dieu_hoa_so_luong", LIVING)]
    assert count.value == 2 and count.source == "ifc"  # dàn nóng bị loại trừ
    capacity = found[("P.dieu_hoa_cong_suat", LIVING)]
    assert capacity.value == "12000" and capacity.source == "inferred"  # 18 m² → ≤ 20 m²
    assert found[("KS.2_2.loai_dieu_hoa", None)].value == ["treo_tuong"]


def test_prefill_tank_needs_both_sump_and_roof_tank(env):
    only_tank = by_key(
        template(
            env, inventory(element("0AAAAAAAAAAAAAAAAAAAA1", "Téc nước", None, "IfcFlowTerminal"))
        ).prefill
    )
    assert ("KS.3_2.loai_bom", None) not in only_tank
    sump = space("3w0zWKm7n8SB1qbfwUzt0Y", "BỂ NƯỚC NGẦM", 2)
    both = by_key(
        template(
            env,
            inventory(element("0AAAAAAAAAAAAAAAAAAAA1", "Téc nước", None, "IfcFlowTerminal")),
            [*SPACES, sump],
        ).prefill
    )
    pump = both[("KS.3_2.loai_bom", None)]
    assert pump.value == ["day_cao"] and pump.source == "ifc"
    assert {e.name for e in pump.evidence} == {"Téc nước", "BỂ NƯỚC NGẦM"}


def test_prefill_gas_stove_and_kitchen_devices(env):
    found = by_key(
        template(
            env,
            inventory(
                element("0AAAAAAAAAAAAAAAAAAAA1", "Bếp Ga:K.Bếp Ga", KITCHEN),
                element(
                    "0AAAAAAAAAAAAAAAAAAAA2", "TuLanh2Canh", KITCHEN, "IfcBuildingElementProxy"
                ),
                element("0AAAAAAAAAAAAAAAAAAAA3", "Chậu rửa bát", KITCHEN, "IfcFlowTerminal"),
            ),
        ).prefill
    )
    assert found[("KS.4_1.loai_bep", None)].value == "bep_gas"
    kitchen = found[("P.thiet_bi_khac", KITCHEN)]
    assert kitchen.value == {"tu_lanh": 1, "may_loc_nuoc": 1}
    assert kitchen.option_sources == {"tu_lanh": "ifc", "may_loc_nuoc": "inferred"}
    assert kitchen.source == "inferred"
    # Phòng WC (theo tên) → gợi ý quạt hút + trần chống ẩm.
    assert found[("P.thiet_bi_khac", WC)].value == {"quat_hut": 1}
    assert found[("P.loai_tran", WC)].value == "thach_cao_chong_am"


@pytest.fixture(scope="module")
def ctr_model():
    from ifc_engine.inventory import read_inventory
    from ifc_engine.reader import BuildingReader

    reader = BuildingReader("tests/fixtures/ctr.ifc", MODEL, [])
    spaces = reader.spaces()
    return spaces, read_inventory(reader, spaces)


def test_inventory_and_prefill_on_ctr_ifc(env, ctr_model):
    spaces, inv = ctr_model
    names = {e.name.split(":")[0] for e in inv.elements if e.name}
    assert {"Téc nước", "Bếp Ga", "TuLanh2Canh", "Thái dương năng"} <= names
    assert not any(e.ifc_class.startswith(("IfcWall", "IfcSlab")) for e in inv.elements)
    room = {s.space_id: s.long_name for s in spaces}
    fridge = next(e for e in inv.elements if (e.name or "").startswith("TuLanh2Canh"))
    assert room[fridge.space_id] == "BẾP + ĂN"
    assert inv.project_name == "YM-HU"

    data = template(env, inv, spaces)
    found = {(p.question_id, room.get(p.scope_id)): p for p in data.prefill}
    assert found[("KS.4_1.loai_bep", None)].value == "bep_gas"
    assert found[("KS.3_2.loai_bom", None)].value == ["day_cao"]  # téc mái + phòng BỂ
    assert found[("KS.3_1.thiet_bi_nuoc_nong", None)].option_sources == {
        "nlmt": "ifc",
        "binh_gian_tiep": "inferred",
    }
    assert found[("P.binh_nong_lanh", "WC")].value == "gian_tiep_30"
    assert found[("P.so_tivi", "PHÒNG KHÁCH")].value == 1
    assert found[("TT.so_tang", None)].value == 2
    assert not any(
        p.question_id.startswith("P.dieu_hoa") for p in data.prefill
    )  # mô hình không có điều hòa


# --- nộp phiếu → yêu cầu tải ------------------------------------------------------------------


def requirements(result_context):
    return {
        (r["load_class_id"], r["space_id"]): r
        for r in result_context["requirements"] + result_context["unallocated"]
    }


def stored_context(env):
    project_id, store, _ = env
    return store.read(project_id, None)["context"]


def test_submit_survey_maps_answers_to_load_requirements(env):
    result = submit(
        env,
        [
            *SUPPLY,
            a("P.dieu_hoa_so_luong", 2, LIVING),
            a("P.dieu_hoa_cong_suat", "12000", LIVING),
            a("P.binh_nong_lanh", "gian_tiep_20", WC),
            a("KS.4_1.loai_bep", "bep_tu"),
            a("KS.4_1.cong_suat_bep_tu_kw", 6),
            a("P.thiet_bi_khac", {"bep_tu": 1, "tu_lanh": 1, "thang_may": 1}, KITCHEN),
            a("KS.3_2.loai_bom", ["day_cao"]),
            a("KS.3_2.cong_suat_bom_day_cao", "1"),
            a("KS.5_2.nguon_thang_may", "3"),
            a("KS.6_2.camera", {"cong": 2}),
            a("status.2.1", "Đã chốt"),
            a("note.2.1", "Dàn lạnh đặt trên cửa sổ"),
        ],
    )
    assert result.status == "ok" and result.data.issues == []
    context = stored_context(env)
    reqs = requirements(context)
    assert reqs[("TẢI-006", LIVING)]["count"] == 2 and reqs[("TẢI-006", LIVING)]["p_w"] == 1100
    assert reqs[("TẢI-007", WC)]["p_w"] == 2500
    assert reqs[("TẢI-008", KITCHEN)]["p_w"] == 6000  # ghi đè theo 4.1 (kW)
    assert reqs[("TẢI-019", KITCHEN)]["phases"] == 3  # 5.2: thang máy 3 pha
    pump = reqs[("TẢI-012", None)]
    assert pump["p_w"] == 750 and pump in context["unallocated"]  # bơm chưa gắn phòng
    assert "TẢI-016" not in {k[0] for k in reqs}  # camera (điện nhẹ) chỉ lưu câu trả lời
    survey = context["survey"]
    assert survey["item_status"]["2.1"] == "Đã chốt" and survey["notes"] == {
        "2.1": "Dàn lạnh đặt trên cửa sổ"
    }
    assert survey["summary"] == {"total": 23, "done": 1, "unknown": 22, "not_applicable": 0}
    assert {"question_id": "KS.6_2.camera", "scope_id": None, "value": {"cong": 2}} in survey[
        "answers"
    ]
    # Mục chưa chốt → cảnh báo thiếu dữ liệu, vẫn nộp được.
    unknown_items = [m.entity_id for m in result.missing_data if m.entity_type == "survey_item"]
    assert len(unknown_items) == 22 and "2.1" not in unknown_items


def test_submit_requirement_ids_stable_across_revisions(env):
    answers = [
        *SUPPLY,
        a("P.dieu_hoa_so_luong", 1, LIVING),
        a("P.dieu_hoa_cong_suat", "9000", LIVING),
    ]
    submit(env, answers)
    first = [r["requirement_id"] for r in stored_context(env)["requirements"]]
    submit(env, [*answers, a("status.1.1", "Đã chốt")], expected=1)
    assert [r["requirement_id"] for r in stored_context(env)["requirements"]] == first


def test_hidden_answer_is_dropped(env):
    submit(
        env,
        [
            *SUPPLY,
            a("P.dieu_hoa_so_luong", 0, LIVING),
            a("P.dieu_hoa_cong_suat", "9000", LIVING),
            a("KS.3_2.loai_bom", ["khong"]),
            a("KS.3_2.cong_suat_bom_day_cao", "2"),
        ],
    )
    context = stored_context(env)
    assert context["requirements"] == [] and context["unallocated"] == []
    kept = {x["question_id"] for x in context["survey"]["answers"]}
    assert "P.dieu_hoa_cong_suat" not in kept and "KS.3_2.cong_suat_bom_day_cao" not in kept


def test_not_applicable_item_skips_its_loads(env):
    submit(
        env,
        [
            *SUPPLY,
            a("P.dieu_hoa_so_luong", 2, LIVING),
            a("status.2.1", "Không áp dụng"),
            a("P.thiet_bi_khac", {"bon_cau_thong_minh": 1, "tu_lanh": 1}, WC),
            a("status.4.3", "Không áp dụng"),
        ],
    )
    reqs = requirements(stored_context(env))
    assert set(reqs) == {("TẢI-014", WC)}


def test_missing_capacity_is_reported(env):
    result = submit(env, [*SUPPLY, a("P.dieu_hoa_so_luong", 1, LIVING)])
    rid = stored_context(env)["requirements"][0]["requirement_id"]
    assert any(m.entity_id == rid and m.field == "p_w" for m in result.missing_data)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (a("P.loai_tran", "go", LIVING), "lựa chọn không hợp lệ"),
        (a("P.dieu_hoa_so_luong", 7, LIVING), "≤ 6"),
        (a("P.dieu_hoa_so_luong", True, LIVING), "số nguyên"),
        (a("P.dieu_hoa_so_luong", 1), "phòng của model"),
        (a("KS.4_1.loai_bep", "bep_tu", LIVING), "cấp công trình"),
        (a("KS.1_4.nguon_du_phong", ["ups", "ups"]), "trùng"),
        (a("P.thiet_bi_khac", {"tau_bay": 1}, LIVING), "không hợp lệ"),
        (a("status.1.1", "Xong"), "trạng thái"),
        (a("status.9.9", "Đã chốt"), "không tồn tại"),
        (a("TT.ngay_khao_sat", "08/12/2026"), "YYYY-MM-DD"),
    ],
)
def test_submit_rejects_invalid_answers(env, answer, message):
    with pytest.raises(ValueError, match=message):
        submit(env, [*SUPPLY, answer])
    project_id, store, _ = env
    assert store.current_revision(project_id) == 0


def test_submit_still_requires_supply_phases(env):
    with pytest.raises(ValueError, match="nguồn cấp"):
        submit(env, [a("P.dieu_hoa_so_luong", 1, LIVING)])


def test_load_context_returns_survey(env):
    submit(env, [*SUPPLY, a("KS.6_3.smart_home", "co")])
    project_id, store, _ = env
    data = questionnaire_get_load_context(project_id, store=store).data
    assert {"question_id": "KS.6_3.smart_home", "scope_id": None, "value": "co"} in data.survey[
        "answers"
    ]
    assert data.status == "partial"  # 23 mục chưa chốt


def test_prefill_rule_with_unknown_question_is_ignored(env):
    _, _, snapshot = env
    rule = snapshot.prefill_rules[0].model_copy(update={"question_id": "KHONG_CO"})
    assert (
        compute_prefill(
            [rule], snapshot.survey_questions, snapshot.survey_options, SPACES, inventory()
        )
        == []
    )


def test_load_class_without_phases_is_reported_not_guessed(env):
    project_id, store, snapshot = env
    classes = [
        c.model_copy(update={"phases": None}) if c.load_class_id == "TẢI-006" else c
        for c in snapshot.load_classes
    ]
    broken = (project_id, store, snapshot.model_copy(update={"load_classes": classes}))
    result = submit(broken, [*SUPPLY, a("P.dieu_hoa_so_luong", 1, LIVING)])
    assert [i.code for i in result.issues] == [ErrorCode.PLAYBOOK_MISSING_DATA]
    assert stored_context(env)["requirements"] == []


def test_revit_placeholder_project_name_is_ignored():
    """L4: Revit ghi "Project Number"/"Project Name" khi kiến trúc sư không điền → không dùng làm tên."""
    from types import SimpleNamespace

    from ifc_engine.inventory import project_name_of

    revit = SimpleNamespace(Name="Project Number", LongName="Project Name")
    assert project_name_of(revit) is None
    assert project_name_of(SimpleNamespace(Name="Project Number", LongName="Nhà anh Hùng")) == (
        "Nhà anh Hùng"
    )
    assert project_name_of(SimpleNamespace(Name="YM-HU", LongName=None)) == "YM-HU"
