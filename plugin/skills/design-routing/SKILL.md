---
name: design-routing
description: Đọc, giải thích và sửa tuyến cáp feeder và mạch nhánh 3D do engine của MCP electrical-design đi (trục đứng, ống, máng). Dùng khi stage routing đang chạy, hoặc khi kỹ sư hỏi vì sao tuyến đi như vậy, muốn đổi hoặc đặt trục đứng, đổi thứ tự thiết bị, thêm điểm bắt buộc đi qua, đổi ống/máng.
---

# Đi tuyến (stage routing)

Đọc quy tắc chung trong skill `electrical-design` trước. Engine đọc bản nháp hiện tại của thiết bị và phương án tủ, rồi ghim version đó. `stage_start(project_id, stage="routing")` đã cho engine chọn trục, đi tuyến feeder và mạch nhánh, gán ống/máng và lưu một bản nháp. Bạn sửa trên bản nháp đó.

1. `routing_get_draft(project_id)`: xem `summary` (số route, tổng chiều dài, issue theo mức) và `validation`.
2. `NO_ROUTE`: feeder hoặc mạch không có đường. Nêu rõ cho kỹ sư cùng lý do trong issue; không bịa tuyến.
3. Trục đứng: `routing_get_draft(project_id, section="riser_candidates")` liệt kê ứng viên engine gợi ý (tốt nhất trước). Đổi sang ứng viên khác: `routing_modify_draft` với `set` `riser_id` trên route feeder, làm cho mọi feeder nối hai tầng và mọi route mạch nhánh đang có `riser_id` (mạch có thiết bị khác tầng với tủ, ví dụ nhà một tủ). Đặt trục ở điểm mới: `routing_place_riser(project_id, x_m, y_m, expected_version)` để kiểm tra trước (có vừa không, chiều dài cáp so với trục hiện tại), rồi gọi lại với `dry_run=false`. Trục `kind="engineer"` là trục đặt tay, của kỹ sư hoặc của bạn. `RISER_UNCONFIRMED` nghĩa là **kỹ sư** chưa xác nhận trục, kể cả trục bạn chọn: nhắc kỹ sư chọn và khóa trên mặt bằng Workbench.
4. Sửa tuyến: `routing_modify_draft(project_id, expected_version, operations)` với `set` trên route mạch nhánh `stops` (thứ tự thiết bị) hoặc `via_points` (điểm bắt buộc đi qua), hoặc `kind` của containment (`conduit`, `tray`, `trunking`). Mỗi thao tác có `reason`; kỹ sư yêu cầu thì `basis="engineer_request"` kèm `request_quote`. Backend tính lại đường; không ai sửa được tọa độ đoạn, dùng `via_points`. `draft_get_form` cho lựa chọn hợp lệ của một `route` hoặc `containment`.
   - `LOCK_CONFLICT`: trường kỹ sư đã khóa, không ghi đè. `VERSION_CONFLICT`: đọc lại `routing_get_draft` rồi thử lại.
5. Cần đổi ở stage trước (dời tủ, tách mạch): nói với kỹ sư; kỹ sư đồng ý thì sửa ở stage đó rồi `design_recompute(project_id)`. Cần phương án có số liệu thì nộp phiên rồi `proposal_find(project_id)`.
6. `stage_submit(project_id, stage="routing")`, tự rà (`design_review`; mục `comfort`: trong các ứng viên trục, trục nào ít chắn lối đi, ít qua phòng ngủ), báo kết quả, hỏi sửa tiếp hay đi tiếp. Chạy lại mà tuyến không đổi thì engine không lưu bản mới: `NO_DRAFT_SAVED`, stage về trạng thái trước; đưa link `workbench_open(project_id)`.

Báo: trục đang dùng và trạng thái của nó (kỹ sư đã khóa hay còn chờ xác nhận), số route, tổng chiều dài, `NO_ROUTE` và cảnh báo còn lại. Đi tiếp từ routing (`stage_continue`, hoặc nút "Đồng ý, đi tiếp" trên Workbench) sẽ chạy sizing.
