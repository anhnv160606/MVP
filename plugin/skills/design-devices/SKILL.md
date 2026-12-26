---
name: design-devices
description: Chạy và giải thích bước đặt thiết bị điện (đèn, ổ cắm, đầu chờ, công tắc) bằng MCP electrical-design. Engine đặt trước, bạn sửa được mọi thiết bị. Dùng khi stage devices đang chạy, hoặc khi kỹ sư hỏi vì sao thiết bị nằm ở đó hay muốn thêm, dời, sửa, xóa thiết bị.
---

# Đặt thiết bị (stage devices)

Đọc quy tắc chung trong skill `electrical-design` trước.

`stage_start(project_id, stage)` với stage `devices` đã chạy 4 engine cho cả nhà và lưu một bản nháp: chiếu sáng, thiết bị điện (gồm dàn nóng), ổ cắm chung, công tắc. Bạn sửa trên bản nháp đó. Lần đầu trên nhà lớn có thể mất vài phút.

## Các bước

1. Đọc `brief` của `stage_start`: số thiết bị theo phòng, `unplaced_requirements`, `engine_notes`.
2. `placement_get_draft(project_id)` cho tổng quan: `summary` (số thiết bị theo loại, `valid`, số lỗi/cảnh báo, các lỗi đầu tiên) và từng dòng thiết bị gọn có trang. Xem một phòng: `placement_get_draft(project_id, space_id)`; xem vài thiết bị: `placement_get_draft(project_id, entity_ids)`.
3. Báo kỹ sư: số thiết bị theo loại, phòng nào thiếu đèn hoặc công tắc, cảnh báo, và từng mục engine không đặt được kèm lý do (`REQUIREMENT_UNPLACED`, `TERMINAL_POINT_MISSING`). Muốn tự đặt mục còn thiếu thì đề xuất vị trí và chờ kỹ sư đồng ý.
4. Thêm, dời, sửa, xóa bất kỳ thiết bị nào (đèn, công tắc, ổ cắm, đầu chờ, máy): `placement_modify_draft(project_id, expected_version, operations)`.
   - Thêm: `op="add"`, `value={device_type, space_id, x_m, y_m}` cộng các ô khác nếu cần (`name`, `mounting_height_m`, `terminal_class_id`…). Cao độ, tường và công suất mặc định lấy từ playbook.
   - Sửa: `op="set"`, `path="form"`, `value={khóa: giá trị}`. Ô và lựa chọn hợp lệ: `draft_get_form(project_id, stage, entity_type, entity_id)`; form thêm mới cần `values` có loại, phòng, x, y.
   - Xóa: `op="remove"`. Engine chạy lại không đặt lại thiết bị đã xóa. Khôi phục thứ bạn xóa: `op="add"`, `value={"restore": proposed_id}`; thứ kỹ sư xóa thì chỉ kỹ sư khôi phục.
   - `expected_version` = `version` vừa đọc từ `placement_get_draft`. Mỗi thao tác cần `reason` ngắn.
   - Cần vị trí hợp lệ trong phòng: `ifc_get_placement_context(project_id, space_id, compact=true)` chỉ trả tường, cửa, nội thất. Cần thêm trần, mặt bằng phòng hoặc thiết bị đã đặt thì bỏ `compact`. Lần đầu trên nhà lớn có thể chậm.
   - Kỹ sư yêu cầu thì `basis="engineer_request"` kèm `request_quote`: chỗ sửa thành khóa của kỹ sư và engine giữ nguyên. Bạn tự chỉnh thì để mặc định: không khóa, engine chạy lại có thể đổi.
5. Xong: `stage_submit(project_id, stage)`, tự rà theo skill chung (`design_review`), báo kết quả, rồi hỏi kỹ sư muốn sửa gì hay đi tiếp. Đi tiếp thì `stage_continue(project_id, stage, expected_version)`.

## Khi tự rà

- `hand_placed`: ổ cắm, công tắc có người chọn chỗ thì engine không kiểm nội thất che hay cánh cửa. Xem `ifc_get_placement_context(project_id, space_id, compact=true)` của phòng đó.
- `room_use`: đọc tên phòng và thiết bị theo phòng. Phòng tên lạ (kho, thờ, giặt…) có bị coi như phòng khác không, có thiếu thứ người ở cần không.
- `survey_notes`: `issues` của mục này là các ghi chú kỹ sư viết trong bảng hỏi (theo mã mục). Đối chiếu từng yêu cầu với bản nháp.

## Không được

- Trường trong `locked_fields` mà không có trong `agent_locked_fields` là của kỹ sư: `LOCK_CONFLICT` thì bỏ thao tác đó, không thử cách khác.
- `VERSION_CONFLICT`: bản nháp vừa đổi (thường do kỹ sư). Đọc lại bằng `placement_get_draft` rồi mới sửa tiếp.

## Kỹ sư phản hồi sau khi nộp

Stage đã có bản nháp, kỹ sư sửa trên Workbench rồi nhờ bạn làm tiếp:
- Chỉ cần sửa: `placement_modify_draft` vẫn chạy ngoài phiên (lấy `version` từ `placement_get_draft`). `placement_get_draft` và `ifc_get_placement_context` cũng vậy: đừng gọi `stage_start` chỉ để xem bản nháp hay hình học phòng. Không cần nộp lại. Đã có stage sau thì gọi `design_recompute(project_id)` để cập nhật.
- Cần chạy lại engine (đổi bảng hỏi, thêm phòng): `stage_start(project_id, stage)` rồi làm lại từ bước 1. Chỗ đã khóa được giữ nguyên.

## Khi giải thích

- `linked_device_ids` nối dàn nóng với dàn lạnh. Công suất bảng hỏi là của cả bộ, đã chia cho hai máy.
- `controls_device_ids` của công tắc là các đèn/máy nó điều khiển. Bình nóng lạnh luôn có mặt công tắc riêng.
- Kết quả phụ thuộc bảng hỏi (loại trần, vị trí dàn nóng, điều khiển quạt hút). Thiếu câu trả lời thì nhắc kỹ sư điền rồi chạy lại.
