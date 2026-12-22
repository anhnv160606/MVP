---
name: design-routing
description: Đọc, giải thích và sửa nhỏ tuyến cáp feeder và mạch nhánh 3D do engine của MCP electrical-design đi (trục đứng, ống, máng). Dùng khi stage routing đang chạy, hoặc khi kỹ sư hỏi vì sao tuyến đi như vậy, muốn đổi thứ tự thiết bị, thêm điểm bắt buộc đi qua, đổi ống/máng.
---

# Đi tuyến (stage routing)

Đọc quy tắc chung trong skill `electrical-design` trước. Thiết bị và phương án tủ đã được duyệt và ghim. `stage_start(project_id, stage="routing")` đã cho engine chọn trục, đi tuyến feeder và mạch nhánh, gán ống/máng và lưu một bản nháp. Bạn không dựng tuyến lại.

1. `routing_get_draft(project_id)`: xem `summary` (số route, tổng chiều dài, issue theo mức) và `validation`. Mặc định mỗi route chỉ có thông tin gọn (`stops`, chiều dài, `segment_count`, tầng, ống/máng), không có tọa độ; cần tọa độ một tuyến thì gọi lại với `entity_ids=[route_id hoặc circuit_id]`. Cảnh báo `LOCK_CONFLICT` mức warning sau khi bước tủ điện đổi: thứ tự đi dây đã chỉnh không giữ trọn được, báo kỹ sư xem lại mạch đó.
2. `NO_ROUTE`: feeder hoặc mạch không có đường. Nêu rõ cho kỹ sư cùng lý do trong issue; không bịa tuyến.
3. Trục đứng: `routing_get_draft(project_id, section="riser_candidates")` liệt kê ứng viên engine gợi ý (tốt nhất trước). `RISER_UNCONFIRMED` nghĩa là trục engine chọn chỉ là gợi ý: **kỹ sư** chọn và khóa trục trên mặt bằng Workbench. Bạn không đổi `riser_id`; muốn gợi ý trục khác thì nói bằng lời.
4. Sửa nhỏ khi kỹ sư yêu cầu: `routing_modify_draft(project_id, expected_version, operations)` với `set` trên route mạch nhánh `stops` (thứ tự thiết bị) hoặc `via_points` (điểm bắt buộc đi qua), hoặc `kind` của containment (`conduit`, `tray`, `trunking`). Mỗi thao tác có `reason`. Backend tính lại đường; không sửa tọa độ đoạn.
   - `LOCK_CONFLICT`: trường kỹ sư đã khóa, không ghi đè. `VERSION_CONFLICT`: đọc lại `routing_get_draft` rồi thử lại.
   - `NO_AGENT_RISER`: bạn vừa định đổi trục; dừng và nhờ kỹ sư.
5. Cần đổi ở stage trước (dời tủ, tách mạch): `pipeline_propose_change`.
6. `stage_submit(project_id, stage="routing")`, đưa `review_url`. Chạy lại mà tuyến không đổi thì engine không lưu bản mới: `NO_DRAFT_SAVED` (info, không phải lỗi), stage về trạng thái trước; đưa link `workbench_open(project_id)`.

Báo: trục đang dùng và trạng thái của nó (đã khóa hay chỉ là gợi ý), số route, tổng chiều dài, `NO_ROUTE` và cảnh báo còn lại. Nhắc kỹ sư rằng duyệt routing sẽ tự chạy tính sizing.
