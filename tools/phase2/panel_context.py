"""Dựng ``PanelDesignContext`` (docs/architecture.md §11.2) — hàm thuần, không I/O.

Nguồn: approved ``devices`` (``PlacementPayload``), tầng + loại phòng của model kiến trúc, nguồn cấp
đã ghim trong ``project_state`` và snapshot playbook. ``context_id`` là hash nội dung → cùng đầu
vào cho cùng context (RPC ``context_register`` idempotent).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from contracts.common import MissingData, SourceRefs, canonical_hash
from contracts.panels import LoadDevice, PanelDesignContext
from contracts.placement import PlacedDevice
from contracts.playbook import PanelLocationRule, PlaybookSnapshot, RcdRule, SupplyProfile
from contracts.project import Storey
from engines.terminals.points import serves_of
from engines.validation.placements import OUTLET_PROPERTY, SUPPLY_PROPERTY
from ifc_engine.reader import space_type_label


def _same_label[R: (RcdRule, PanelLocationRule)](rule: R) -> R:
    if not rule.space_type:
        return rule
    return rule.model_copy(update={"space_type": space_type_label(rule.space_type)})


def circuit_group_for(device: PlacedDevice, snapshot: PlaybookSnapshot) -> str | None:
    """``lop_dau_cuoi.nhom_mach`` của lớp đầu cuối; không có lớp đầu cuối thì lấy lớp đầu cuối
    **duy nhất** của lớp phụ tải. Công tắc (không cấp nguồn) không có nhóm mạch."""
    if not device.requires_supply:
        return None
    terminals = snapshot.terminal_classes
    if device.terminal_class_id is not None:
        match = next(
            (t for t in terminals if t.terminal_class_id == device.terminal_class_id), None
        )
        return match.circuit_group if match else None
    if device.load_class_id is None:
        return None
    groups = {t.circuit_group for t in terminals if t.load_class_id == device.load_class_id}
    return groups.pop() if len(groups) == 1 else None


def shared_circuits(devices: Sequence[PlacedDevice]) -> dict[str, str]:
    """Bộ điều hòa đi chung một mạch (M13): {điểm chờ theo sau → điểm chờ dẫn mạch}. Một dàn nóng – một dàn
    lạnh: theo dàn lạnh. Multi: các dàn lạnh theo dàn nóng."""
    points = {served: d for d in devices if (served := serves_of(d)) is not None}
    leaders: dict[str, str] = {}
    for served, point in sorted(points.items()):
        partners = sorted(i for i in point.linked_device_ids if i in points)
        if len(partners) > 1:
            leaders.update({points[p].device_id: point.device_id for p in partners})
        elif len(partners) == 1:
            back = [i for i in points[partners[0]].linked_device_ids if i in points]
            if back == [served]:
                other = points[partners[0]]
                # Thiết bị mang yêu cầu bảng hỏi (dàn lạnh) dẫn mạch; không có thì theo id.
                key = (point.requirement_id is None, point.device_id)
                if key > (other.requirement_id is None, other.device_id):
                    leaders[point.device_id] = other.device_id
    return leaders


SOCKET_POWER = {"don": "CONG_SUAT_O_CAM_DON_W", "doi": "CONG_SUAT_O_CAM_DOI_W"}


def device_power(
    device: PlacedDevice, snapshot: PlaybookSnapshot
) -> tuple[float | None, str | None]:
    """Công suất dùng để phân mạch (M20). Thiết bị có công suất thì giữ nguyên. Thiếu thì lấy, theo thứ
    tự: công suất của lựa chọn bảng hỏi cùng thiết bị (``lua_chon_khao_sat.cong_suat_w``, qua
    ``thiet_bi_cap_dien.nguon_yeu_cau``), rồi công suất ổ đơn/đôi trong ``tham_so_thiet_ke``.
    Trả (công suất, nguồn); không có nguồn nào thì (None, None)."""
    if device.p_w is not None or not device.requires_supply:
        return device.p_w, None
    props = device.properties
    info = {
        **(props.get(OUTLET_PROPERTY) if isinstance(props.get(OUTLET_PROPERTY), dict) else {}),
        **(props.get(SUPPLY_PROPERTY) if isinstance(props.get(SUPPLY_PROPERTY), dict) else {}),
    }
    rule = next((r for r in snapshot.supply_rules if r.rule_id == info.get("rule")), None)
    options = {(o.question_id, o.value): o.p_w for o in snapshot.survey_options}
    for ref in sorted(rule.requirement_refs) if rule else []:
        question, _, value = ref.partition(":")
        if (power := options.get((question, value))) is not None:
            return power, f"lua_chon_khao_sat:{ref}"
    code = SOCKET_POWER.get(str(info.get("socket"))) if device.device_type == "outlet" else None
    found = snapshot.parameters.get(code) if code else None
    if code and found is not None and found.value_num is not None:
        return float(found.value_num), f"tham_so_thiet_ke:{code}"
    return None, None


def build_panel_design_context(
    *,
    source_refs: SourceRefs,
    supply: SupplyProfile,
    devices: Sequence[PlacedDevice],
    storeys: Sequence[Storey],
    space_types: Mapping[str, str | None],
    snapshot: PlaybookSnapshot,
) -> PanelDesignContext:
    missing: list[MissingData] = []
    loads: list[LoadDevice] = []
    leaders = shared_circuits(devices)
    # Công tắc điều khiển máy (quạt hút, bình nóng lạnh): mạch nằm ở điểm chờ của máy (M15).
    points = {served: d.device_id for d in devices if (served := serves_of(d)) is not None}
    for device in sorted(devices, key=lambda d: d.device_id):
        group = circuit_group_for(device, snapshot)
        power, source = device_power(device, snapshot)
        if device.requires_supply and group is None:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="circuit_group",
                    source="playbook",
                    reason="Không xác định được nhóm mạch (lop_dau_cuoi.nhom_mach) của thiết bị",
                )
            )
        loads.append(
            LoadDevice(
                device_id=device.device_id,
                ifc_global_id=device.ifc_global_id,
                space_id=device.space_id,
                space_type=space_types.get(device.space_id),
                storey_id=device.storey_id,
                position_m=device.position_m,
                requires_supply=device.requires_supply,
                load_class_id=device.load_class_id,
                terminal_class_id=device.terminal_class_id,
                circuit_group=group,
                p_w=power,
                p_w_source=source,
                power_factor=device.power_factor,
                phases_required=device.phases_required,
                dedicated_circuit=device.dedicated_circuit,
                controls_device_ids=[points.get(i, i) for i in device.controls_device_ids],
                circuit_with_device_id=leaders.get(device.device_id),
            )
        )
    body = {
        "source_refs": source_refs,
        "supply": supply,
        "devices": loads,
        "storeys": sorted(storeys, key=lambda s: (s.elevation_m, s.storey_id)),
        "circuit_rules": snapshot.circuit_rules,
        # Playbook ghi "Nhà vệ sinh", ``Space.space_type`` là "nha_ve_sinh": đưa về cùng một nhãn (M20).
        "rcd_rules": [_same_label(r) for r in snapshot.rcd_rules],
        "panel_location_rules": [_same_label(r) for r in snapshot.panel_location_rules],
        "space_labels": {
            space_type_label(r.space_type): r.space_type
            for r in (*snapshot.rcd_rules, *snapshot.panel_location_rules)
            if r.space_type
        },
        "panel_envelopes": snapshot.panel_envelopes,
        "parameters": sorted(snapshot.parameters.values(), key=lambda p: p.code),
        "missing_data": missing,
    }
    context_id = "ctx-panels-" + canonical_hash(body)[:32]
    return PanelDesignContext(context_id=context_id, **body)
