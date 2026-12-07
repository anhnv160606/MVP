"""Kịch bản LLM giả lập cho stage devices sau F040: lưu từng phòng bằng ``placement_upsert_room``.

``upsert_call(proposals, request_id)`` đổi danh sách ``PlacementProposal`` (một phòng) cũ sang item
gọn dạng ``host + pos`` (giữ nguyên proposed_id, vị trí, host) để các luồng e2e/integration giữ kết quả.
"""

from __future__ import annotations

from typing import Any

from tests.fakes.scripted_llm import call


def room_items(proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = []
    for p in proposals:
        pos = p["position"]
        item: dict[str, Any] = {
            "id": p["proposed_id"],
            "type": p["device_type"],
            "host": p["host_id"],
            "pos": [pos["x"], pos["y"], pos["z"]],
        }
        for key, field in (
            ("req", "requirement_id"),
            ("tc", "terminal_class_id"),
            ("load", "load_class_id"),
        ):
            if p.get(field):
                item[key] = p[field]
        if p["device_type"] == "switch":
            item["ctl"] = list(p.get("controls", []))
        if p.get("orientation"):
            item["yaw"] = p["orientation"].get("yaw_deg", 0)
        items.append(item)
    return items


def upsert_call(proposals: list[dict[str, Any]], request_id: str, call_id: str | None = None):
    spaces = {p["space_id"] for p in proposals}
    assert len(spaces) == 1, "upsert_call: một phòng mỗi lần"
    return call(
        "placement_upsert_room",
        {"space_id": spaces.pop(), "items": room_items(proposals), "request_id": request_id},
        call_id,
    )
