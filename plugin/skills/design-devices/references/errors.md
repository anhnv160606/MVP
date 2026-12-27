# Hướng dẫn xử lý theo mã lỗi: đặt thiết bị (stage devices)

Tra bằng tool `issue_guide(codes)`, chỉ nhận về mục được hỏi. Đây là bản duy nhất: `SKILL.md` không chép lại.
Số liệu lấy từ `message`, `data` của lỗi hoặc từ tool, không lấy từ file này.

## PLACEMENT_INVALID
- Nguyên nhân: vị trí hoặc liên kết của một thiết bị không hợp lệ. `data.check` cho biết loại.
- Đọc trước: `placement_get_draft(project_id, entity_ids)` cho thiết bị; `ifc_get_placement_context(project_id, space_id, compact=true)` cho tường, cửa của phòng.
- `space`: thiết bị nằm ngoài phòng ghi trong `space_id`. Dời vào trong phòng, hoặc sửa `space_id` nếu phòng ghi sai.
- `host`: không nằm trên mặt tường hoặc trần đã gắn. Đặt lại điểm sát tường; hệ thống tự bám.
- `openings`: trùng cửa hoặc cửa sổ. Dời dọc theo tường ra khỏi lỗ mở.
- `min_separation`: hai thiết bị quá gần. Dời thiết bị bạn vừa đặt; khoảng cách yêu cầu có trong `message`.
- `mounting_height`: cao độ khác quy tắc playbook. Trả về cao độ mặc định; kỹ sư muốn cao độ khác thì kỹ sư tự đặt.
- `ceiling`: treo ở thông tầng hoặc chỗ hở trời. Dời vào phần có trần.
- `references`: công tắc hoặc liên kết trỏ sai, hoặc đèn chưa có công tắc. Sửa `controls_device_ids` hay `linked_device_ids` bằng id có thật; đèn chưa có công tắc thì gán vào công tắc sẵn có của phòng, không có thì thêm công tắc.
- Bạn tự sửa được khi đang làm giai đoạn thiết bị và chỗ đó không bị kỹ sư khóa. Phòng không còn chỗ hợp lệ thì dừng và hỏi kỹ sư.

## REQUIREMENT_UNPLACED
- Nguyên nhân: engine không đặt được thiết bị bảng hỏi yêu cầu, hoặc số thiết bị trong IFC khác bảng hỏi. Lý do nằm trong `message`.
- "bảng hỏi chưa chọn phòng": hỏi kỹ sư phòng nào, rồi kỹ sư sửa bảng hỏi.
- "cấp điện theo IFC": chỉ báo để kỹ sư đối chiếu.
- Thiếu chỗ trên tường, thiếu dàn nóng, thiếu công tắc: đọc hình học phòng, nêu một vị trí cụ thể và chờ kỹ sư đồng ý mới thêm bằng `placement_modify_draft`.
- Bạn vừa xóa đúng thiết bị đó: khôi phục bằng `op="add"`, `value={"restore": proposed_id}`. Thiết bị kỹ sư xóa thì chỉ kỹ sư khôi phục.

## TERMINAL_POINT_MISSING
- Nguyên nhân: mỗi thiết bị cần cấp điện phải có đúng một điểm chờ.
- `data.removed_by_engineer`: kỹ sư đã xóa điểm chờ. Không thêm lại; hỏi kỹ sư có chủ ý không.
- `data.count` lớn hơn một: xóa điểm chờ thừa do bạn thêm; điểm khác thì hỏi kỹ sư.
- `terminal_class_id` còn trống: xem lựa chọn bằng `draft_get_form`; chỉ chọn khi loại thiết bị đã rõ, không thì hỏi kỹ sư.
- Phòng thiếu tường hoặc trần: xử lý như `GEOMETRY_MISSING`.

## LIGHTING_BELOW_TARGET
- Nguyên nhân: độ rọi tính được (`achieved_lux`) thấp hơn yêu cầu của phòng (`required_lux`), thường do bớt đèn, đổi loại đèn hoặc phòng có phần thông tầng.
- Vừa xóa hoặc đổi đèn: khôi phục đèn đó.
- Không thì đổi sang loại đèn mạnh hơn trong lựa chọn của `draft_get_form`, hoặc thêm đèn đều trong phần có trần.
- Kỹ sư đã muốn ít đèn hơn: giữ nguyên, nêu số lux đạt và yêu cầu.

## LIGHTING_LPD_EXCEEDED
- Nguyên nhân: công suất đèn trên diện tích (`lpd_w_m2`) vượt mức cho phép (`lpd_max_w_m2`).
- Đổi sang loại đèn hiệu suất cao hơn trước; bớt đèn chỉ khi độ rọi vẫn đạt.
- Bớt đèn làm thiếu sáng thì dừng, nêu hai số cho kỹ sư chọn.

## LIGHTING_SPACING_EXCEEDED
- Nguyên nhân: các đèn cách nhau quá xa so với chiều cao treo, ánh sáng không đều. Khoảng cách nằm ở `spacing_m`.
- Rải lại đèn cho đều; vẫn vượt thì thêm đèn và kiểm lại công suất trên diện tích.
- Đèn kỹ sư đã đặt tay thì không dời; nêu cảnh báo.

## LIGHTING_VOID_UNLIT
- Nguyên nhân: phần thông tầng hoặc hở trời (`void_area_m2`) chưa có đèn; engine chỉ đặt đèn dưới trần của tầng.
- Không treo đèn trần vào khoảng hở. Hỏi kỹ sư muốn chiếu sáng phần này bằng đèn tường, đèn thả hay bỏ qua.
