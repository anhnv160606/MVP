# Hướng dẫn xử lý theo mã lỗi: đi tuyến (stage routing)

Tra bằng tool `issue_guide(codes)`, chỉ nhận về mục được hỏi. Đây là bản duy nhất: `SKILL.md` không chép lại.
Số liệu lấy từ `message`, `data` của lỗi hoặc từ tool, không lấy từ file này.

## ROUTE_INVALID
- Nguyên nhân: tuyến không khớp với mạch hoặc với chính nó. `data.check` cho biết loại. Tọa độ đoạn do backend tính, không ai sửa trực tiếp được.
- `via_point_not_on_route`: điểm bắt buộc không nằm trên tuyến. Sửa hoặc bỏ `via_points` vừa đặt.
- `stops_mismatch`, `stop_not_in_circuit`, `panel_mismatch`: tuyến còn theo mạch cũ. Gọi `design_recompute(project_id)`; bạn vừa sửa `stops` thì đặt lại đúng danh sách thiết bị của mạch.
- `unknown_owner`, `duplicate_route`: phương án tủ đã đổi. Gọi `design_recompute(project_id)`.
- Loại khác (đứt đoạn, không trực giao, thiếu ống): tính lại một lần; vẫn còn thì báo kỹ sư kèm tên mạch.

## ROUTE_THROUGH_FORBIDDEN_ZONE
- Nguyên nhân: một đoạn băng qua khoảng thông tầng (`check = void`), xuyên dầm, cột, lỗ mở (`element_id`), hoặc đi trong vùng playbook cấm (`zone`).
- Do `via_points` hoặc `stops` bạn vừa đặt: bỏ hoặc đổi để tuyến đi vòng.
- Do trục đứng: xem ứng viên khác bằng `routing_get_draft(project_id, section="riser_candidates")`. Trục kỹ sư đã khóa thì chỉ kỹ sư đổi.
- Không phải do bạn: tính lại một lần, vẫn còn thì báo kỹ sư đoạn nào và vật cản nào. Không đổi quy tắc vùng cấm.

## ROUTE_DETOUR
- Nguyên nhân: tuyến dài hơn nhiều so với đường ngắn nhất (`length_m`, `shortest_m`, `ratio`). Là cảnh báo.
- Vừa dời thiết bị của mạch này theo ý bạn: cân nhắc trả về chỗ cũ.
- Do `via_points` hoặc `stops` bạn đặt: bỏ ràng buộc đó. Của kỹ sư thì giữ.
- Còn lại: `proposal_find(project_id)` tìm chỗ đặt ổ cắm tốt hơn trong bán kính cho phép; có thì `proposal_present`. Không tự dời thiết bị của giai đoạn trước.

## RISER_UNCONFIRMED
- Nguyên nhân: trục đứng do engine hoặc bạn chọn, kỹ sư chưa xác nhận.
- Chỉ kỹ sư xử lý được: bấm ứng viên trục trên mặt bằng rồi "Chọn trục này". Đổi trục bằng tool không làm hết cảnh báo này.
- Nhắc kỹ sư một lần; được hỏi thì so sánh các ứng viên bằng số liệu của tool.
