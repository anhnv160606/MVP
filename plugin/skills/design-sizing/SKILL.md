---
name: design-sizing
description: Rà soát và giải thích kết quả chọn cáp, CB, RCD, vỏ tủ, ống và máng, sụt áp, ngắn mạch do engine của MCP electrical-design tính. Dùng khi stage sizing có bản nháp, hoặc khi kỹ sư hỏi vì sao chọn tiết diện hay CB này, hoặc muốn đổi catalog.
---

# Rà soát chọn cáp và thiết bị đóng cắt (stage sizing)

Đọc quy tắc chung trong skill `electrical-design` trước. Đi tiếp từ routing thì sizing tự chạy. Đọc và sửa bản nháp không cần mở phiên; `stage_start(project_id, stage="sizing")` cho engine tính lại cả bản nháp. Không tính lại bằng tay.

1. `sizing_get_draft(project_id, section="unresolved")`, rồi `section="lines"` nếu cần.
2. Với mỗi lỗi quan trọng hoặc câu hỏi của kỹ sư: `sizing_explain_entity(project_id, entity_type, entity_id)` để lấy các bước tính đã thế số, rồi giải thích nguyên nhân.
3. Đổi cáp, CB, vỏ tủ, ống/máng khi kỹ sư yêu cầu hoặc đồng ý:
   - `draft_get_form(project_id, stage="sizing", entity_type, entity_id)` với `entity_type` là `line`, `panel` hoặc `containment`: lấy mã catalog hợp lệ. Không tự nghĩ ra mã, tiết diện hay In.
   - `sizing_modify_draft(project_id, expected_version, operations)` với `set` `cable.catalog_id`, `protection.catalog_id` (line), `cabinet_catalog_id` (panel), `catalog_id` (containment).
   - Kỹ sư yêu cầu thì `basis="engineer_request"` kèm `request_quote`; bạn tự chỉnh thì để mặc định (không khóa).
   - Engine kiểm tra lại các tuyến bị ảnh hưởng. Lựa chọn tay không đạt thì vẫn được lưu kèm lỗi: đọc `issues`, báo kỹ sư, không để lỗi mới mà không nói.
4. Cần đổi ở stage trước (dời tủ, tách mạch, đổi tuyến): nói với kỹ sư; kỹ sư đồng ý thì sửa ở stage đó rồi `design_recompute(project_id)`. Cần phương án có số liệu thì nộp phiên rồi `proposal_find(project_id)`.
5. Đã mở phiên thì `stage_submit(project_id, stage="sizing")`. Tự rà bằng `design_review` (mục `unusual`: tiết diện hoặc CB lớn bất thường so với tải thì giải thích từ `sizing_explain_entity`). Không còn lỗi và không stage nào `stale` thì mời kỹ sư bấm **Duyệt cuối** trên Workbench. Nếu bản nháp không đổi so với lần tính trước, `stage_submit` trả `NO_DRAFT_SAVED` và stage vẫn `in_review`: đưa link `workbench_open(project_id)` cho kỹ sư.

Báo: số tuyến, ΔU lớn nhất, lỗi còn lại, đề xuất xử lý.
