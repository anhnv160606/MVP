---
name: design-routing
description: Đi tuyến cáp feeder và mạch nhánh 3D, chọn trục đứng, gán ống và máng bằng MCP electrical-design. Dùng khi stage routing đang chạy, hoặc khi kỹ sư yêu cầu đổi trục, đổi thứ tự thiết bị trên tuyến, thêm điểm bắt buộc đi qua.
---

# Đi tuyến (stage routing)

Đọc quy tắc chung trong skill `electrical-design` trước. Thiết bị và phương án tủ đã được duyệt và ghim.

1. Có feeder giữa các tầng: `routing_list_riser_candidates`, chọn một trục (điểm thấp nhất, hợp lý) và nêu lý do.
2. `routing_route_feeders(riser_id)`; bỏ qua nếu không có feeder giữa các tủ.
3. `routing_route_circuits()` cho mọi mạch chưa khóa.
4. Ghép payload: `risers` = [trục đã chọn], `routes` = routes của feeder và mạch, `containments` = containments của cả hai tool.
5. `routing_validate`. Xử lý issue `error`. `NO_ROUTE` thì nêu cho kỹ sư, không bịa tuyến.
6. `routing_save_draft` với `request_id` mới, rồi `stage_submit`.

Không tự tính hay sửa tọa độ. Sửa tay chỉ qua `routing_modify_draft`: `riser_id`, `stops`, `via_points`, `kind` của containment.

Ứng viên trục engine đã gợi ý nằm ở `routing_get_draft(section="riser_candidates")` (tốt nhất trước). Trục engine tự chọn chỉ là gợi ý (`RISER_UNCONFIRMED`): kỹ sư chọn và khóa trục trên mặt bằng Workbench; không tự khóa thay kỹ sư.

Báo: trục đã chọn và lý do, số route, tổng chiều dài, cảnh báo còn lại. Nhắc kỹ sư rằng duyệt routing sẽ tự chạy tính sizing.
