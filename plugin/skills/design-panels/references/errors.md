# Hướng dẫn xử lý theo mã lỗi: tủ điện và phân mạch (stage panels)

Tra bằng tool `issue_guide(codes)`, chỉ nhận về mục được hỏi. Đây là bản duy nhất: `SKILL.md` không chép lại.
Số liệu lấy từ `message`, `data` của lỗi hoặc từ tool, không lấy từ file này.

## PANEL_LOCATION_INVALID
- Nguyên nhân: tủ không vừa chỗ đang đặt (`data.shortfall_m` là phần còn thiếu) hoặc chưa có vị trí (`check = location_missing`).
- Tủ tổng: vị trí luôn là khóa của kỹ sư. Đọc số còn thiếu cho kỹ sư, nêu chỗ khác hoặc đổi kiểu lắp, chờ kỹ sư trả lời.
- Tủ tầng bạn vừa dời: trả về chỗ cũ, hoặc dời dọc tường tới chỗ đủ rộng (`x_m`, `y_m` trong form của tủ).
- Tủ tầng engine không đặt được cả âm lẫn nổi: cần kỹ sư chọn chỗ.
- "Tủ thật lớn hơn kích thước dự kiến" (ở sizing): vỏ tủ đã chọn to hơn chỗ dành sẵn; nhờ kỹ sư kiểm lại vị trí hoặc chọn vỏ khác.

## DEVICE_UNASSIGNED
- Nguyên nhân: thiết bị cần cấp điện chưa thuộc mạch nào (`check = unassigned`) hoặc nằm ở nhiều mạch (`multiple_circuits`).
- Đọc trước: `panel_get_draft(project_id, section="circuits")` để thấy mạch cùng tầng, cùng nhóm.
- Chưa có mạch: `move_to` vào mạch cùng nhóm, cùng tầng còn chỗ; không còn thì `add` một mạch mới rồi chuyển vào.
- Ở nhiều mạch: giữ một mạch, bỏ khỏi các mạch kia.
- Thiết bị 3 pha trên nguồn hoặc tủ 1 pha: không sửa bằng mạch được. Hỏi kỹ sư về nguồn hoặc thiết bị.
- Thiết bị không có nhóm mạch: thiếu dữ liệu, báo kỹ sư.

## CIRCUIT_OVERLOADED
- Nguyên nhân: mạch vượt quy tắc phân mạch. `data.check` cho biết loại.
- `max_points` hoặc `max_p_w` (quá số điểm, quá công suất; so với `limit`, `limit_w`): tách mạch, hoặc chuyển vài thiết bị sang mạch cùng nhóm, cùng tầng còn chỗ. Vừa chuyển thiết bị vào mạch này thì chuyển về mạch cũ trước.
- `mixed_groups`: chuyển thiết bị khác nhóm sang mạch đúng nhóm.
- `dedicated_shared`: mạch riêng chỉ cấp cho một máy; chuyển máy còn lại sang mạch khác.
- Một thiết bị tự nó đã vượt giới hạn: tách mạch không giúp được. Hỏi kỹ sư có cho nó mạch riêng không.
- Đang làm giai đoạn sau tủ điện: không tự tách; `proposal_find(project_id)` tính thử việc tách mạch rồi `proposal_present`.

## PHASE_UNBALANCED
- Nguyên nhân (nguồn 3 pha): độ lệch `unbalance_pct` vượt `limit_pct`. Engine đã thử mọi cách chuyển một mạch và đổi chỗ hai mạch.
- Pha bị khóa trên một mạch: khóa của bạn thì `unlock`; khóa của kỹ sư thì hỏi.
- Không có khóa: thường do vài tải lớn. Đây là cảnh báo; nêu độ lệch và tủ nào, không đổi pha tay để thử.

## PANEL_PLAN_INVALID
- Nguyên nhân: cây tủ, pha, nhóm RCD hoặc dòng điện của phương án không khớp. `data.check` cho biết loại.
- `currents_incomplete`: thiết bị trong mạch chưa có công suất. Không tự đặt giá trị; báo kỹ sư thiết bị nào cần nhập.
- `supply_exceeded`: tổng tải (`p_demand_w`) vượt công suất nguồn (`max_demand_kw`). Chỉ kỹ sư quyết: tăng nguồn hay bớt tải.
- `phase_mismatch`: pha của mạch hoặc tủ không có trong tủ hay nguồn cấp. Sửa `phases` cho đúng pha của tủ.
- Bắt đầu bằng `rcd_`: nhóm RCD và mạch không khớp nhau, hoặc mạch cần RCD mà chưa có nhóm. Sửa nhóm bằng form `rcd_group`.
- `panel_feed_count`, `panel_disconnected`, `feeder_reference`: cây tủ bị đứt. Chọn lại tủ cấp nguồn (`upstream_panel_id`); do bạn vừa đổi thì trả lại như cũ.
- `spare_not_empty`: chuyển thiết bị ra khỏi mạch dự phòng.
- Loại khác (trùng id, trỏ tới thứ không có): chạy lại engine tủ điện; vẫn còn thì báo kỹ sư, đừng sửa mò.

## PANEL_OFF_CENTER
- Nguyên nhân: tủ tầng xa tâm tải; `estimated_saving_m` là số mét dây ước bớt được. Là cơ hội cải thiện, không phải lỗi.
- Không tự dời tủ. `proposal_find(project_id)` để engine tính thử, có phương án đáng nêu thì `proposal_present`.
- Không có phương án, hoặc kỹ sư đã giữ nguyên: thôi, không nêu lại.
