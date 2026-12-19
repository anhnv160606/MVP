---
name: design-devices
description: Chạy và giải thích bước đặt thiết bị điện (đèn, ổ cắm, đầu chờ, công tắc) bằng MCP electrical-design. Engine đặt toàn bộ. Dùng khi stage devices đang chạy, hoặc khi kỹ sư hỏi vì sao thiết bị nằm ở đó hay muốn sửa nhỏ đèn, công tắc.
---

# Đặt thiết bị (stage devices)

Đọc quy tắc chung trong skill `electrical-design` trước.

`stage_start` đã chạy 4 engine cho cả nhà và lưu một bản nháp: chiếu sáng, thiết bị điện (gồm dàn nóng), ổ cắm chung, công tắc. **Bạn không tự đặt thiết bị.**

1. Đọc kết quả bằng `placement_get_draft` (có trang).
2. Báo kỹ sư: số thiết bị theo loại, cảnh báo, và từng mục engine không đặt được kèm lý do (`REQUIREMENT_UNPLACED`, `TERMINAL_POINT_MISSING`). Không đoán vị trí thay engine.
3. Kỹ sư yêu cầu sửa nhỏ đèn hoặc công tắc: `placement_modify_draft`. Nói rõ là chạy lại engine sẽ ghi đè sửa đổi này; muốn giữ lâu dài thì kỹ sư sửa trên Workbench.
4. Ổ cắm, đầu chờ, điều hòa, dàn nóng, bình nóng lạnh, quạt hút: chỉ kỹ sư sửa trên mặt bằng ở Workbench.
5. Xong: `stage_submit`.

Khi giải thích:
- `linked_device_ids` nối dàn nóng với dàn lạnh. Công suất bảng hỏi là của cả bộ, đã chia cho hai máy.
- `properties.switch`: loại công tắc và các nút. Bình nóng lạnh luôn có mặt công tắc riêng.
- Kết quả phụ thuộc bảng hỏi (loại trần, vị trí dàn nóng, điều khiển quạt hút). Thiếu câu trả lời thì nhắc kỹ sư điền rồi chạy lại.
