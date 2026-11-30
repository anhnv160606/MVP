# Danh sách Tools Phase 2 — Thiết kế Tủ điện + Sơ đồ Đơn tuyến (SLD)

## Tổng quan

- **Agent nhìn thấy 15 tools**: 5 tool tái sử dụng từ Phase 1 và 10 tool mới.
- **Ngoài tool set của Agent** có 3 thành phần backend: `sld_generate`, `panel_modify_circuit`, `calc_preliminary_load`.
- Mọi tool đều **rule-based** (code tính, không dùng LLM). Agent chỉ suy luận ở 2 việc: **phân nhóm mạch** và **giải thích lý do thiết kế** (gồm cả lý do chọn vị trí tủ).
- Tool chỉ *gợi ý* (`panel_suggest_topology`, `panel_suggest_location`) thì Agent có quyền chọn khác, nhưng phải giải thích.

> **Lưu ý đính chính:** plan cũ ghi "14 tools" nhưng đếm thực tế là 15. Sau khi bỏ `sld_generate` khỏi Agent và thêm `panel_suggest_location`, tổng vẫn là **15**. Nếu muốn giữ dưới ngưỡng 15, có thể gộp `playbook_query_panels` và `playbook_query_breakers` thành một tool tra catalog có tham số loại thiết bị.

### Bảng tóm tắt

| # | Tool | Nhóm | Trạng thái | File |
|---|------|------|-----------|------|
| 1 | `ifc_get_storeys` | Đọc IFC | Tái sử dụng | `tools/ifc_read.py` |
| 2 | `ifc_get_spaces` | Đọc IFC | Tái sử dụng | `tools/ifc_read.py` |
| 3 | `ifc_list_placed_devices` | Đọc IFC | Tái sử dụng | `tools/ifc_read.py` |
| 4 | `playbook_get_terminal_class` | Playbook | Tái sử dụng | `tools/ifc_read.py` |
| 5 | `playbook_get_load_class` | Playbook | Tái sử dụng | `tools/ifc_read.py` |
| 6 | `playbook_query_panels` (T7) | Playbook | Mới | `tools/ifc_read.py` |
| 7 | `playbook_query_breakers` (T8) | Playbook | Mới | `tools/ifc_read.py` |
| 8 | `panel_get_load_summary` (T1) | Tính toán | Mới | `tools/panel_calc.py` |
| 9 | `panel_suggest_topology` (T2) | Tính toán | Mới | `tools/panel_calc.py` |
| 10 | `panel_suggest_location` (T12) | Hình học | Mới | `tools/panel_placement.py` |
| 11 | `panel_select_breaker` (T3) | Tính toán | Mới | `tools/panel_calc.py` |
| 12 | `panel_select_rccb` (T4) | Tính toán | Mới | `tools/panel_calc.py` |
| 13 | `panel_select_cabinet` (T5) | Tính toán | Mới | `tools/panel_calc.py` |
| 14 | `panel_validate_schedule` (T6) | Kiểm tra | Mới | `tools/panel_validation.py` |
| 15 | `draft_save_panel_schedule` (T9) | Lưu | Mới | `tools/panel_write.py` |

---

## A. Tool Agent gọi — Đọc dữ liệu IFC (tái sử dụng Phase 1)

### 1. `ifc_get_storeys`
- **Mục đích:** Lấy danh sách các tầng của công trình.
- **Đầu vào:** không bắt buộc (đọc từ IFC của project).
- **Đầu ra:** mỗi tầng gồm `storey_id`, tên, cao độ.
- **Dùng khi:** xác định số tầng để quyết định topology tủ và gán tủ vào tầng.

### 2. `ifc_get_spaces`
- **Mục đích:** Lấy danh sách phòng/không gian, tùy chọn lọc theo tầng.
- **Đầu ra:** `space_id`, tên, loại không gian, diện tích, đường biên, tầng chứa.
- **Dùng khi:** chọn không gian đặt tủ (hành lang, cầu thang, phòng kỹ thuật, kho) và loại trừ khu ẩm.

### 3. `ifc_list_placed_devices`
- **Mục đích:** Liệt kê thiết bị đã đặt và đã duyệt ở Phase 1.
- **Đầu ra:** mỗi thiết bị gồm `device_id`, loại, vị trí, phòng, tầng, nhóm tải.
- **Dùng khi:** đây là đầu vào để gom thiết bị vào mạch, và để tránh đặt tủ đè lên thiết bị.

---

## B. Tool Agent gọi — Tra cứu Playbook / Catalog

### 4. `playbook_get_terminal_class` (tái sử dụng)
- **Mục đích:** Tra lớp đầu cuối của thiết bị, trong đó có `nhom_mach` (chiếu sáng, ổ cắm, chuyên dụng).
- **Dùng khi:** phân nhóm mạch; đây là căn cứ chính để Agent biết thiết bị nào được phép gộp chung.

