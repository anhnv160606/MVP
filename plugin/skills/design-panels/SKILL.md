---
name: design-panels
description: Đọc, giải thích và sửa phương án tủ điện và phân mạch do engine dựng (cây tủ, mạch, cân pha, nhóm RCD, vị trí tủ) bằng MCP electrical-design. Dùng khi kỹ sư hỏi vì sao chia tủ như vậy, muốn đặt tủ tổng, thêm/bỏ/dời tủ, tách/gộp mạch, chuyển thiết bị, đổi pha, đổi tên, hoặc cần hiểu các lỗi của bản nháp ở stage panels.
---

# Tủ điện và phân mạch (stage panels)

Đọc quy tắc chung trong skill `electrical-design` trước.

**Engine dựng cả phương án, bạn sửa trên bản nháp đó.** Cần có tủ tổng trước: kỹ sư đặt trong Workbench,
hoặc bạn đặt bằng `panel_place_main`. Engine chia mạch từng tầng, dựng cây tủ, gán mạch, tính
dòng, cân pha, gom RCD, đặt tủ tầng và lưu một bản nháp. Việc của bạn là đọc, giải thích và sửa theo lời
kỹ sư. Stage này chưa chọn CB, RCCB, cáp hay vỏ tủ (đó là `sizing`).

## Tool
- `panel_get_draft`: đọc bản nháp theo trang (`section` = `panels` | `feeders` | `circuits` | `rcd_groups` |
  `phase_loads`). `summary` có sẵn kiểu tủ, `rationale` và `engine_notes`. Mặc định gọn (`device_ids` rút thành `device_count`); truyền
  `entity_ids` để xem đủ `device_ids` của vài mạch trước khi chuyển thiết bị.
- `draft_get_form`: ô sửa được và lựa chọn hợp lệ của một `panel`, `circuit` hoặc `rcd_group`.
- `panel_place_main`: đặt hoặc dời tủ tổng, gọi **ngoài** phiên panels. Mặc định `dry_run` chỉ kiểm tra; lưu thì cần `request_quote`.
- `panel_modify_draft`: sửa tủ, feeder, mạch, nhóm RCD thành version mới; backend tính lại dòng, pha, RCD của tủ bị ảnh hưởng. Thao
  tác: `set` với `path="form"` (nhiều ô một lúc) hoặc một trường (`name`, `phases`…), `move_to` (thiết bị → path `circuit_id`; mạch → path `panel_id`),
  `remove`, `add` (tủ hoặc mạch, `value` là các ô của form; thêm tủ thì feeder tự sinh), `unlock` (khóa của chính bạn). `expected_version` phải là version mới nhất.
  `remove` một tủ chuyển mạch và tủ con về tủ cấp nguồn của nó; không xóa được tủ tổng hay tủ có phần kỹ sư đã
  khóa. `remove` một mạch làm thiết bị của nó thành chưa gán mạch (`DEVICE_UNASSIGNED`).
- `pipeline_get_status`: trạng thái pipeline. Lỗi nằm ở bố trí thiết bị: theo mục "Khi vấn đề nằm ở stage trước" của skill chung.

Không có tool nào dựng lại cả phương án. Cần dựng lại thì nộp hoặc hủy phiên rồi `stage_start` lại, hoặc mời
kỹ sư bấm chạy trong Workbench (chọn được kiểu tủ: Tự động, Một tủ, Mỗi tầng một tủ). Phần kỹ sư hoặc bạn đã
khóa được engine giữ nguyên.

## Chưa có bản nháp, hoặc bản nháp chỉ có tủ tổng
- Chưa có tủ tổng: engine từ chối chạy. Hỏi kỹ sư nguồn vào ở đâu, tủ đặt trên tường nào, lắp âm hay nổi. Rồi
  `panel_place_main(project_id, storey_id, x_m, y_m, mounting)` để kiểm tra điểm (`ifc_get_spaces` cho tọa độ
  phòng), báo kết quả, và gọi lại với `dry_run=false` kèm `request_quote` (câu kỹ sư chọn chỗ hoặc đồng ý) khi kỹ sư đồng ý. Vị trí này là khóa của kỹ sư. Kỹ sư cũng tự đặt được ở Workbench.
  Không tự nghĩ ra vị trí khi kỹ sư chưa nói gì.
