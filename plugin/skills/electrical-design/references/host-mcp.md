# Chạy qua MCP: phần riêng cho host chat

Đọc cùng `SKILL.md` của `electrical-design`. Phần này chỉ dành cho host ngoài (Claude, ChatGPT); trợ lý chat trong Workbench không dùng.

- **Link:** sau `stage_submit` hoặc `questionnaire_save_draft`, đưa `review_url` cho kỹ sư (mở Workbench đúng project, stage và version). Không có link thì gọi `workbench_open(project_id)`. Duyệt cuối, hoàn tác, mở khóa, xuất hồ sơ đều làm ở đó.
- **Không đi đường vòng:** không gọi HTTP API của Workbench, không dùng shell hay điều khiển trình duyệt để bấm thay kỹ sư.
- **Mất chat giữa chừng:** gọi lại `stage_start` với cùng stage để lấy lại phiên (`resumed=true`); không `stage_cancel` rồi mở lại, vì engine sẽ phải chạy lại từ đầu.
- **Xem nhanh trong chat:** `design_view(project_id)` hiện mặt bằng, SLD và lỗi. Đổi tầng bằng `storey_id`, đổi stage bằng `stage`. Host không hiện được khung thì kết quả vẫn có `summary` bằng chữ. Khung chỉ để xem.
- **Câu trích `request_quote`:** server không thấy cuộc chat nên không kiểm được câu này. Chép nguyên văn lời kỹ sư, đừng tóm tắt hay thêm ý.