### 5. `playbook_get_load_class` (tái sử dụng)
- **Mục đích:** Tra lớp tải (công suất, hệ số công suất, hệ số đồng thời nếu có) của thiết bị.
- **Dùng khi:** tính dòng điện mạch và tải tổng.

### 6. `playbook_query_panels` (T7, mới)
- **Mục đích:** Tra danh mục tủ phân phối trong bảng `tu_phan_phoi`.
- **Đầu vào:** bộ lọc tùy chọn (số pha, dòng định mức chính, số vị trí mô đun tối thiểu, kiểu lắp).
- **Đầu ra:** danh sách tủ gồm mã catalog, số vị trí mô đun, dòng định mức, số pha, **kích thước vật lý (rộng/cao/sâu)** và **kiểu lắp (âm tường/nổi)**.
- **Lưu ý:** hai cột kích thước và kiểu lắp là điều kiện để `panel_suggest_location` kiểm tra va chạm. Nếu catalog chưa có, phải bổ sung dữ liệu trước.

### 7. `playbook_query_breakers` (T8, mới)
- **Mục đích:** Tra danh mục CB/MCB và RCCB (từ `thiet_bi_dong_cat` và `mo_dun_thiet_bi`, nhóm cầu dao chống dòng rò).
- **Đầu vào:** loại (CB hoặc RCCB), số cực, dòng định mức tối thiểu.
- **Đầu ra:** mã catalog, dòng định mức, số cực, bề rộng mô đun.

---

## C. Tool Agent gọi — Tính toán và gợi ý

### 8. `panel_get_load_summary` (T1, mới)
- **Mục đích:** Tổng hợp phụ tải để làm đầu vào thiết kế tủ.
- **Đầu vào:** `scope_type` (tầng hoặc toàn tòa nhà), `scope_id`.
- **Đầu ra:** tổng W và VA của tòa nhà; theo từng tầng, tải chia theo nhóm mạch (chiếu sáng, ổ cắm, điều hòa, nóng lạnh...) kèm số lượng thiết bị; **tâm tải của từng tầng** (cần cho việc đặt tủ).
- **Logic:** gọi `calc_preliminary_load` đã có, rồi gom nhóm theo `nhom_mach` của playbook.
- **Vì sao rule-based:** phụ tải là phép cộng cơ học.

### 9. `panel_suggest_topology` (T2, mới)
- **Mục đích:** Gợi ý cấu trúc tủ (chỉ 1 tủ chính, hoặc tủ chính + tủ tầng).
- **Đầu vào:** tóm tắt tòa nhà, tải từng tầng.
- **Đầu ra:** danh sách tủ đề xuất (vai trò, tầng, tủ cha, tầng được cấp điện), lý do, các phương án thay thế.
- **Logic:** if/else theo số tầng, tổng tải và cấu hình trong `cau_hinh_cong_trinh`.
- **Lưu ý:** chỉ là baseline. Agent là người quyết định topology cuối cùng.

### 10. `panel_suggest_location` (T12, mới) — đặt vị trí vật lý của tủ
- **Mục đích:** Đề xuất các vị trí đặt tủ cụ thể trong IFC, đã xếp hạng.
- **Đầu vào:** vai trò tủ (chính/tầng), kích thước và kiểu lắp lấy từ catalog, `storey_id`, tâm tải của tầng, điểm cấp điện vào (nếu có), vị trí tủ tầng dưới (nếu đã chốt).
- **Đầu ra:** danh sách ứng viên đã xếp hạng, mỗi ứng viên gồm: phòng/không gian (`space_id`), tường (`wall_id`), tọa độ, hướng mặt tủ, độ cao lắp, điểm số, lý do.
- **Cách sinh và chấm điểm:**
  - Chỉ chọn loại không gian phù hợp (hành lang, cầu thang, phòng kỹ thuật, kho); loại khu ẩm và phòng không được phép.
  - Sát tường và còn khoảng trống thao tác phía trước tủ.
  - Không đè lên cửa, vùng mở cửa hay thiết bị đã đặt ở Phase 1.
  - Gần tâm tải để ngắn dây.
  - Tủ tầng thẳng trục đứng với tủ tầng dưới (trong dung sai).
  - Tủ chính nằm ở tầng có điểm cấp điện vào.
- **Ngưỡng:** khoảng trống thao tác, độ cao lắp và dung sai thẳng trục lấy từ Playbook, không hard-code.
- **Vai trò Agent:** chọn trong các ứng viên và viết lý do (ví dụ "gần tâm tải, cùng trục với tủ tầng dưới, không nằm trong khu ẩm").
- **Điều kiện cần:** phải chốt hệ tọa độ duy nhất (toàn cục hay cục bộ theo tầng) và catalog phải có kích thước tủ.
- **Dự phòng:** nếu IFC thiếu dữ liệu không gian, trả cảnh báo rõ ràng thay vì đặt bừa.

