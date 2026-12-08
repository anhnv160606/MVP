"""``questionnaire_create_custom_device`` — system (docs/architecture.md §9.4).

Thiết bị tùy chỉnh lưu ở ``project_custom_devices``; ``PlaybookRepository.snapshot()`` trộn vào
snapshot của project dưới dạng ``LoadClass`` ``CUSTOM-*`` (nên tạo thiết bị làm đổi
``playbook_revision``). Idempotent theo ``request_id``.
"""

from __future__ import annotations

import logging

from pydantic import JsonValue

from contracts.common import ToolResult
from contracts.playbook import PlaybookSnapshot
from contracts.questionnaire import CustomDeviceInput, CustomDeviceOutput
from database.errors import VersionConflict
from database.questionnaire_store import QuestionnaireStore
from tools.phase0.questionnaire_get_template import load_groups

log = logging.getLogger(__name__)

USER_DECLARED_STATUS = "Người dùng khai báo"
DEFAULT_GROUP = "Thiết bị người dùng bổ sung"


def questionnaire_create_custom_device(
    project_id: str,
    data: CustomDeviceInput,
    *,
    store: QuestionnaireStore,
    snapshot: PlaybookSnapshot,
) -> ToolResult[CustomDeviceOutput]:
    """Khai báo thiết bị ngoài playbook: cần ``p_w`` hoặc ``load_group`` của playbook."""
    payload = data.model_dump(mode="json")
    existing = store.custom_devices(project_id)
    for row in existing:
        if row["request_id"] == data.request_id:
            if row["payload"] != payload:
                raise VersionConflict(
                    "request_id đã dùng cho thiết bị khác", {"request_id": data.request_id}
                )
            return ToolResult[CustomDeviceOutput](
                status="ok",
                data=CustomDeviceOutput(load_class_id=row["load_class_id"], item=row["item"]),
            )
    if data.p_w is None and data.load_group is None:
        raise ValueError("Cần công suất p_w hoặc nhóm phụ tải load_group của playbook")
    power: dict[str, JsonValue] = {"min": data.p_w, "max": data.p_w}
    if data.load_group is not None:
        group = next((g for g in load_groups(snapshot) if g["group_name"] == data.load_group), None)
        if group is None:
            raise ValueError(f"Nhóm phụ tải không có trong playbook: {data.load_group}")
        if data.p_w is None:
            power = {"min": group["p_min_w"], "max": group["p_max_w"]}
    load_class_id = f"CUSTOM-{project_id}-{len(existing) + 1}"
    item: dict[str, JsonValue] = {
        "load_class_id": load_class_id,
        "label": data.name.strip(),
        "group": data.load_group or DEFAULT_GROUP,
        "reference_power_W": power,
        "demand_factor": None,
        "power_factor": data.power_factor,
        "phases": data.phases,
        "dedicated_circuit": data.dedicated_circuit,
        "verification_status": USER_DECLARED_STATUS,
        "source": {"kind": "user_declared", "request_id": data.request_id},
    }
    store.insert_custom_device(
        {
            "project_id": project_id,
            "request_id": data.request_id,
            "load_class_id": load_class_id,
            "payload": payload,
            "item": item,
        }
    )
    log.info("custom device created", extra={"project_id": project_id})
    return ToolResult[CustomDeviceOutput](
        status="ok", data=CustomDeviceOutput(load_class_id=load_class_id, item=item)
    )
