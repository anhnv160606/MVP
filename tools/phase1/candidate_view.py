"""Dữ liệu xem trực quan ứng viên ổ cắm của một phòng (F044, §10.9; chỉ dùng cho chế độ dev/test).

Một dict JSON gồm mặt bằng phòng, tường ``W*``, cửa ``D*``/``N*``, ứng viên giữ/bị loại (cùng engine với
brief nên đúng thứ LLM nhận được) và thiết bị đang có trong draft của phòng (ổ cắm đặt theo slot ``O*``
mang nhãn slot). Dùng chung cho ``scripts/render_candidates.py`` và endpoint ``/dev/devices/*``.
"""

from __future__ import annotations

from typing import Any

from engines.devices.slots import opening_labels, wall_labels
from engines.terminals.points import serves_of
from tools.phase1.room_tools import RoomTools


def candidate_view(tools: RoomTools, space_id: str) -> dict[str, Any]:
    service = tools.service
    space = service.space(space_id)
    geometry = service.geometry(space_id)
    notes: list[str] = []
    try:
        candidates = tools.outlet_candidates(space_id).model_dump(mode="json")
    except ValueError as error:
        candidates = {"kept": [], "rejected": []}
        notes.append(str(error))
    if not geometry.walls:
        notes.append("GEOMETRY_MISSING: không đọc được tường của phòng")
    devices = []
    prefix = f"{space_id}:"
    for device in service.payload_of(service.latest()).devices:
        if device.space_id != space_id or serves_of(device):
            continue
        slot = device.proposed_id[len(prefix) :] if device.proposed_id.startswith(prefix) else None
        devices.append(
            {
                "id": device.proposed_id,
                "type": device.device_type,
                "slot": slot,
                "name": device.name,
                "x_m": device.position_m.x,
                "y_m": device.position_m.y,
            }
        )
    openings = []
    for label, (opening, wall, span) in opening_labels(
        geometry, service.openings(space_id)
    ).items():
        box = opening.bbox
        openings.append(
            {
                "label": label,
                "kind": opening.kind,
                "wall": wall,
                "span_m": [round(span[0], 2), round(span[1], 2)],
                "min": [box.min.x, box.min.y, box.min.z],
                "max": [box.max.x, box.max.y, box.max.z],
            }
        )
    return {
        "space_id": space_id,
        "name": space.long_name or space.name,
        "storey_id": space.storey_id,
        "footprint": [[p.x, p.y] for p in geometry.footprint],
        "walls": [
            {
                "label": label,
                "start": [w.start.x, w.start.y],
                "end": [w.end.x, w.end.y],
                "thickness_m": w.thickness_m,
                "external": w.is_external,
            }
            for label, w in wall_labels(geometry).items()
        ],
        "openings": openings,
        "kept": candidates["kept"],
        "rejected": candidates["rejected"],
        "devices": devices,
        "notes": notes,
    }
