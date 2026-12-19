---
name: design-sizing
description: Rà soát và giải thích kết quả chọn cáp, CB, RCD, vỏ tủ, ống và máng, sụt áp, ngắn mạch do engine của MCP electrical-design tính. Dùng khi stage sizing có bản nháp, hoặc khi kỹ sư hỏi vì sao chọn tiết diện hay CB này, hoặc muốn đổi catalog.
---

# Rà soát chọn cáp và thiết bị đóng cắt (stage sizing)

Đọc quy tắc chung trong skill `electrical-design` trước. Engine đã tính và lưu bản nháp. Không tính lại bằng tay.

1. `sizing_get_draft` với `section="unresolved"`, rồi `"lines"` nếu cần.
2. Với mỗi lỗi quan trọng, `sizing_explain_entity` để lấy các bước tính đã thế số và giải thích nguyên nhân.
3. Cần đổi ở stage trước (dời tủ, tách mạch, đổi tuyến): `pipeline_propose_change`.
4. Chỉ dùng `sizing_modify_draft` (`cable.catalog_id`, `protection.catalog_id`, `cabinet_catalog_id`, `catalog_id` của ống/máng) hoặc `sizing_rerun` khi kỹ sư yêu cầu rõ.

Báo: số tuyến, ΔU lớn nhất, lỗi còn lại, đề xuất xử lý.
