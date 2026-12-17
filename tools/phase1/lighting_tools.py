"""Tool tính toán chiếu sáng (docs/architecture.md §10.5, F038): ``lighting_calculate_room``.

Đọc hình học phòng đã ghim qua ``PlacementService`` và số liệu chiếu sáng của snapshot playbook;
engine ``engines/lighting/lumen.py`` tính số đèn, lưới và độ rọi. Đèn gắn trần: host là trần/sàn
ngay phía trên đèn (``engines/ceiling.py::ceiling_host``, M19).
"""

from __future__ import annotations

from typing import Any

from contracts.common import ErrorCode, Issue, Severity, ToolResult
from contracts.lighting import RoomLighting
from engines.lighting.groups import group_lights
from engines.lighting.lumen import compute_room_lighting
from tools.phase1.placement_drafts import PlacementService

CEILING_QUESTION = "P.loai_tran"
PARTITION_CLEARANCE = "BO_TRI_DEN_CACH_VACH_M"
MAX_PER_GROUP = "CHIEU_SANG_DEN_TOI_DA_MOI_NHOM"


class LightingTools:
    def __init__(self, service: PlacementService):
        self.service = service
        self._cache: dict[str, RoomLighting] = {}

    def room(self, space_id: str) -> RoomLighting:
        """Kết quả chiếu sáng của phòng (cache theo lượt chạy; đầu vào đã ghim nên tất định)."""
        if space_id not in self._cache:
            space = self.service.space(space_id)
            snapshot = self.service.snapshot
            geometry = self.service.geometry(space_id)
            ceiling = self.service.answer(CEILING_QUESTION, space_id)
            clearance = self.service.parameter(PARTITION_CLEARANCE)
            result = compute_room_lighting(
                space,
                geometry,
                snapshot.lighting_standards,
                snapshot.luminaires,
                snapshot.utilization_factors,
                ceiling_rule=next(
                    (c for c in snapshot.ceiling_luminaires if c.ceiling_type == ceiling), None
                ),
                # Playbook cũ chưa có khoảng cách tới vách → giữ lưới như trước.
                partitions=self.service.storey_walls(space_id) if clearance is not None else (),
                partition_clearance_m=clearance or 0.0,
            )
            limit = self.service.parameter(MAX_PER_GROUP)
            count = len(result.points)
            result = result.model_copy(
                update={
                    "groups": group_lights(
                        result.points,
                        geometry,
                        # Đọc hình cửa là phần chậm nhất: chỉ cần khi phải chia nhóm theo cửa sổ.
                        self.service.openings(space_id) if limit and count > limit else (),
                        int(limit) if limit else max(count, 1),
                    )
                }
            )
            if result.points and not self.service.ceiling_hosts(space_id):
                result = result.model_copy(
                    update={
                        "issues": [
                            *result.issues,
                            Issue(
                                code=ErrorCode.GEOMETRY_MISSING,
                                severity=Severity.WARNING,
                                message="Phòng không có trần/sàn trên làm host cho đèn",
                                entity_type="space",
                                entity_id=space_id,
                            ),
                        ]
                    }
                )
            self._cache[space_id] = result
        return self._cache[space_id]

    def lighting_calculate_room(self, space_id: str) -> ToolResult[RoomLighting]:
        """Lighting calculation for one room by the lumen method using playbook data (tieu_chuan_chieu_sang, den_chieu_sang, he_so_su_dung_den): required lux, luminaire, room index K, utilization factor, luminaire count, ceiling grid points (world metres), achieved lux, W/m² vs LPD limit. Lights go only under the storey's own ceiling; void_area_m2 is the part open to the storey above or to the sky, left unlit with LIGHTING_VOID_UNLIT. Read-only."""
        result = self.room(space_id)
        blocked = any(
            i.code == ErrorCode.PLAYBOOK_MISSING_DATA and i.severity == Severity.ERROR
            for i in result.issues
        )
        return ToolResult[RoomLighting](
            status="blocked" if blocked else "ok", data=result, issues=result.issues
        )

    def tools(self) -> list[Any]:
        return [self.lighting_calculate_room]
