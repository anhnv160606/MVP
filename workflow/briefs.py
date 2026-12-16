"""Tóm tắt dữ liệu đã ghim của mỗi stage cho host AI (docs/mcp-architecture.md §4).

Chỉ trả **dữ liệu**: cách làm việc nằm trong ``plugin/skills/``. Chi tiết hình học lấy qua tool.
"""

from typing import Any

from contracts.panels import PanelDesignContext
from tools.phase1.lighting_tools import LightingTools


def _light_count(lighting: Any, space_id: str) -> int | None:
    """Số đèn tính được (F038) của phòng; None khi hình học phòng không đọc được."""
    try:
        return lighting.room(space_id).luminaire_count or 0
    except ValueError:
        return None


def room_index(
    service: Any, lighting: Any = None, skip_requirements: set[str] | None = None
) -> list[list[Any]]:
    """Danh sách phòng gọn cho brief devices:
    [space_id, tên, tầng, diện tích m², số đèn tính được, số yêu cầu bảng hỏi].

    Số đèn cho AI thấy phòng không có yêu cầu bảng hỏi (phòng khách, gian thờ...) vẫn cần
    đèn/công tắc; trước đây AI bỏ qua phòng có ``requirements = 0``. ``skip_requirements``: yêu cầu
    engine/kỹ sư xử lý (ổ cắm F046; điều hòa, bình nóng lạnh, quạt hút F051) không đếm.
    """
    lighting = lighting or LightingTools(service)
    storeys = {s.storey_id: s.name for s in service.reader.storeys()}
    counts: dict[str, int] = {}
    for requirement in service.requirements:
        if requirement.space_id and requirement.requirement_id not in (skip_requirements or ()):
            counts[requirement.space_id] = counts.get(requirement.space_id, 0) + 1
    rows = []
    for space in sorted(
        service.spaces(), key=lambda s: (storeys.get(s.storey_id) or "", s.space_id)
    ):
        rows.append(
            [
                space.space_id,
                space.long_name or space.name,
                storeys.get(space.storey_id),
                round(space.area_m2 or 0.0, 1),
                _light_count(lighting, space.space_id),
                counts.get(space.space_id, 0),
            ]
        )
    return rows


def device_brief(
    state: dict,
    load_context: dict,
    feedback: str = "",
    rooms: list[list[Any]] | None = None,
    engine_loads: set[str] | None = None,
) -> dict[str, Any]:
    """Stage ``devices``: danh sách phòng gọn; chi tiết từng phòng lấy qua ``devices_get_room_brief``."""
    unallocated = [
        {k: r.get(k) for k in ("requirement_id", "load_class_id", "count")}
        for r in load_context.get("unallocated", [])
        if r.get("load_class_id") not in (engine_loads or ())  # F051: engine/kỹ sư xử lý
    ]
    context = {
        "project_id": state["project_id"],
        "rooms_columns": ["space_id", "name", "storey", "area_m2", "lights", "requirements"],
        "rooms": rooms or [],
        "unallocated_requirements": unallocated,
        "current_plan": state.get("plan"),
        "engineer_feedback": feedback,
    }
    return context


def panel_brief(state: dict, context: PanelDesignContext, feedback: str = "") -> dict[str, Any]:
    """Stage ``panels``: tóm tắt ngữ cảnh đã ghim; chi tiết lấy qua tool."""
    counts: dict[str, dict[str, int]] = {}
    for device in context.devices:
        if device.requires_supply:
            group = device.circuit_group or "?"
            per_storey = counts.setdefault(device.storey_id, {})
            per_storey[group] = per_storey.get(group, 0) + 1
    summary = {
        "project_id": state["project_id"],
        "model_revision": state["model_revision"],
        "context_id": context.context_id,
        "supply": context.supply.model_dump(
            mode="json",
            include={"supply_profile_id", "phases", "u0_v", "un_v", "earthing_system"},
        ),
        "storeys": [s.model_dump(mode="json") for s in context.storeys],
        "devices_per_storey_and_circuit_group": counts,
        "missing_data": [m.model_dump(mode="json") for m in context.missing_data[:50]],
        "current_plan": state.get("plan"),
        "engineer_feedback": feedback,
    }
    return summary


def routing_brief(state: dict, plan: dict, feedback: str = "") -> dict[str, Any]:
    """Stage ``routing``: tóm tắt phương án tủ đã duyệt; hình học lấy qua tool."""
    summary = {
        "project_id": state["project_id"],
        "model_revision": state["model_revision"],
        "panels": [
            {k: p.get(k) for k in ("panel_id", "name", "role", "storey_id")}
            for p in plan.get("panels", [])
        ],
        "feeders": [
            {k: f.get(k) for k in ("feeder_id", "name", "upstream_panel_id", "downstream_panel_id")}
            for f in plan.get("feeders", [])
        ],
        "circuits": len(plan.get("circuits", [])),
        "current_plan": state.get("plan"),
        "engineer_feedback": feedback,
    }
    return summary


def sizing_brief(state: dict, draft: dict, feedback: str = "") -> dict[str, Any]:
    """Stage ``sizing``: tóm tắt draft engine vừa lưu; chi tiết lấy qua tool."""
    payload = draft.get("payload") or {}
    validation = draft.get("validation") or {}
    severities: dict[str, int] = {}
    for issue in validation.get("issues", []):
        severities[issue["severity"]] = severities.get(issue["severity"], 0) + 1
    summary = {
        "project_id": state["project_id"],
        "model_revision": state["model_revision"],
        "plan": {k: draft.get(k) for k in ("plan_id", "version", "review_status")},
        "lines": len(payload.get("lines", [])),
        "panels": len(payload.get("panel_selections", [])),
        "containments": len(payload.get("containment_sizings", [])),
        "unresolved": [
            {k: i.get(k) for k in ("code", "severity", "entity_type", "entity_id", "message")}
            for i in payload.get("unresolved", [])[:30]
        ],
        "validation_valid": validation.get("valid"),
        "issues_per_severity": dict(sorted(severities.items())),
        "engineer_feedback": feedback,
    }
    return summary
