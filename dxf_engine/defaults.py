"""Giá trị đề xuất khi bản vẽ thiếu (docs/dxf-import-plan.md §11).

Đây là giả định **kiến trúc** do hệ thống đề xuất, không phải tham số điện: luôn đi kèm
``source="assumed"`` và kỹ sư phải xác nhận hoặc nhập số khác.
"""

STOREY_HEIGHT_M = 3.3
SLAB_THICKNESS_M = 0.12
DOOR_HEIGHT_M = 2.2
WINDOW_HEIGHT_M = 1.8
WINDOW_SILL_M = 0.9
LOW_WALL_HEIGHT_M = 1.1
PARAPET_HEIGHT_M = 0.6
BEAM_DEPTH_M = 0.4  # chỉ khi không dầm nào trong tầng ghi tiết diện
FURNITURE_HEIGHT_M = {"bed": 0.5, "table": 0.75, "counter": 0.85, "wardrobe": 2.2, "other": 0.75}
