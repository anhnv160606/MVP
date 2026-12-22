---
name: design-devices
description: Chạy và giải thích bước đặt thiết bị điện (đèn, ổ cắm, đầu chờ, công tắc) bằng MCP electrical-design. Engine đặt toàn bộ. Dùng khi stage devices đang chạy, hoặc khi kỹ sư hỏi vì sao thiết bị nằm ở đó hay muốn sửa nhỏ đèn, công tắc.
---

# Đặt thiết bị (stage devices)

Đọc quy tắc chung trong skill `electrical-design` trước.

`stage_start(project_id, stage)` với stage `devices` đã chạy 4 engine cho cả nhà và lưu một bản nháp: chiếu sáng, thiết bị điện (gồm dàn nóng), ổ cắm chung, công tắc. **Bạn không tự đặt thiết bị.** Lần đầu trên nhà lớn có thể mất vài phút.

## Các bước

1. Đọc `brief` của `stage_start`: số thiết bị theo phòng, `unplaced_requirements`, `engine_notes`, `questionnaire_answers` (câu trả lời kỹ sư đã nộp: vị trí dàn nóng, số pha, số thiết bị…). **Không hỏi lại** điều đã có trong `questionnaire_answers`. **Không gợi ý nộp lại bảng hỏi** để sửa một thiết bị: nộp lại làm mất hiệu lực bản nháp thiết bị và các bước sau; thiếu thiết bị thì kỹ sư thêm trên Workbench (nút Thêm thiết bị).
2. `placement_get_draft(project_id)` cho tổng quan: `summary` (số thiết bị theo loại, `valid`, số lỗi/cảnh báo, các lỗi đầu tiên) và từng dòng thiết bị gọn có trang. Xem một phòng: `placement_get_draft(project_id, space_id)`; xem vài thiết bị: `placement_get_draft(project_id, entity_ids)`.
3. Báo kỹ sư: số thiết bị theo loại, phòng nào thiếu đèn hoặc công tắc, cảnh báo, và từng mục engine không đặt được kèm lý do (`REQUIREMENT_UNPLACED`, `TERMINAL_POINT_MISSING`), và từng thiết bị engine đặt tạm (`PLACEMENT_ASSUMED`: hạ cao độ vì trần thấp, hoặc IFC không vẽ thiết bị) để kỹ sư xem lại vị trí. `OUTDOOR_UNIT_MISSING`: điều hòa kỹ sư thêm tay chưa có dàn nóng; đề nghị chạy lại `stage_start` (thiết bị kỹ sư thêm được giữ). Nêu các mục này trước, không để lẫn trong danh sách cảnh báo. Không đoán vị trí thay engine.
4. Kỹ sư yêu cầu sửa nhỏ **đèn hoặc công tắc** (dời, đổi tên, đổi đèn mà công tắc điều khiển, bỏ một đèn): `placement_modify_draft(project_id, expected_version, operations)`.
   - `expected_version` = `version` vừa đọc từ `placement_get_draft`. Mỗi thao tác cần `reason` ngắn.
   - Cần vị trí hợp lệ trong phòng (tường, trần, cửa, nội thất): `ifc_get_placement_context(project_id, space_id)`. Lần đầu trên nhà lớn có thể chậm.
   - Nói rõ: sửa của bạn không khóa, lần chạy engine sau sẽ ghi đè. Muốn giữ lâu dài thì kỹ sư sửa trên Workbench.
5. Xong: `stage_submit(project_id, stage)`, đưa `review_url`, rồi dừng và chờ kỹ sư duyệt.

## Không được

- Ổ cắm, đầu chờ, điều hòa, dàn nóng, bình nóng lạnh, quạt hút và máy khác (`host_can_edit=false`) là của engine và kỹ sư: thêm, sửa, xóa đều bị từ chối, kể cả đổi loại một đèn thành các loại này. Hướng dẫn kỹ sư sửa trên mặt bằng ở Workbench.
- Trường trong `locked_fields` là của kỹ sư: `LOCK_CONFLICT` thì bỏ thao tác đó, không thử cách khác.
- `VERSION_CONFLICT`: bản nháp vừa đổi (thường do kỹ sư). Đọc lại bằng `placement_get_draft` rồi mới sửa tiếp.

## Kỹ sư phản hồi sau khi nộp

Stage `in_review`, kỹ sư sửa trên Workbench rồi nhờ bạn làm tiếp:
- Chỉ sửa nhỏ: `placement_get_draft` và `placement_modify_draft` vẫn chạy khi `in_review` (lấy `version` từ `placement_get_draft`). Không cần nộp lại.
- Cần chạy lại engine (đổi bảng hỏi, thêm phòng): `stage_start(project_id, stage)` rồi làm lại từ bước 1. Chỗ kỹ sư đã sửa trên Workbench được giữ nguyên; sửa của bạn trước đó bị ghi đè.

## Khi giải thích

- `linked_device_ids` nối dàn nóng với dàn lạnh. Công suất bảng hỏi là của cả bộ, đã chia cho hai máy.
- `controls_device_ids` của công tắc là các đèn/máy nó điều khiển. Bình nóng lạnh luôn có mặt công tắc riêng.
- Kết quả phụ thuộc bảng hỏi (loại trần, vị trí dàn nóng, điều khiển quạt hút). Thiếu câu trả lời thì nhắc kỹ sư điền rồi chạy lại.
