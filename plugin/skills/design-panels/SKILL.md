---
name: design-panels
description: Đọc, giải thích và sửa nhỏ phương án tủ điện và phân mạch do engine dựng (cây tủ, mạch, cân pha, nhóm RCD, vị trí tủ) bằng MCP electrical-design. Dùng khi kỹ sư hỏi vì sao chia tủ như vậy, muốn tách/gộp mạch, chuyển thiết bị, đổi pha, đổi tên, hoặc cần hiểu các lỗi của bản nháp ở stage panels.
---

# Tủ điện và phân mạch (stage panels)

Đọc quy tắc chung trong skill `electrical-design` trước.

**Engine dựng cả phương án, không phải bạn.** Kỹ sư đặt tủ tổng trên mặt bằng trong Workbench, chọn kiểu tủ
(Tự động, Một tủ, Mỗi tầng một tủ) rồi bấm chạy. Engine chia mạch từng tầng, dựng cây tủ, gán mạch, tính
dòng, cân pha, gom RCD, đặt tủ tầng và lưu một bản nháp. Việc của bạn là đọc, giải thích và sửa nhỏ theo lời
kỹ sư. Stage này chưa chọn CB, RCCB, cáp hay vỏ tủ (đó là `sizing`).

## Tool
- `panel_get_draft`: đọc bản nháp theo trang (`section` = `panels` | `feeders` | `circuits` | `rcd_groups` |
  `phase_loads`). `summary` có sẵn kiểu tủ, `rationale` và `engine_notes`. Mặc định gọn (`device_ids` rút thành `device_count`); truyền
  `entity_ids` để xem đủ `device_ids` của vài mạch trước khi chuyển thiết bị.
- `panel_modify_draft`: sửa nhỏ thành version mới; backend tính lại dòng, pha, RCD của tủ bị ảnh hưởng. Thao
  tác: `set` (đổi `name`, `phases`…), `move_to` (thiết bị → path `circuit_id`; mạch → path `panel_id`),
  `remove`, `add` (cần đối tượng đầy đủ, hạn chế dùng). `expected_version` phải là version mới nhất.
  `remove` một tủ chuyển mạch và tủ con về tủ cấp nguồn của nó; không xóa được tủ tổng hay tủ có phần kỹ sư đã
  khóa. `remove` một mạch làm thiết bị của nó thành chưa gán mạch (`DEVICE_UNASSIGNED`).
- `pipeline_get_status`, `pipeline_propose_change`: trạng thái pipeline; đề xuất mở lại stage trước khi lỗi nằm
  ở bố trí thiết bị.

Không có tool nào dựng lại cả phương án. Cần dựng lại thì mời kỹ sư bấm chạy trong Workbench; phần kỹ sư đã
khóa được engine giữ nguyên.

## Chưa có bản nháp, hoặc bản nháp chỉ có tủ tổng
- Chưa có tủ tổng: engine từ chối chạy. Mời kỹ sư đặt tủ tổng sát một bức tường trên mặt bằng và chọn lắp âm
  hoặc nổi. Không tự đề xuất tọa độ, không tự thêm tủ bằng `panel_modify_draft`.
- Đã có tủ tổng, chưa phân mạch (issue `check = not_run`): mời kỹ sư bấm chạy.

## Giải thích phương án
1. Đọc `summary.rationale`: lý do chia tủ kèm số mạch và ngưỡng. Nói lại bằng lời của kỹ sư, giữ đúng số.
2. Đọc `summary.engine_notes`: việc engine không làm được (thiết bị chưa có nhóm mạch, tủ chưa đặt được chỗ…).
3. Khi được hỏi về một mạch, đọc mạch đó rồi trả lời theo nhóm mạch, phòng, số điểm, Ib, pha và nhóm RCD.

Quy tắc engine dùng, để trả lời câu hỏi "vì sao":
- Mạch chung không trải hai tầng. Đèn và ổ cắm WC tách mạch riêng theo tầng.
- Mạch chung: ít mạch nhất rồi tải đều nhất, không cắt đôi một phòng trừ khi phòng đó tự vượt giới hạn.
- Thiết bị có mạch riêng: playbook yêu cầu, kỹ sư bật cờ mạch riêng, hoặc 3 pha. Dàn nóng đi theo dàn lạnh.
- Ba ngưỡng chia tủ nằm trong playbook (`TU_DON_SO_TANG_TOI_DA`, `TU_DON_SO_MACH_TOI_DA`,
  `TU_TANG_SO_MACH_TOI_THIEU`), là giả định chưa có nguồn tiêu chuẩn. Nói rõ điều đó khi nhắc tới.
