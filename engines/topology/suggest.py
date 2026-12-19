"""Đề xuất cây cấp điện (docs/architecture.md §11.4 ``panel_suggest_topology``).

Engine thuần, tất định. Ba mode:

- ``centralized``: một tủ tổng cấp mọi tầng.
- ``per_storey``: tủ tổng + tủ tầng cho mỗi tầng có tải; tầng đặt tủ tổng dùng chung tủ tổng khi
  tham số playbook ``TU_TONG_KIEM_TU_TANG`` là true.
- ``service_groups``: như ``per_storey`` + một tủ ``sub`` cho mỗi nhóm dịch vụ (theo
  ``circuit_group``).

Tủ chưa có vị trí (``location=None``); kích thước dự kiến lấy từ ``panel_envelopes``. Tọa độ dùng để
tính ``metrics`` là tâm tải (Ptt, thiếu thì Pb) của thiết bị do tủ cấp trực tiếp.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Sequence
from typing import Literal

from contracts.common import EntityMeta, MissingData, PhaseName, Point3, canonical_hash
from contracts.panels import (
    Feeder,
    Panel,
    PanelDesignContext,
    ServiceGroupSpec,
    SuggestTopologyInput,
    SuggestTopologyOutput,
    TopologyOption,
)
from contracts.playbook import DesignParameter, PanelEnvelope
from contracts.project import Storey
from engines.load.summary import (
    DeviceLoad,
    dedupe_missing,
    design_current_a,
    device_loads,
    load_center,
    sum_or_none,
)

PANEL_NAMESPACE = uuid.UUID("6f1d2a4e-9c3b-5e7f-8a1d-2b4c6e8f0a13")
MAIN_COMBINES_STOREY = "TU_TONG_KIEM_TU_TANG"
MODES = ("centralized", "per_storey", "service_groups")
_MAIN = "main"
_TRUE_TEXT = {"true", "1", "yes", "co", "có"}
_FALSE_TEXT = {"false", "0", "no", "khong", "không"}


class TopologyBlocked(Exception):
    """Thiếu dữ liệu chặn việc dựng cây (playbook/IFC); kèm ``missing_data``."""

    def __init__(self, missing: list[MissingData]):
        super().__init__("; ".join(f"{m.field}: {m.reason}" for m in missing))
        self.missing = missing


def topology_id(project_id: str, kind: str, key: str) -> str:
    return str(uuid.uuid5(PANEL_NAMESPACE, f"{project_id}:{kind}:{key}"))


def _bool_parameter(parameters: Sequence[DesignParameter], code: str) -> bool | None:
    for parameter in parameters:
        if parameter.code != code:
            continue
        if parameter.value_text is not None:
            text = parameter.value_text.strip().lower()
            if text in _TRUE_TEXT:
                return True
            if text in _FALSE_TEXT:
                return False
        if parameter.value_num is not None:
            return parameter.value_num != 0
    return None


def envelope_for(
    envelopes: Sequence[PanelEnvelope], role: str, phases: int, mounting: str | None = None
) -> PanelEnvelope | None:
    """Khớp (vai trò, số pha) và kiểu lắp khi có chỉ định; còn nhiều thì lấy kích thước lớn nhất
    (bảo thủ cho vị trí)."""
    matches = [e for e in envelopes if e.panel_role == role and e.phases == phases]
    matches = [e for e in matches if e.mounting == mounting] or matches
    if not matches:
        return None
    return max(
        matches,
        key=lambda e: (
            e.dimensions_m.width_m * e.dimensions_m.height_m * e.dimensions_m.depth_m,
            e.mounting,
        ),
    )


def _main_storey(storeys: Sequence[Storey]) -> Storey:
    """Tầng đặt tủ tổng: tầng có cao độ gần ±0,00 nhất (tầng trệt), hòa thì tầng thấp hơn."""
    return min(storeys, key=lambda s: (abs(s.elevation_m), s.elevation_m, s.storey_id))


def _distance(a: Point3, b: Point3) -> float:
    return math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))


def _validate_groups(mode: str, groups: Sequence[ServiceGroupSpec]) -> dict[str, str]:
    if mode != "service_groups":
        if groups:
            raise ValueError("service_groups chỉ dùng với mode 'service_groups'")
        return {}
    if not groups:
        raise ValueError("mode 'service_groups' cần ít nhất một nhóm dịch vụ")
    owner: dict[str, str] = {}
    names: set[str] = set()
    for group in groups:
        if group.name in names:
            raise ValueError(f"Tên nhóm dịch vụ trùng: {group.name}")
        names.add(group.name)
        for circuit_group in group.circuit_groups:
            if circuit_group in owner:
                raise ValueError(f"Nhóm mạch '{circuit_group}' thuộc nhiều nhóm dịch vụ")
            owner[circuit_group] = group.name
    return owner


def suggest_topology(
    context: PanelDesignContext, request: SuggestTopologyInput
) -> tuple[SuggestTopologyOutput, list[MissingData]]:
    """Dựng một phương án cây cấp điện. Trả (output, missing_data mức thiết bị).

    ``TopologyBlocked`` khi thiếu dữ liệu chặn (tầng, envelope, tham số playbook);
    ``ValueError`` khi đầu vào nhóm dịch vụ sai.
    """
    mode = request.mode
    group_owner = _validate_groups(mode, request.service_groups)
    loads, missing = device_loads(context.devices, context.circuit_rules)
    blocking: list[MissingData] = []

    if not context.storeys:
        raise TopologyBlocked(
            [
                MissingData(
                    entity_type="building",
                    field="storeys",
                    source="ifc",
                    reason="Mô hình không có tầng (IfcBuildingStorey)",
                )
            ]
        )
    storeys = {s.storey_id: s for s in context.storeys}
    order = {
        s.storey_id: i
        for i, s in enumerate(sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id)))
    }
    main_storey = _main_storey(context.storeys)
    for load in loads:
        if load.device.storey_id not in storeys:
            blocking.append(
                MissingData(
                    entity_type="device",
                    entity_id=load.device.device_id,
                    field="storey_id",
                    source="upstream",
                    reason="Thiết bị thuộc tầng không có trong ngữ cảnh",
                )
            )
    loaded_storeys = sorted(
        {load.device.storey_id for load in loads if load.device.storey_id in storeys},
        key=order.__getitem__,
    )

    combine: bool | None = None
    needs_combine = mode != "centralized" and any(
        load.device.storey_id == main_storey.storey_id
        and load.device.circuit_group not in group_owner
        for load in loads
    )
    if needs_combine:
        combine = _bool_parameter(context.parameters, MAIN_COMBINES_STOREY)
        if combine is None:
            blocking.append(
                MissingData(
                    entity_type="design_parameter",
                    entity_id=MAIN_COMBINES_STOREY,
                    field="value_text",
                    source="playbook",
                    reason="Thiếu tham số tủ tổng kiêm tủ tầng (tham_so_thiet_ke)",
                )
            )

    # --- gán thiết bị → khóa tủ ---------------------------------------------------------------
    def panel_key(load: DeviceLoad) -> str:
        device = load.device
        if mode == "centralized":
            return _MAIN
        group = group_owner.get(device.circuit_group or "")
        if group is not None:
            return f"sub:{group}"
        if combine and device.storey_id == main_storey.storey_id:
            return _MAIN
        return f"storey:{device.storey_id}"

    assigned: dict[str, list[DeviceLoad]] = {}
    for load in loads:
        if load.device.storey_id in storeys:
            assigned.setdefault(panel_key(load), []).append(load)

    keys = [_MAIN]
    keys += [f"storey:{s}" for s in loaded_storeys if f"storey:{s}" in assigned]
    keys += [f"sub:{g.name}" for g in request.service_groups if f"sub:{g.name}" in assigned]

    supply_phases = context.supply.phases
    phases: list[PhaseName] = ["L1", "L2", "L3"] if supply_phases == 3 else ["L1"]
    envelopes: dict[str, PanelEnvelope] = {}
    for role in sorted({_role(k) for k in keys}):
        found = envelope_for(context.panel_envelopes, role, supply_phases)
        if found is None:
            blocking.append(
                MissingData(
                    entity_type="panel_envelope",
                    entity_id=f"{role}/{supply_phases}P",
                    field="dimensions_m",
                    source="playbook",
                    reason="Playbook chưa có kích thước tủ dự kiến cho vai trò/số pha này",
                )
            )
        else:
            envelopes[role] = found
    if blocking:
        raise TopologyBlocked(dedupe_missing(blocking))

    project_id = context.source_refs.project_id
    playbook_revision = context.source_refs.playbook_revision
    ids = {key: topology_id(project_id, "panel", key) for key in keys}

    def meta(kind: str, key: str, device_ids: Iterable[str]) -> EntityMeta:
        fingerprint = canonical_hash(
            {
                "kind": kind,
                "key": key,
                "mode": mode,
                "playbook_revision": playbook_revision,
                "model_revision": context.source_refs.model_revision,
                "device_ids": sorted(device_ids),
            }
        )
        return EntityMeta(origin="rule", inputs_fingerprint=fingerprint, updated_in_version=1)

    # thiết bị phía hạ lưu của mỗi tủ (tủ tổng = mọi thiết bị)
    downstream: dict[str, list[DeviceLoad]] = {
        key: list(loads) if key == _MAIN else assigned[key] for key in keys
    }

    panels: list[Panel] = []
    for key in keys:
        direct = assigned.get(key, [])
        role = _role(key)
        if role == "main":
            storey = main_storey
            name = "TĐT"
        elif role == "storey":
            storey = storeys[key.split(":", 1)[1]]
            name = f"TĐ-{storey.name}"
        else:
            storey = storeys[_dominant_storey(direct, order)]
            name = f"TĐ-{key.split(':', 1)[1]}"
        served = sorted({x.device.storey_id for x in direct}, key=order.__getitem__)
        panels.append(
            Panel(
                panel_id=ids[key],
                name=name,
                role=role,
                storey_id=storey.storey_id,
                served_storey_ids=served,
                phases=phases,
                envelope_m=envelopes[role].dimensions_m,
                location=None,
                meta=meta("panel", key, (x.device.device_id for x in direct)),
            )
        )
    by_key = dict(zip(keys, panels, strict=True))

    feeders: list[Feeder] = []
    for key in keys:
        items = downstream[key]
        p_installed = sum(x.p_installed_w for x in items if x.p_installed_w is not None)
        p_demand = sum_or_none(x.p_demand_w for x in items)
        s_demand = sum_or_none(x.s_demand_va for x in items)
        upstream = None if key == _MAIN else ids[_MAIN]
        upstream_name = "Nguồn" if upstream is None else by_key[_MAIN].name
        feeders.append(
            Feeder(
                feeder_id=topology_id(project_id, "feeder", key),
                name=f"{upstream_name} → {by_key[key].name}",
                upstream_panel_id=upstream,
                downstream_panel_id=ids[key],
                phases=phases,
                p_installed_w=p_installed,
                simultaneity_factor=None,  # hệ số đồng thời tủ: xác định ở bước tính dòng
                p_demand_w=p_demand,
                power_factor=(
                    p_demand / s_demand
                    if p_demand is not None and s_demand is not None and s_demand > 0
                    else None
                ),
                ib_a=design_current_a(s_demand, context.supply),
                meta=meta("feeder", key, (x.device.device_id for x in items)),
            )
        )

    storey_to_panel: dict[str, str] = {}
    for storey_id in loaded_storeys:
        if mode == "centralized" or (combine and storey_id == main_storey.storey_id):
            storey_to_panel[storey_id] = ids[_MAIN]
        elif f"storey:{storey_id}" in assigned:
            storey_to_panel[storey_id] = ids[f"storey:{storey_id}"]

    metrics = _metrics(keys, assigned, downstream, feeders)
    rationale = _rationale(mode, main_storey, combine, keys, request.service_groups, assigned)
    output = SuggestTopologyOutput(
        option=TopologyOption(
            mode=mode,
            panels=panels,
            feeders=feeders,
            storey_to_panel=storey_to_panel,
            rationale=rationale,
            metrics=metrics,
        ),
        alternatives_hint=[
            f"Gọi lại với mode='{other}' và so sánh metrics" for other in MODES if other != mode
        ],
    )
    return output, missing


def _role(key: str) -> Literal["main", "storey", "sub"]:
    if key == _MAIN:
        return "main"
    return "storey" if key.startswith("storey:") else "sub"


def _dominant_storey(items: Sequence[DeviceLoad], order: dict[str, int]) -> str:
    """Tầng có tổng trọng số tải lớn nhất (hòa → tầng thấp hơn)."""
    weights: dict[str, float] = {}
    for item in items:
        weights[item.device.storey_id] = weights.get(item.device.storey_id, 0.0) + (
            item.center_weight_w or 0.0
        )
    return min(weights, key=lambda s: (-weights[s], order[s]))


def _metrics(
    keys: Sequence[str],
    assigned: dict[str, list[DeviceLoad]],
    downstream: dict[str, list[DeviceLoad]],
    feeders: Sequence[Feeder],
) -> dict[str, float]:
    metrics: dict[str, float] = {
        "panel_count": float(len(keys)),
        "feeder_count": float(len(feeders)),
    }
    points: dict[str, Point3] = {}
    for key in keys:
        center = load_center(assigned.get(key, [])) or load_center(downstream[key])
        if center is not None:
            points[key] = center[0]
    if _MAIN not in points:
        return metrics  # không có trọng số tải → không ước lượng chiều dài
    final_length = 0.0
    for key, items in assigned.items():
        point = points.get(key)
        if point is not None:
            final_length += sum(_distance(x.device.position_m, point) for x in items)
    feeder_length = sum(
        _distance(points[_MAIN], points[key]) for key in keys if key != _MAIN and key in points
    )
    metrics["feeder_length_est_m"] = feeder_length
    metrics["final_circuit_length_est_m"] = final_length
    metrics["total_length_est_m"] = feeder_length + final_length
    demands = [f.p_demand_w for f in feeders if f.upstream_panel_id is not None]
    if demands and all(d is not None for d in demands):
        metrics["max_sub_feeder_p_demand_w"] = max(d for d in demands if d is not None)
    return metrics


def _rationale(
    mode: str,
    main_storey: Storey,
    combine: bool | None,
    keys: Sequence[str],
    groups: Sequence[ServiceGroupSpec],
    assigned: dict[str, list[DeviceLoad]],
) -> list[str]:
    lines = [f"Tủ tổng đặt ở tầng {main_storey.name} (cao độ gần ±0,00 nhất, gần điểm đấu nối)."]
    if mode == "centralized":
        lines.append("Một tủ tổng cấp trực tiếp mọi mạch cuối của tất cả các tầng.")
        return lines
    storey_count = sum(1 for k in keys if k.startswith("storey:"))
    lines.append(f"{storey_count} tủ tầng cấp từ tủ tổng qua feeder riêng.")
    if combine is True:
        lines.append(f"Tủ tổng kiêm tủ tầng {main_storey.name} ({MAIN_COMBINES_STOREY}=true).")
    elif combine is False:
        lines.append(f"Tầng {main_storey.name} có tủ tầng riêng ({MAIN_COMBINES_STOREY}=false).")
    for group in groups:
        key = f"sub:{group.name}"
        if key in assigned:
            lines.append(
                f"Tủ dịch vụ '{group.name}' cấp nhóm mạch {', '.join(group.circuit_groups)} "
                f"({len(assigned[key])} thiết bị)."
            )
        else:
            lines.append(f"Nhóm dịch vụ '{group.name}' không có thiết bị → không tạo tủ.")
    return lines
