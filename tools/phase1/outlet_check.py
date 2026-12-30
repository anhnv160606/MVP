"""Kiểm ổ cắm của một phòng trong bản nháp: ổ nào vướng cửa, nội thất, vùng ướt và dời tới đâu thì hết vướng.
Dữ liệu cho ``room_view`` của lõi agent (docs/agent-flow.md §6.14)."""

from __future__ import annotations

from typing import Any

from contracts.placement import OutletCandidates, PlacedDevice
from engines.devices.outlet_check import PlacedOutlet, check_outlets
from engines.devices.outlet_plan import RoomOutletInputs, TakenPoint, plan_parameters
from engines.validation.placements import (
    OUTLET_PROPERTY,
    SUPPLY_PROPERTY,
    select_mounting_rule,
)
from tools.phase1.placement_drafts import PlacementService

POSITION_FIELDS = frozenset({"position_m", "host_id"})


def outlet_check(
    service: PlacementService, space_id: str, devices: list[PlacedDevice]
) -> dict[str, Any]:
    """``problems``: mỗi ổ vướng kèm lý do và ``move_to_m`` (không có khi hết chỗ hoặc kỹ sư khóa vị trí).
    ``not_checked``: tên các ổ không kiểm được. Thiếu tham số playbook thì không đoán."""
    room = [d for d in devices if d.space_id == space_id]
    outlets = [d for d in room if d.device_type == "outlet"]
    if not outlets:
        return {}
    snapshot = service.snapshot
    params, missing = plan_parameters(snapshot.parameters, snapshot.furniture_rules)
    if missing:
        return {"not_checked": [d.name for d in outlets], "reason": f"thiếu tham số {missing}"}
    geometry = service.geometry(space_id)
    floor = geometry.floor_z_m
    rules = {r.rule_id: r for r in snapshot.outlet_rules}
    # Ổ của một thiết bị cụ thể theo quy tắc cấp điện riêng (sau tủ lạnh, trên cửa...): không kiểm ở đây.
    own = [d for d in outlets if SUPPLY_PROPERTY not in d.properties]
    others = [
        TakenPoint(d.position_m.x, d.position_m.y, round(d.position_m.z - floor, 3), False)
        for d in room
        if d.device_type in ("junction_box", "switch")
        or (d.device_type == "outlet" and SUPPLY_PROPERTY in d.properties)
    ]
    placed = []
    for d in own:
        info = d.properties.get(OUTLET_PROPERTY)
        info = info if isinstance(info, dict) else {}
        rule = rules.get(str(info.get("rule")))
        furniture = info.get("furniture")
        placed.append(
            PlacedOutlet(
                device_id=d.device_id,
                name=d.name or "Ổ cắm",
                x_m=d.position_m.x,
                y_m=d.position_m.y,
                height_m=round(d.position_m.z - floor, 3),
                furniture_id=furniture if isinstance(furniture, str) else None,
                skip_clearance=bool(rule and rule.skip_clearance),
            )
        )
    size = select_mounting_rule(snapshot.mounting_rules, "outlet", None, None)
    problems, unchecked = check_outlets(
        RoomOutletInputs(
            space=service.space(space_id),
            geometry=geometry,
            openings=service.openings(space_id),
            furniture=service.supply_furniture(space_id),
            candidates=OutletCandidates(),
            default_height_m=0.0,
            outlet_half_height_m=size.size_m.height_m / 2 if size else 0.0,
        ),
        placed,
        others,
        furniture_rules=snapshot.furniture_rules,
        params=params,
    )
    by_id = {d.device_id: d for d in outlets}
    rows = []
    for problem in problems:
        row: dict[str, Any] = {
            "entity_id": problem.device_id,
            "name": problem.name,
            "problem": problem.reason,
        }
        if POSITION_FIELDS & set(by_id[problem.device_id].meta.locked_fields):
            row["locked"] = "kỹ sư đã khóa vị trí"
        elif problem.move_to is not None:
            row["move_to_m"] = {"x_m": problem.move_to[0], "y_m": problem.move_to[1]}
        rows.append(row)
    skipped = [by_id[i].name for i in unchecked]
    skipped += [d.name for d in outlets if SUPPLY_PROPERTY in d.properties]
    return {
        "checked": len(outlets) - len(skipped),
        "result": f"{len(rows)} ổ cắm bị vướng" if rows else "không ổ cắm nào bị vướng",
        "problems": rows,
        **({"not_checked": skipped} if skipped else {}),
    }
