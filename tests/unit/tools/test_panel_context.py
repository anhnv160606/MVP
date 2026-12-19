"""F017 — ``build_panel_design_context`` (``tools/phase2/panel_context.py``, §11.2)."""

from __future__ import annotations

from contracts.common import SourceRefs
from contracts.project import Storey
from database.playbook_store import build_snapshot
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tests.unit.ifc_engine.test_layers_devices import GROUND, HALL, placed
from tools.phase2.panel_context import build_panel_design_context, circuit_group_for


def snapshot():
    client = fake_playbook_client()
    add_panel_playbook(client)
    return build_snapshot(client.tables)


def refs(playbook_revision: str) -> SourceRefs:
    return SourceRefs(
        project_id="proj",
        architecture_file_id="file-1",
        model_revision="m" * 8,
        playbook_revision=playbook_revision,
    )


def build(devices, snap=None):  # noqa: ANN001, ANN201
    snap = snap or snapshot()
    return build_panel_design_context(
        source_refs=refs(snap.playbook_revision),
        supply=snap.supply_profiles[0],
        devices=devices,
        storeys=[Storey(storey_id=GROUND, name="T1", elevation_m=0.0, height_m=None)],
        space_types={HALL: "sanh"},
        snapshot=snap,
    )


def test_circuit_group_from_terminal_or_unique_load_class():
    snap = snapshot()
    outlet = placed(1, "outlet", "IfcOutlet", "W" * 22, 0.4)
    assert circuit_group_for(outlet.model_copy(update={"terminal_class_id": "ĐIỂM-003"}), snap) == (
        "Ổ cắm chung"
    )
    # TẢI-002 chỉ có một lớp đầu cuối → suy ra được.
    assert circuit_group_for(outlet.model_copy(update={"load_class_id": "TẢI-002"}), snap) == (
        "Ổ cắm chung"
    )
    # TẢI-001 có hai lớp đầu cuối (đèn, công tắc) → không đoán.
    assert circuit_group_for(outlet, snap) is None
    switch = placed(3, "switch", "IfcSwitchingDevice", "W" * 22, 1.25)
    assert circuit_group_for(switch, snap) is None


def test_context_is_deterministic_and_reports_missing_circuit_group():
    devices = [
        placed(1, "outlet", "IfcOutlet", "W" * 22, 0.4),  # TẢI-001 không lớp đầu cuối → thiếu
        placed(2, "light", "IfcLightFixture", "C" * 22, 2.2).model_copy(
            update={"terminal_class_id": "ĐIỂM-001"}
        ),
        placed(3, "switch", "IfcSwitchingDevice", "W" * 22, 1.25),
    ]
    first, again = build(devices), build(list(reversed(devices)))
    assert first.context_id == again.context_id and first == again
    assert first.context_id.startswith("ctx-panels-")
    by_id = {d.device_id: d for d in first.devices}
    assert by_id[devices[1].device_id].circuit_group == "Chiếu sáng"
    assert by_id[devices[1].device_id].space_type == "sanh"
    assert [(m.entity_id, m.field, m.source) for m in first.missing_data] == [
        (devices[0].device_id, "circuit_group", "playbook")
    ]
    assert {p.code for p in first.parameters} >= {"HE_SO_DONG_THOI_TU_TONG", "CAO_DO_DAY_TU_M"}
    # Đổi thiết bị → context mới.
    assert build(devices[1:]).context_id != first.context_id


def test_missing_power_comes_from_survey_option_then_socket_parameter():
    """M20: ổ chuyên dụng lấy công suất lựa chọn bảng hỏi; ổ chung lấy theo ổ đơn/đôi."""
    from contracts.playbook import DesignParameter, SupplyRule, SurveyOption
    from tools.phase2.panel_context import device_power

    def param(code, value):
        return DesignParameter(
            code=code,
            group="phan_mach",
            value_num=value,
            value_text=None,
            unit="W",
            description=code,
            standard_ref=None,
            verification_status="Cần xác minh",
        )

    rule = SupplyRule(
        rule_id="CD-MAY-GIAT",
        device_code="may_giat",
        device_name="Máy giặt",
        purpose="may_giat",
        connection="o_cam",
        method="canh_moc",
        terminal_class_id="ĐIỂM-010",
        arrangement="mot_ben",
        wall_side="gan_nhat",
        offset_m=0.3,
        height_m=1.2,
        socket="don",
        waterproof=True,
        dedicated_circuit=True,
        skip_clearance=False,
        requirement_refs=["P.thiet_bi_khac:may_giat"],
        verification_status="Cần xác minh",
    )
    option = SurveyOption(
        question_id="P.thiet_bi_khac",
        value="may_giat",
        label="Máy giặt",
        order=70,
        item_no=None,
        load_class_id="TẢI-010",
        p_w=2000.0,
        phases=1,
        max_area_m2=None,
        room_keywords=[],
        verification_status="Cần xác minh",
    )
    base = snapshot()
    snap = base.model_copy(
        update={
            "supply_rules": [rule],
            "survey_options": [option],
            "parameters": {
                **base.parameters,
                "CONG_SUAT_O_CAM_DON_W": param("CONG_SUAT_O_CAM_DON_W", 144),
                "CONG_SUAT_O_CAM_DOI_W": param("CONG_SUAT_O_CAM_DOI_W", 300),
            },
        }
    )
    outlet = placed(1, "outlet", "IfcOutlet", "W" * 22, 0.4)

    def socket(kind, rule_id=None, p_w=None):
        props = {"outlet": {"rule": rule_id, "socket": kind}}
        return outlet.model_copy(update={"properties": props, "p_w": p_w})

    assert device_power(socket("don", "CD-MAY-GIAT"), snap) == (
        2000.0,
        "lua_chon_khao_sat:P.thiet_bi_khac:may_giat",
    )
    assert device_power(socket("doi"), snap) == (300.0, "tham_so_thiet_ke:CONG_SUAT_O_CAM_DOI_W")
    assert device_power(socket("don"), snap) == (144.0, "tham_so_thiet_ke:CONG_SUAT_O_CAM_DON_W")
    assert device_power(socket("doi", p_w=50.0), snap) == (50.0, None)  # đã có công suất thì giữ
    assert device_power(socket("doi"), base) == (None, None)  # thiếu tham số: không đoán
