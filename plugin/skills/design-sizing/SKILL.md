---
name: design-sizing
description: Rà soát và giải thích kết quả chọn cáp, CB, RCD, vỏ tủ, ống và máng, sụt áp, ngắn mạch do engine của MCP electrical-design tính. Dùng khi stage sizing có bản nháp, hoặc khi kỹ sư hỏi vì sao chọn tiết diện hay CB này, hoặc muốn đổi catalog.
---

# Rà soát chọn cáp và thiết bị đóng cắt (stage sizing)

Đọc quy tắc chung trong skill `electrical-design` trước. Duyệt routing tự chạy sizing; `stage_start(project_id, stage="sizing")` mở phiên và engine tính lại bản nháp. Không tính lại bằng tay. Bạn chỉ đọc và giải thích.

1. `sizing_get_draft(project_id, section="unresolved")`, rồi `section="lines"` nếu cần.
2. Với mỗi lỗi quan trọng hoặc câu hỏi của kỹ sư: `sizing_explain_entity(project_id, entity_type, entity_id)` để lấy các bước tính đã thế số, rồi giải thích nguyên nhân.
3. Kỹ sư muốn đổi cáp, CB, vỏ tủ, ống/máng: tra mã thật bằng `sizing_query_catalog(project_id, category, filters)` (ví dụ `category="protective_device", filters={"kind": "mcb", "in_a_min": 10}`); không đoán mã theo cách đặt tên. Rồi nhờ kỹ sư chọn mục đó trên Workbench (nút "Chọn cáp, CB" của tuyến; trường chọn tay được khóa). Bạn không sửa bản nháp sizing.
   - CB tải động cơ (điều hòa, bơm) có Ib sát In: nêu cho kỹ sư cân nhắc nâng một cấp (máy nén khởi động dễ làm CB nhảy).
   - Lỗi `DISCONNECTION_NOT_ASSURED` ở nhà nối đất TT: nguyên nhân là mạch không có RCD (xem bước 9 của `sizing_explain_entity`), sửa ở bước tủ điện bằng cách đưa mạch vào nhóm RCD, không tăng tiết diện hay đổi CB.
4. Cần đổi ở stage trước (dời tủ, tách mạch, đổi tuyến): `pipeline_propose_change`.
5. `stage_submit(project_id, stage="sizing")`, đưa `review_url`. Nếu bản nháp không đổi so với lúc duyệt routing tự tính, `stage_submit` trả `NO_DRAFT_SAVED` (info, không phải lỗi) và stage vẫn `in_review`: đưa link `workbench_open(project_id)` cho kỹ sư.

Báo: số tuyến, ΔU lớn nhất, lỗi còn lại, đề xuất xử lý.
