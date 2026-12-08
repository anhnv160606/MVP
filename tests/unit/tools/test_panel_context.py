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