- Đã có tủ tổng, chưa phân mạch (issue `check = not_run`): gọi `stage_start` để engine chạy.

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
- Chỉ sửa đúng điều được yêu cầu, với `basis="engineer_request"` và `request_quote` là câu kỹ sư nói.
- Thêm, bỏ, dời tủ, đổi tủ cấp nguồn, đổi pha, sửa mạch và nhóm RCD đều làm được. Dời tủ: `x_m`, `y_m` trong
  form của tủ; tủ bám vào tường gần nhất, không vừa thì có lỗi `PANEL_LOCATION_INVALID`.
- Đổi cây tủ ảnh hưởng nhiều mạch: nói trước với kỹ sư mạch nào sẽ chuyển.
- Trường kỹ sư đã khóa thì giữ nguyên. Tủ tổng kỹ sư đã đặt thì vị trí luôn khóa: chỉ kỹ sư dời được.
- `panel_get_draft` và `panel_modify_draft` chạy cả khi không mở phiên, miễn là stage có bản nháp. Đã có
  tuyến và cáp thì sửa xong gọi `design_recompute(project_id)`.

## Đối soát (brief có `reconcile = true`)
Engine đã đưa thiết bị mới vào mạch còn chỗ hoặc mở mạch mới. Chỉ xử lý thiết bị còn trong
`unassigned_device_ids`: thiết bị có nhóm mạch thì `move_to` vào mạch cùng nhóm, cùng tầng; thiết bị thiếu
nhóm mạch là lỗi dữ liệu, báo kỹ sư.

## Xử lý theo mã lỗi
- `STALE_SOURCE` với `check = main_panel_moved`: kỹ sư đã dời tủ tổng sau lượt chạy; cần chạy lại.
- `PANEL_LOCATION_INVALID`: tủ không vừa hoặc chưa có chỗ. Đọc thông điệp (có số cm còn thiếu) cho kỹ sư; đề
  xuất chỗ khác hoặc đổi kiểu lắp, rồi sửa khi kỹ sư đồng ý.
- `DEVICE_UNASSIGNED`: thiết bị chưa vào mạch, xử lý như mục đối soát.
- `CIRCUIT_OVERLOADED`: một thiết bị tự nó vượt giới hạn mạch; hỏi kỹ sư có muốn cho nó mạch riêng.
- `PHASE_UNBALANCED` (nguồn 3 pha): engine đã thử mọi cách chuyển một mạch và đổi chỗ hai mạch. Thường do một
  vài tải lớn; nêu là cảnh báo.
- `PANEL_PLAN_INVALID` về Ib: thiết bị trong mạch chưa có công suất. Không tự đặt giá trị; báo kỹ sư nhập.
- `PLAYBOOK_MISSING_DATA`: playbook thiếu dữ liệu. Nêu đúng mục còn thiếu, không tự đặt giá trị.
- `GEOMETRY_MISSING`: hình học không đọc được; báo kỹ sư.
- `LOCK_CONFLICT`: bạn vừa đụng trường kỹ sư đã khóa; bỏ thao tác đó.
- `VERSION_CONFLICT`: đọc lại bằng `panel_get_draft` rồi làm lại.

## Khi tự rà
Theo mục "Tự rà" của skill chung. `naming`: tên tủ và tên mạch có cho biết phòng và công dụng không; mạch nào gom các phòng người ở không nghĩ là chung.

## Câu trả lời (tiếng Việt, ngắn gọn, có số liệu)
- Số tủ và lý do chia; số mạch mỗi tủ (riêng số dự phòng); Ib tổng nếu tính được; độ lệch pha nếu nguồn 3 pha.
- Lỗi còn lại và việc kỹ sư cần làm, rồi hỏi sửa tiếp hay đi tiếp (`stage_continue`).

Không bao giờ: tự duyệt, tự áp dụng, xuất file; bịa `panel_id`, `circuit_id`, `device_id`.
