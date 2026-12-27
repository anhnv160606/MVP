# Hướng dẫn xử lý theo mã lỗi: dùng chung nhiều giai đoạn

Tra bằng tool `issue_guide(codes)`, chỉ nhận về mục được hỏi. Đây là bản duy nhất: `SKILL.md` không chép lại.
Số liệu lấy từ `message`, `data` của lỗi hoặc từ tool, không lấy từ file này.

## PLAYBOOK_MISSING_DATA
- Nguyên nhân: playbook thiếu một tham số, quy tắc hoặc mục catalog mà engine cần. `message` và `data` nói thiếu gì.
- Chỉ kỹ sư xử lý được: bổ sung playbook. Không điền giá trị thay thế, không chọn catalog khác để lách.
- Báo kỹ sư đúng mục còn thiếu và phần nào của bản nháp chưa tính được, rồi dừng việc sửa lỗi này.

## PLAYBOOK_UNVERIFIED
- Nguyên nhân: số liệu engine đang dùng chưa được phê duyệt. Bản nháp vẫn dùng được.
- Không có gì để sửa. Chỉ kỹ sư phê duyệt số liệu; nhắc lại một lần khi tóm tắt.

## GEOMETRY_MISSING
- Nguyên nhân: IFC thiếu hoặc không đọc được hình học (phòng, trần, tường, tầng, chiều mở cửa), hoặc dầm chặn mặt phẳng đi tuyến. `message` nói phần tử nào.
- Không tự đoán kích thước hay vị trí thay cho IFC, không sửa thiết bị để che lỗi.
- "công tắc không nằm bên tay nắm": đọc `ifc_get_placement_context(project_id, space_id, compact=true)` của phòng; thấy rõ chỗ sai thì dời công tắc, không rõ thì nhờ kỹ sư nhìn mặt bằng.
- "cầu thang nhưng không có IfcSpace": hỏi kỹ sư có thêm đèn và công tắc cầu thang không.
- Còn lại: báo kỹ sư phần tử nào thiếu hình học và phần nào của bản nháp vì thế chưa được kiểm.

## NO_ROUTE
- Nguyên nhân: feeder hoặc mạch không có đường đi dây. Ở sizing, mã này nghĩa là tuyến chưa có nên chưa chọn cáp, CB.
- Đọc trước: `message` có lý do; `routing_get_draft(project_id, section="riser_candidates")` khi mạch nối hai tầng.
- Lỗi hiện ở sizing: không sửa sizing, xử lý ở routing.
- Feeder từ điểm đấu nối nguồn (mức cảnh báo): nằm ngoài đồ thị đi tuyến, không phải lỗi. Chỉ báo kỹ sư.
- Không có trục đi qua các tầng cần cấp: thử `routing_place_riser` với `dry_run=true`; vừa thì nêu điểm đó cho kỹ sư.
- Vừa đổi `via_points` hoặc `stops` của chính mạch này: trả lại như cũ.
- Mạch cùng tầng, hoặc trục đã đúng: `proposal_find(project_id)` tìm phương án dời ổ cắm; có thì `proposal_present`.
- Không có phương án thì báo kỹ sư mạch nào chưa có đường và lý do. Không bịa tuyến.

## STALE_SOURCE
- Nguyên nhân: bản nháp dựng từ dữ liệu đã đổi.
- `check = main_panel_moved`: tủ tổng đã dời sau lượt chạy tủ điện. Chạy lại `panels` bằng `stage_start`; phần đã khóa được giữ.
- "Tâm tải của tủ thay đổi" (cảnh báo): xem lại vị trí tủ tầng, theo mã `PANEL_OFF_CENTER`.
- "kỹ sư đã khóa có thiết bị không còn": mạch của kỹ sư, chỉ kỹ sư quyết định. Báo tên mạch.
- Bảng hỏi hoặc IFC khác bản đã ghim: nhờ kỹ sư nộp lại bảng hỏi, rồi chạy lại từ `devices`.

## LOCK_CONFLICT
- Nguyên nhân: thao tác đụng trường kỹ sư đã khóa (có trong `locked_fields`, không có trong `agent_locked_fields`).
- Bỏ thao tác đó. Không xóa rồi thêm lại phần tử, không sửa phần tử khác để lách.
- Khóa của kỹ sư là nguyên nhân của một lỗi khác: nói rõ khóa nào gây lỗi nào và hỏi kỹ sư có mở khóa không. Chỉ kỹ sư mở được, trên Workbench.

## VERSION_CONFLICT
- Nguyên nhân: bản nháp vừa đổi, thường do kỹ sư sửa trên Workbench.
- Đọc lại bản nháp, xem kỹ sư vừa đổi gì (`design_changes(project_id)`), rồi làm lại với version mới nếu việc đó còn hợp. Không ghi đè chỗ kỹ sư vừa sửa.

## PROPOSAL_REQUIRED
- Nguyên nhân: bạn tự ý sửa một giai đoạn trước giai đoạn đang làm.
- Kỹ sư đã yêu cầu đúng việc này trong tin nhắn hiện tại: gọi lại với `basis="engineer_request"` và `request_quote` nguyên văn.
- Chưa yêu cầu: `proposal_find(project_id)` để có phương án kèm số liệu, hoặc nói sẽ đổi gì, vì sao, rồi chờ kỹ sư trả lời.