### 11. `panel_select_breaker` (T3, mới)
- **Mục đích:** Chọn CB/MCB cho một mạch.
- **Đầu vào:** tải W, tải VA, số pha, điện áp, hệ số công suất.
- **Đầu ra:** dòng tính toán, CB đề xuất (mã catalog, dòng định mức, số cực), căn cứ chọn (công thức và số liệu), phương án thay thế, cảnh báo (ví dụ dòng sát ngưỡng).
- **Logic:** I_tt = P / (U × cosφ); chọn CB có dòng định mức ≥ I_tt từ `thiet_bi_dong_cat`.
- **Lưu ý:** mạch 3 pha phải ra CB 3 hoặc 4 cực.

### 12. `panel_select_rccb` (T4, mới)
- **Mục đích:** Chọn RCCB cho một nhóm mạch.
- **Đầu vào:** danh sách mạch thuộc nhóm, dòng lớn nhất cần bảo vệ.
- **Đầu ra:** RCCB đề xuất (mã, dòng định mức, số cực), các mạch được bảo vệ, căn cứ chọn.
- **Logic:** dựa trên tổng dòng nhánh cần bảo vệ, tra từ `mo_dun_thiet_bi`.
- **Ràng buộc:** dòng CB nhánh ≤ dòng RCCB.

### 13. `panel_select_cabinet` (T5, mới)
- **Mục đích:** Chọn tủ từ catalog theo số vị trí mô đun.
- **Đầu vào:** tổng bề rộng mô đun (mm), số pha, dòng định mức của main breaker.
- **Đầu ra:** tủ đề xuất, số vị trí cần, số vị trí của tủ, % dự phòng, căn cứ chọn.
- **Logic:** tổng vị trí = cộng (bề rộng minh họa / 18) của từng thiết bị; chọn tủ có `so_vi_tri_mo_dun` ≥ tổng và dòng định mức ≥ dòng tổng.
- **Lưu ý:** chọn tủ xong, kích thước thật có thể không vừa chỗ đã chọn. `panel_validate_schedule` sẽ bắt lỗi này.

---

## D. Tool Agent gọi — Kiểm tra và lưu

### 14. `panel_validate_schedule` (T6, mới)
- **Mục đích:** Kiểm tra toàn bộ phương án tủ trước khi lưu.
- **Đầu vào:** toàn bộ phương án (cấu trúc tủ, mạch, CB/RCCB, tủ, vị trí).
- **Đầu ra:** `valid`, danh sách lỗi, cảnh báo, gợi ý sửa. Cùng định dạng `validation_result` của Phase 1.
- **Nhóm check về điện:**
  - Mỗi thiết bị đã duyệt thuộc đúng 1 mạch; không có thiết bị mồ côi.
  - Dòng mạch ≤ dòng CB; dòng CB ≤ dòng RCCB.
  - Tổng vị trí mô đun ≤ số vị trí của tủ.
  - Dòng tổng ≤ dòng định mức của tủ.
  - Mạch 3 pha dùng CB 3 hoặc 4 cực.
- **Nhóm check về vị trí:**
  - Mỗi tủ có vị trí hợp lệ, nằm trong không gian cho phép.
  - Không va chạm với thiết bị hoặc cửa; đủ khoảng trống thao tác phía trước.
  - Tủ tầng thẳng trục theo dung sai.
  - Chiều dài cáp ước tính từ tủ đến thiết bị xa nhất vượt ngưỡng thì cảnh báo sụt áp.
  - Tủ chính nằm đúng tầng cấp điện vào.
- **Câu hỏi mở:** lỗi vị trí chặn lưu hay chỉ cảnh báo (cần chốt).

### 15. `draft_save_panel_schedule` (T9, mới)
- **Mục đích:** Lưu bản nháp phương án tủ, chuyển trạng thái sang `REVIEW_PANELS`.
- **Đầu vào:** toàn bộ phương án, gồm cả vị trí vật lý của từng tủ và lý do thiết kế.
- **Các bước nội bộ:**
  1. Validate đầu vào.
  2. Kiểm tra `source_file_id` (IFC điện từ Phase 1).
  3. Kiểm tra `placement_plan_id` đã được duyệt.
  4. Gọi `panel_validate_schedule` nội bộ.
  5. Lưu vào `phien_ban_phuong_an_tu_dien`.
  6. **Backend tự gọi `sld_generate`** để sinh SVG và `element_index`, lưu cùng bản ghi.
- **Đầu ra:** `plan_id`, `version`, `status = pending_review`, `diff_summary`.
- **Lưu ý:** Agent không nhận SVG trong kết quả, để tiết kiệm token.

---

