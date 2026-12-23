"""Kiểm tra điểm kỹ sư bấm để đặt tủ tổng (§11.1 bước 1, M20). Engine thuần.

Vị trí là đúng hình chiếu của điểm bấm lên mặt tường gần nhất: không dịch để né vật cản, chỉ báo thiếu bao
nhiêu. Lúc này chưa biết số mạch nên dùng cỡ tủ tạm ``kich_thuoc_tu_du_kien``.
"""

from __future__ import annotations

import math

from contracts.common import Dimensions, MissingData
from contracts.panels import MainPanelCheck, PanelDesignContext
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter
from engines.location.panel_location import (
    BOTTOM_HEIGHT,
    FACE_SIDE_SAMPLES,
    StoreyGeometry,
    face_of,
    faces_space,
    location_on_face,
    location_problem,
    project_point,
)
from engines.topology.suggest import envelope_for, topology_id

PICK_RADIUS_M = (
    0.6  # điểm bấm cách mặt tường tối đa bao xa (thao tác chuột, không phải giá trị điện)
)


class NoWallHere(ValueError):
    """Điểm bấm không ở gần mặt tường nào của một phòng."""


def check_main_panel(
    context: PanelDesignContext,
    storey_id: str,
    x_m: float,
    y_m: float,
    mounting: str,
    geometry: StoreyGeometry,
    *,
    role: str = "main",
    panel_id: str | None = None,
    size: Dimensions | None = None,
) -> MainPanelCheck:
    """Mặc định là tủ tổng (M20). Tủ tầng kỹ sư đặt bằng form (M11) truyền ``role``, ``panel_id`` và cỡ
    ``size`` đang có; ``size=None`` → cỡ dự kiến của playbook."""
    bottom = num_parameter(context.parameters, BOTTOM_HEIGHT)
    envelope = envelope_for(context.panel_envelopes, role, context.supply.phases, mounting)
    size = size or (envelope.dimensions_m if envelope else None)
    missing = []
    if bottom is None:
        missing.append(missing_parameter(BOTTOM_HEIGHT, "Thiếu cao độ đáy tủ"))
    if size is None:
        missing.append(
            MissingData(
                entity_type="panel_envelope",
                entity_id=f"{role}/{context.supply.phases}P",
                field="dimensions_m",
                source="playbook",
                reason="Playbook chưa có kích thước tủ dự kiến cho "
                + ("tủ tổng" if role == "main" else "tủ tầng"),
            )
        )
    if missing or size is None or bottom is None:
        raise PlaybookBlocked(missing)

    options = []
    for space in geometry.spaces:
        shape = geometry.geometries.get(space.space_id)
        if space.storey_id != storey_id or shape is None or len(shape.footprint) < 3:
            continue
        polygon = [(p.x, p.y) for p in shape.footprint]
        for wall in shape.walls:
            face = face_of(wall, polygon, FACE_SIDE_SAMPLES)
            if face is None:
                continue
            s, n = project_point(face, x_m, y_m)
            outside = max(0.0, -s, s - face.length)
            distance = math.hypot(outside, n)
            if distance <= PICK_RADIUS_M:
                # Một tường dài thuộc nhiều phòng: lấy phòng thật sự nằm trước mặt điểm bấm.
                elsewhere = not faces_space(face, polygon, s)
                options.append(
                    (
                        round(distance, 4),
                        n < -1e-6,
                        elsewhere,
                        space.space_id,
                        wall.wall_id,
                        s,
                        face,
                    )
                )
    if not options:
        raise NoWallHere("Không có tường nào gần điểm vừa bấm; hãy bấm sát mặt tường trong phòng")
    *_, space_id, _, s, face = min(options, key=lambda o: o[:5])
    floor = geometry.geometries[space_id].floor_z_m
    location = location_on_face(space_id, face, s, floor + bottom, size, mounting)
    problem = location_problem(
        context,
        panel_id or topology_id(context.source_refs.project_id, "panel", "main"),
        role,
        storey_id,
        size,
        location,
        geometry,
    )
    return MainPanelCheck(
        location=location,
        storey_id=storey_id,
        envelope_m=size,
        fits=problem is None,
        problem=problem,
    )
