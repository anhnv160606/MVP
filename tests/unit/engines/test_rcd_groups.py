"""F013: ``group_rcd`` (engines/circuits/rcd_groups.py) và tool ``panel_group_rcd``."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from contracts.panels import GroupRcdInput
from contracts.playbook import RcdRule
from engines.circuits.common import PlaybookBlocked
from engines.circuits.rcd_groups import group_rcd
from tests.unit.engines.panel_context import T1, circuit, context, device, panel, param
from tools.phase2.circuits import PanelCircuitTools


def rcd_rule(rule_id, group, space, requirement, impl="shared_rccb", priority=10, idn=30):
    return RcdRule(
        rule_id=rule_id,
        circuit_group=group,
        space_type=space,
        requirement=requirement,
        idn_ma=idn,
        rcd_type="A",
        implementation=impl,
        priority=priority,
        verification_status="Cần xác minh",
    )


RULES = [
    rcd_rule("RCD-OC", "Ổ cắm", None, "bat_buoc"),
    rcd_rule("RCD-WC", None, "wc", "bat_buoc", impl="per_circuit_rcbo", priority=20, idn=10),
    rcd_rule("RCD-CS", "Chiếu sáng", None, "khong"),
    rcd_rule("RCD-CS-WC", "Chiếu sáng", "wc", "khuyen_nghi", priority=20),
]


def _ctx(max_rccb: float | None = 2):
    devices = [device(n, T1, 0.0, 0.0) for n in range(1, 5)]
    devices.append(device(5, T1, 0.0, 0.0).model_copy(update={"space_type": "wc"}))
    light = device(6, T1, 0.0, 0.0, group="Chiếu sáng")
    devices.append(light.model_copy(update={"space_type": "wc"}))
    params = [param("SO_MACH_TOI_DA_MOI_RCCB", max_rccb)] if max_rccb is not None else []
    return context(devices=devices).model_copy(update={"rcd_rules": RULES, "parameters": params})


def _circuits():
    return [
        circuit(1, device_ids=("dev-001",)),
        circuit(2, device_ids=("dev-002",)),
        circuit(3, device_ids=("dev-003", "dev-004")),
        circuit(4, device_ids=("dev-005",)),  # ổ cắm WC: RCBO 10 mA (ưu tiên cao hơn)
        circuit(5, device_ids=("dev-006",), group="Chiếu sáng", kind="lighting"),
        circuit(6, kind="spare", group="Dự phòng"),
    ]


def test_shared_rccb_groups_respect_max_circuits_and_rcbo_is_separate():
    output, notes = group_rcd(_ctx(), GroupRcdInput(circuits=_circuits(), panels=[panel("P")]))
    groups = [(g.implementation, g.circuit_ids, g.required_idn_ma) for g in output.rcd_groups]
    assert groups == [
        ("shared_rccb", ["c-P-01", "c-P-02"], 30),
        ("shared_rccb", ["c-P-03"], 30),
        ("per_circuit_rcbo", ["c-P-04"], 10),
    ]
    assert [g.name.split(" ")[0] for g in output.rcd_groups] == ["RCD1", "RCD2", "RCD3"]
    assert output.rcd_groups[2].rule_ids == ["RCD-WC"]
    by_id = {c.circuit_id: c.rcd_group_id for c in output.circuits}
    assert by_id["c-P-01"] == by_id["c-P-02"] == output.rcd_groups[0].rcd_group_id
    assert by_id["c-P-05"] is None and by_id["c-P-06"] is None  # khuyến nghị / dự phòng
    assert len(notes) == 1 and "RCD-CS-WC" in notes[0]


def test_deterministic_ids():
    request = GroupRcdInput(circuits=_circuits(), panels=[panel("P")])
    first, _ = group_rcd(_ctx(), request)
    second, _ = group_rcd(_ctx(), request)
    assert first == second


def test_missing_max_circuits_parameter_blocks():
    request = GroupRcdInput(circuits=_circuits(), panels=[panel("P")])
    with pytest.raises(PlaybookBlocked):
        group_rcd(_ctx(max_rccb=None), request)
    result = PanelCircuitTools(_ctx(max_rccb=None)).panel_group_rcd(_circuits(), [panel("P")])
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert result.missing_data[0].entity_id == "SO_MACH_TOI_DA_MOI_RCCB"


def test_only_rcbo_does_not_need_rccb_parameter():
    circuits = [circuit(4, device_ids=("dev-005",))]
    request = GroupRcdInput(circuits=circuits, panels=[panel("P")])
    output, _ = group_rcd(_ctx(max_rccb=None), request)
    assert [g.implementation for g in output.rcd_groups] == ["per_circuit_rcbo"]