- Không tự tạo tủ riêng cho bơm, thang máy, sạc xe.
- Tủ tổng không bao giờ bị dời. Không vừa thì engine báo thiếu bao nhiêu cm để kỹ sư tự quyết định.

## Sửa theo lời kỹ sư
- Chỉ sửa đúng điều được yêu cầu, ghi `reason` theo lời kỹ sư.
- Với tủ, bạn chỉ đổi tên (`set` `name`). Thêm, bỏ, dời tủ, đổi vai trò tủ, sửa feeder, khóa/mở khóa đều bị
  từ chối với `NO_AGENT_PANEL_TREE`: đó là việc của engine và kỹ sư. Đổi kiểu tủ, thêm hoặc bỏ tủ tầng: mời
  kỹ sư chọn kiểu tủ khác và chạy lại trên Workbench.
- Trường đã khóa (`locked_fields`) thì giữ nguyên.
- `panel_get_draft` chỉ chạy trong phiên. Khi stage đang `in_review` mà kỹ sư nhờ sửa nhỏ, `panel_modify_draft`
  vẫn chạy (lấy `version` từ `review_url` hoặc `pipeline_get_status`); muốn đọc lại cả phương án thì
  `stage_start(project_id, stage)` với `stage` = `panels`.

## Đối soát (brief có `reconcile = true`)
Engine đã đưa thiết bị mới vào mạch còn chỗ hoặc mở mạch mới. Chỉ xử lý thiết bị còn trong
`unassigned_device_ids`: thiết bị có nhóm mạch thì `move_to` vào mạch cùng nhóm, cùng tầng; thiết bị thiếu
nhóm mạch là lỗi dữ liệu, báo kỹ sư.

## Xử lý theo mã lỗi
- `STALE_SOURCE` với `check = main_panel_moved`: kỹ sư đã dời tủ tổng sau lượt chạy; cần chạy lại.
- `PANEL_LOCATION_INVALID`: tủ không vừa hoặc chưa có chỗ. Đọc thông điệp (có số cm còn thiếu) cho kỹ sư; tủ
  tầng thì kỹ sư kéo tới chỗ khác, tủ tổng thì kỹ sư đặt lại hoặc đổi kiểu lắp.
- `DEVICE_UNASSIGNED`: thiết bị chưa vào mạch, xử lý như mục đối soát.
- `CIRCUIT_OVERLOADED`: một thiết bị tự nó vượt giới hạn mạch; hỏi kỹ sư có muốn cho nó mạch riêng.
- `PHASE_UNBALANCED` (nguồn 3 pha): engine đã thử mọi cách chuyển một mạch và đổi chỗ hai mạch. Thường do một
  vài tải lớn; nêu là cảnh báo.
- `PANEL_PLAN_INVALID` về Ib: thiết bị trong mạch chưa có công suất. Không tự đặt giá trị; báo kỹ sư nhập.
- `PLAYBOOK_MISSING_DATA`: playbook thiếu dữ liệu. Nêu đúng mục còn thiếu, không tự đặt giá trị.
- `GEOMETRY_MISSING`: hình học không đọc được; báo kỹ sư.
- `LOCK_CONFLICT`: bạn vừa đụng trường kỹ sư đã khóa; bỏ thao tác đó.
- `INVALID_TOOL_CALL` với `NO_AGENT_PANEL_TREE`: thao tác thuộc quyền kỹ sư; nói kỹ sư làm trên Workbench.
- `VERSION_CONFLICT`: đọc lại bằng `panel_get_draft` rồi làm lại.

## Câu trả lời (tiếng Việt, ngắn gọn, có số liệu)
- Số tủ và lý do chia; số mạch mỗi tủ (riêng số dự phòng); Ib tổng nếu tính được; độ lệch pha nếu nguồn 3 pha.
- Lỗi còn lại và việc kỹ sư cần làm, kèm `review_url`.

Không bao giờ: tự duyệt, tự áp dụng, xuất file; bịa `panel_id`, `circuit_id`, `device_id`.
