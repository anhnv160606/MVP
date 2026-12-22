"""Tóm tắt dữ liệu đã ghim của mỗi stage cho host AI (docs/mcp-architecture.md §4).

Chỉ trả **dữ liệu**: cách làm việc nằm trong ``plugin/skills/``. Chi tiết hình học lấy qua tool.
"""

from collections.abc import Mapping
from typing import Any

from contracts.panels import PanelDesignContext
from contracts.placement import PlacementPayload


def room_index(service: Any) -> list[list[Any]]:
    """Danh sách phòng gọn: [space_id, tên, tầng, diện tích m²]."""
    storeys = {s.storey_id: s.name for s in service.reader.storeys()}
    return [
        [
            space.space_id,
            space.long_name or space.name,
            storeys.get(space.storey_id),
            round(space.area_m2 or 0.0, 1),
        ]
        for space in sorted(
            service.spaces(), key=lambda s: (storeys.get(s.storey_id) or "", s.space_id)
        )
    ]


MAX_BRIEF_ANSWERS = 300


def device_brief(
    state: dict,
    payload: PlacementPayload,
    rooms: list[list[Any]],
    feedback: str = "",
    answers: Mapping[tuple[str, str | None], Any] | None = None,
) -> dict[str, Any]:
    """Stage ``devices`` (M12): kết quả lượt chạy bốn engine theo phòng, việc engine không làm được và
    ghi chú cho kỹ sư. Chi tiết từng thiết bị lấy qua ``placement_get_draft``."""
    counts: dict[str, dict[str, int]] = {}
    for device in payload.devices:
        room = counts.setdefault(device.space_id, {})
        room[device.device_type] = room.get(device.device_type, 0) + 1
    return {
        "project_id": state["project_id"],
        "rooms_columns": ["space_id", "name", "storey", "area_m2", "devices"],
        "rooms": [[*row, counts.get(row[0], {})] for row in rooms],
        "unplaced_requirements": payload.unplaced,
        "engine_notes": [n.message for n in payload.engine_notes],
        # V6: câu trả lời bảng hỏi đã nộp (câu, phòng hoặc null = cả nhà, giá trị) để host AI không
        # hỏi lại kỹ sư, và không gợi ý nộp lại bảng hỏi (làm mất hiệu lực bản nháp các bước sau)
        "questionnaire_answers_columns": ["question_id", "space_id", "value"],
        "questionnaire_answers": [
            [question, scope, value]
            for (question, scope), value in sorted(
                (answers or {}).items(), key=lambda kv: (kv[0][0], kv[0][1] or "")
            )
        ][:MAX_BRIEF_ANSWERS],
        "current_plan": state.get("plan"),
        "engineer_feedback": feedback,
    }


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