## E. Thành phần backend — không thuộc tool set của Agent

### `sld_generate` (T10, nâng cấp)
- **Ai gọi:** backend, tự động khi lưu draft và khi kỹ sư sửa phương án.
- **Mục đích:** Sinh sơ đồ đơn tuyến tương tác.
- **Đầu vào:** phương án tủ đã lưu.
- **Đầu ra:**
  - **SVG** gồm busbar, main breaker, từng mạch (nhánh đứng, CB, RCCB nếu có, tên mạch, tải), nhánh từ tủ chính sang tủ tầng.
  - **`element_index`**: bảng ánh xạ ID phần tử SVG sang thực thể (tủ, mạch, CB, RCCB, busbar).
- **Cơ chế bấm để xem thông tin:**
  - SVG **chỉ mang ID**, thông tin thật nằm ở `sld_data`; front-end tra cứu khi có sự kiện click.
  - ID phải **ổn định giữa các version**, dựa trên `panel_id` và `circuit_no`, không dựa trên số thứ tự lúc render.
  - SVG phải được **nhúng inline** vào trang review (thẻ ảnh không bắt được click).
  - Giữ tooltip đơn giản (tên và tải) trong SVG để bản tải về vẫn đọc được.
  - Tên lấy từ DB phải được escape khi đưa vào SVG.
- **Thông tin hiển thị khi bấm:**

| Bấm vào | Hiển thị |
|---|---|
| Tủ | Tên, loại, mã catalog, tầng, vị trí vật lý (phòng, tường, tọa độ), main breaker, tổng tải W/VA, % dự phòng mô đun, danh sách mạch, cảnh báo của tủ, lý do thiết kế |
| Mạch | Thiết bị, tải, I_tt, CB và căn cứ chọn, nhóm RCCB, pha |
| CB / RCCB | Mã catalog, dòng định mức, số cực, các mạch được bảo vệ |
| Thiết bị | Thông tin thiết bị, đồng thời highlight trên mặt bằng |

- **Liên kết hai chiều với viewer mặt bằng:** bấm tủ trên SLD thì highlight tủ trên mặt bằng, và ngược lại.
- **Xuất file:** bản tải về là SVG/PDF tĩnh (mất tương tác).

### `panel_modify_circuit` (T11, mở rộng)
- **Ai gọi:** kỹ sư, qua giao diện review (không phải Agent).
- **Thao tác hỗ trợ:**
  - Chuyển thiết bị giữa các mạch.
  - Thêm hoặc bớt mạch.
  - Override CB/RCCB.
  - **Di chuyển tủ** (mới): hệ thống chạy lại check va chạm và khoảng trống.
- **Kết quả:** lưu version mới, validate lại, SLD sinh lại, quay về `REVIEW_PANELS`.
- **Câu hỏi mở:** kỹ sư có được thêm/xóa tủ hay chỉ sửa mạch và di chuyển tủ.

### `calc_preliminary_load` (đã có)
- **Ai gọi:** `panel_get_load_summary` gọi nội bộ, và Orchestrator dùng để dựng context.
- **Mục đích:** Tính phụ tải sơ bộ theo phạm vi tòa nhà/tầng.

---

## F. Luồng gọi tool của Agent

1. `panel_get_load_summary`: biết tải từng phòng và tầng.
2. `panel_suggest_topology`: lấy baseline, Agent quyết định số tủ.
3. `panel_suggest_location`: lấy ứng viên vị trí, Agent chọn và ghi lý do.
4. Agent phân nhóm mạch, rồi `panel_select_breaker` cho từng mạch.
5. `panel_select_rccb`, rồi `panel_select_cabinet`.
6. `panel_validate_schedule` (gồm check vị trí); sửa nếu có lỗi.
7. `draft_save_panel_schedule`; backend tự sinh SVG và index.

Thứ tự 2 trước 3 là bắt buộc: topology quyết định có mấy tủ rồi mới tìm chỗ đặt.

---

## G. Việc cần chốt trước khi implement

| # | Vấn đề | Tool bị ảnh hưởng |
|---|--------|-------------------|
| 1 | Hệ tọa độ duy nhất (toàn cục hay cục bộ theo tầng) | #10, #14, writer IFC |
| 2 | Catalog `tu_phan_phoi` đã có kích thước vật lý và kiểu lắp chưa | #6, #10 |
| 3 | Điểm cấp điện vào lấy từ đâu (khảo sát hay hỏi kỹ sư) | #10, #14 |
| 4 | Lỗi vị trí là chặn lưu hay chỉ cảnh báo | #14, #15 |
| 5 | Kỹ sư có được thêm/xóa tủ không | T11 |
| 6 | Phân pha cân bằng cho hệ 3 pha: rule hay Agent | #9, #14 |
| 7 | Có cần nhiều phương án tủ song song (A/B) không | #15, schema |
