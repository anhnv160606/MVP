# Session handoff

## F051 — Điều hòa, bình nóng lạnh, quạt hút do engine đặt, không LLM → `in_progress` — 2026-12-15

### Đã hoàn thành
- Quyết định người dùng 2026-12-15: engine thuần đặt **điều hòa, bình nóng lạnh, quạt hút**; máy bơm và thiết bị cố định khác giữ nguyên (Agent đặt). WC nhỏ hết chỗ ngoài vùng sen → nâng bình để đáy ≥ 2,25 m; trần không đủ → báo kỹ sư. Quy tắc chi tiết của quạt hút do Agent tự chọn, người dùng chưa duyệt từng giá trị.
- `docs/architecture.md` §10.13 mới (sửa §7.4, §10.2, §10.11, §14.3); `docs/playbook-assumptions.md`.
- Migration `20261216000000_appliance_placement_rules.sql`: **đã áp project test**, chưa áp project chính.
- Engine `engines/devices/appliance_plan.py`; seed cùng ổ cắm trước khi Agent chạy (`RoomTools.seed_devices()`, đổi tên từ `seed_outlets()`; `PlacementService.replace_engine_devices()`, đổi tên từ `replace_outlets()`).
- Sửa kèm: (1) điểm chờ của máy engine đặt nằm **cạnh** máy thay vì sau thân máy; (2) điểm chờ của máy Agent/engine đặt không còn bị đếm là thiết bị thứ hai khi so với số lượng bảng hỏi (trước đây bảng hỏi 2 máy, đặt 1 máy vẫn báo đủ).

### Kiểm chứng
- Unit 752 passed (chạy với `env -u DEV_TOOLS_ENABLED`: shell phiên này có sẵn biến đó làm `test_router_only_mounted_when_dev_tools_enabled` lỗi, không liên quan F051). mypy đạt. check-architecture đạt. `check.sh`: chỉ ruff/format lỗi ở `extract_storeys.py` (có từ trước)
- `ctr.ifc` với playbook đọc từ project test, số máy giả định: 8 điều hòa, 3 bình, 3 quạt đều đặt được, không issue ERROR. Lần chạy này phát hiện và sửa: bình đè vách ngăn bên trong WC tầng 2 (IfcSpace gộp cả sảnh đệm); mặt bằng GIAN THỜ lẹm vào tường bị nhận nhầm là vách.
- **Đổi test cũ (AGENTS.md §2)**: `test_playbook_snapshot.py`, `test_survey.py` thêm `appliance_rules` vào danh sách trường không có trong snapshot cũ; `test_device_form.py`, `test_room_tools.py` chỉ đổi tên hàm seed.
- **Không chạy** integration cloud/e2e, LLM thật, trình duyệt.

### Còn lại / rủi ro
- **Server 8000 phải khởi động lại**, rồi chạy lại stage devices để ghim playbook mới.
- Code mới đọc bảng `quy_tac_dat_thiet_bi`: phải áp migration lên project chính trước khi chạy code này ở đó (cần người dùng cho phép).
- Validator chưa kiểm tra vách ngăn bên trong phòng cho thiết bị khác (ổ cắm, thiết bị Agent/kỹ sư đặt).
- Tường giáp nhà hàng xóm được coi là tường ngoài (IFC không có nhà bên) → quạt gắn tường có thể chọn tường đó.
- Trần < 2,45 m không đủ chỗ treo điều hòa theo giá trị hiện tại → báo kỹ sư.
- Cassette/âm trần nối ống gió, heat pump, NLMT chưa có quy tắc.

### Hiệu năng
- `ctr.ifc`: cả lượt seed ~17 s khi đã có cache cửa; đọc cửa lần đầu ~130 s như trước.

### File đã sửa
- Mới: `engines/devices/appliance_plan.py`, `supabase/migrations/20261216000000_appliance_placement_rules.sql`, `tests/unit/engines/test_appliance_plan.py`, `tests/unit/phase1/test_engine_appliances.py`.
- Sửa: `agent/{context_builder,runtime}.py`, `agent/prompts/phase_devices.py`, `contracts/{placement,playbook}.py`, `database/playbook_store.py`, `engines/terminals/points.py`, `engines/validation/placements.py`, `tools/phase1/{device_form,placement_drafts,room_tools}.py`, `tests/support/playbook_fixture.py`, `tests/unit/database/test_playbook_snapshot.py`, `tests/unit/phase0/test_survey.py`, `tests/unit/phase1/{test_device_form,test_room_tools}.py`, docs, `feature_list.json`.
- Không commit (không do phiên này sửa): `api/frontend.py`, `tests/unit/api/test_frontend_ui.py`, `ifc_engine/reader.py`, `uv.lock`, `tests/unit/phase0/test_wall_axis.py`, dwg/xlsx, `out/`, `.claude/`.

## F047 — Kỹ sư thêm, sửa, xóa thiết bị bằng form; Hoàn tác/Làm lại mọi stage → `in_progress` — 2026-12-15

### Đã hoàn thành
- Quyết định người dùng 2026-12-15: kỹ sư sửa/thêm/xóa được mọi phần tử hệ thống thiết kế, có undo/redo và ô nhập thông tin; sửa vị trí ngay trên mặt bằng; form thêm đầy đủ như form sửa. Chia F047 (nền chung + Thiết bị), F048 (Tủ & mạch), F049 (Đi tuyến), F050 (Tiết diện).
- Đề xuất đã nêu với người dùng, người dùng không phản đối: cao độ kỹ sư nhập khác playbook → cảnh báo; tuyến/cáp 1–1 với mạch nên chỉ thêm/xóa ở Tủ & mạch; xóa điểm chờ của thiết bị còn tồn tại → cảnh báo.
- `docs/architecture.md` §8.3.1, §8.3.2, §10.12 mới; §10.11, §16.1, §16.2 cập nhật.
- Backend: `tools/phase1/device_form.py`, `agent/draft_history.py`, `contracts/editing.py`, `Orchestrator.restore_draft()/edit_form()`, 3 route `draft/form|undo|redo`, `PlacementPayload.removed_ids`. Không cần migration.
- Sửa kèm: thiết bị kỹ sư đã khóa không còn mất/bị `LOCK_CONFLICT` khi Agent lưu lại phòng mà không gửi nó; xóa đèn gỡ luôn khỏi công tắc.
- UI: nút Sửa/Xóa (mặt bằng và bảng Review), "Thêm thiết bị" thay "Thêm ổ cắm", kéo thiết bị mở form, Hoàn tác/Làm lại, "Mở lại để sửa", danh sách "Kỹ sư đã xóa".

### Kiểm chứng
- Unit 726 passed; `tests/integration/api/test_device_edit_routes.py` 2 passed (fake store, không cloud). check-architecture đạt. `check.sh`: chỉ ruff/format lỗi ở `extract_storeys.py` (có từ trước).
- Chrome headless, server tạm với fake store trên `Ifc4_SampleHouse.ifc`: sửa cao độ 0,4→0,55, Ctrl+Z, Ctrl+Y, kéo/bấm/gõ x, thêm điều hòa, xóa, duyệt, mở lại để sửa; 0 lỗi JS.
- **Đổi kỳ vọng test (AGENTS.md §2)**: `test_plan_add_outlet_ui.py` → `test_plan_edit_ui.py` vì nút "Thêm ổ cắm"/`addOutletOperation()` bị thay bằng form đầy đủ; phần `spaceAt()` giữ nguyên.
- **Không chạy** integration cloud/e2e.

### Còn lại / rủi ro
- **Server 8000 của người dùng phải khởi động lại** mới có API mới.
- `ctr.ifc`: đọc cửa ~168 s, một lần mỗi tiến trình server. Form mở được sớm hơn nhưng lần **lưu** đầu tiên phải chờ phần còn lại. Chưa thử form trên `ctr.ifc` qua trình duyệt.
- `tests/integration/api/test_stage_routes.py::test_stage_run_events_draft_and_approve` lỗi từ F046 (chờ 3 thiết bị, seed ổ cắm cho 11), đã xác nhận trên commit e3195f0; chưa sửa.
- F048–F050: form cho tủ/mạch, tuyến, tiết diện (hiện vẫn dùng form theo trường). Undo/redo đã chạy cho các stage này.

### Hiệu năng
- `ctr.ifc` (11 phòng): mở IFC 4,0 s; hình học phòng 2,4 s; cửa 168 s; đọc lại từ cache ~0 s.

### File đã sửa
- Mới: `agent/draft_history.py`, `contracts/editing.py`, `tools/phase1/device_form.py`, `api/static/entity_form.js`, `tests/unit/agent/test_draft_history.py`, `tests/unit/phase1/test_device_form.py`, `tests/integration/api/test_device_edit_routes.py`.
- Sửa: `agent/{orchestrator,runtime,runtime_panels,runtime_sizing}.py`, `api/routes/stages.py`, `api/static/{app.js,index.html,plan.js,styles.css,ui.js}`, `contracts/placement.py`, `database/revision_store.py`, `engines/devices/slots.py`, `engines/terminals/points.py`, `engines/validation/placements.py`, `tools/phase1/placement_drafts.py`, `tests/unit/api/test_plan_edit_ui.py` (đổi tên), `docs/architecture.md`, `feature_list.json`, `session-handoff.md`.
- Không commit (không do phiên này sửa): `api/frontend.py`, `tests/unit/api/test_frontend_ui.py`, `ifc_engine/reader.py`, `uv.lock`, `tests/unit/phase0/test_wall_axis.py`, dwg/xlsx, `out/`, `.claude/`.

## F046 — Rút LLM khỏi đặt ổ cắm; kỹ sư thêm/kéo ổ trên mặt bằng; khe hở nội thất–tường riêng → `in_progress` — 2026-12-15

### Đã hoàn thành
- Phân tích trace Agent của test4 (`/dev/agent/runs`): 4 ổ `O*` phòng khách = O9/O10 (lần chạy 02:37) + O11/O12 (lần chạy 02:55) cho **cùng kệ TV**, vì brief không cho biết ổ nào đã phục vụ mục thiếu và không có vị trí nội thất; O12 trùng A2. Kệ TV cách mặt tường W1 ~1,0 m → `khong_sat_tuong`.
- Quyết định người dùng 2026-12-15: (1) rút LLM khỏi ổ cắm; (2) ổ thiếu để kỹ sư thêm tay (không cho engine tự lấp); (3) kỹ sư bấm lên mặt bằng để thêm ổ; (4) tham số khe hở riêng, giữ `SAT_TUONG` 0,4 m cho việc chặn ổ sau nội thất.
- `docs/architecture.md` §10.11 mới; `docs/playbook-assumptions.md`.
- Migration `20261215000000_outlet_wall_reach.sql` (`BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M` = 1,2 m): **đã áp project test**, chưa áp project chính. Tham số tuỳ chọn (thiếu → dùng `SAT_TUONG` + note `PLAYBOOK_MISSING_DATA`).
- Backend: `RoomTools.seed_outlets()` → `PlacementService.replace_outlets()` (gọi trong `PlacementBackend.run_agent()` trước Agent); brief/prompt/`placement_upsert_room` bỏ ổ cắm; `placement_modify_draft` của Agent không đụng ổ cắm; `RoomTools.engineer_operations()` (add dạng gọn `point` → bắt tường gần nhất, cao độ/lớp đầu cuối theo quy tắc phòng, khóa `position_m`; kéo ổ bắt vào tường + đổi `host_id`), gọi từ `DevicesEditor.modify()`.
- UI: nút "Thêm ổ cắm" (bật khi "Kéo thả"), bấm lên mặt bằng → tìm phòng (`ui.js::spaceAt`) → bảng xác nhận → `draft/operations`.

### Kiểm chứng
- Unit 708 passed. Test mới: 6 test F046 trong `tests/unit/phase1/test_room_tools.py`, 2 test trong `tests/unit/engines/test_outlet_plan.py`, `tests/unit/api/test_plan_add_outlet_ui.py` (2).
- **Đổi kỳ vọng test (AGENTS.md §2)** vì hành vi mới:
  - `test_room_tools.py`: test F040–F045 đặt ổ theo slot `O*` dùng `save_room(..., allow_outlets=True)`; brief không còn slot `O*`/`REQ-1` (ổ cắm); khóa ổ: Agent lưu phòng thiếu ổ khóa giờ **giữ** ổ đó thay vì `LockConflict`.
  - `test_outlet_plan.py::test_not_against_wall_...`: kệ TV dời ra giữa phòng (cách tường 1,4 m) vì 1,0 m giờ đã được coi là tựa tường.
  - `test_placement_validate.py::test_engineer_unlock_then_agent_may_edit`: Agent không được xóa ổ cắm dù đã mở khóa; phần "Agent sửa sau khi mở khóa" chuyển sang hộp nối.
  - `test_dev_candidates.py`: lấy slot `O*` từ `RoomTools.slots()`.
- `check.sh`: chỉ ruff/format lỗi ở `extract_storeys.py` (file người dùng, có từ trước). check-architecture đạt.
- Trình duyệt (server 8000 của người dùng, project test4, TẦNG 1): nút "Thêm ổ cắm", bấm trong phòng khách nhận đúng "PHÒNG KHÁCH", bảng xác nhận; **đã bấm Hủy, không ghi**.
- Dữ liệu thật test4 với tham số mới (script chỉ đọc): phòng khách A3 `tivi` W1@10.03 0,4 m, A4 `tivi_treo` W1@9.73 1,2 m, không còn mục thiếu, đủ 6 ổ.
- **Không chạy** integration/e2e (lô backend + UI, theo cách làm thường trực).

### Còn lại / rủi ro
- **Server 8000 phải khởi động lại** mới có code backend mới (seed, add dạng gọn); draft test4 hiện ghim snapshot playbook cũ → chạy lại stage devices để lấy tham số mới.
- Kỹ sư xóa một ổ `A*` thì lần Agent chạy lại seed đặt lại ổ đó (chưa ghi nhớ ổ bị bỏ).
- Yêu cầu bảng hỏi loại ổ cắm (gồm máy giặt/máy sấy "Ổ cắm hoặc đấu cố định") giờ do kỹ sư xử lý → `REQUIREMENT_UNPLACED` cho tới khi kỹ sư thêm.
- Integration `tests/integration/agent/test_phase1_flow_fake_llm.py` có thể cần cập nhật (LLM giả đặt ổ O*) — chưa chạy; 5 lỗi integration cũ của F045 vẫn còn.
- Áp migration lên project chính (cần người dùng cho phép).

### File đã sửa
- Mới: `supabase/migrations/20261215000000_outlet_wall_reach.sql`, `tests/unit/api/test_plan_add_outlet_ui.py`.
- Sửa: `engines/devices/outlet_plan.py`, `engines/devices/slots.py`, `tools/phase1/room_tools.py`, `tools/phase1/placement_drafts.py`, `agent/runtime.py`, `agent/context_builder.py`, `agent/prompts/phase_devices.py`, `api/static/{index.html,plan.js,ui.js,styles.css}`, `tests/support/playbook_fixture.py`, `tests/unit/engines/test_outlet_plan.py`, `tests/unit/phase1/test_room_tools.py`, `tests/unit/phase1/test_placement_validate.py`, `tests/unit/api/test_dev_candidates.py`, `docs/architecture.md`, `docs/playbook-assumptions.md`, `feature_list.json`, `session-handoff.md`.
- Không commit (của người dùng): `ifc_engine/reader.py`, `uv.lock`, `tests/unit/phase0/test_wall_axis.py`, `extract_storeys.py`, dwg/xlsx, `out/`, `.claude/`.

## F045 — Ổ cắm tự động theo nội thất IFC + quy tắc loại phòng → `in_progress` — 2026-12-11

### Đã hoàn thành
- Người dùng giao toàn quyền sửa phase đặt thiết bị (trước mắt ổ cắm), tham khảo ptdconcept.com và bản vẽ điện `1. DIEN_NUOC.dwg` của ctr.ifc (đã đổi sang DXF bằng LibreDWG trong scratchpad, không commit). Quyết định 2026-12-11: ổ chung 0,4 m; ổ WC chống nước 3 cực theo QCVN 12:2014/BXD; cách chậu rửa 0,6 m, bếp nấu 0,5 m (thông lệ VN).
- Hướng mới: **engine quyết định, LLM xử lý ngoại lệ** (`docs/architecture.md` §10.10; §10.9 ghi chú thay thế).
- Migration `20261213000000_outlet_furniture_rules.sql`: bảng `nhan_dien_noi_that`, `quy_tac_o_cam_phong`, `quy_tac_o_cam` + 7 tham số `BO_TRI_O_CAM_*`. Đã áp **project test** (`bash scripts/test-db.sh push`); **chưa áp project chính**.
- Contract: `FurnitureRule`, `OutletRoomRule`, `OutletRule` (snapshot, trường tuỳ chọn không đổi hash cũ); `FurnitureItem`, `PlannedOutlet`, `UnplacedOutlet`, `OutletPlan`; `RoomBrief.outlets_auto/outlets_missing`.
- `ifc_engine/furniture.py::read_furniture()`, `engines/devices/furniture.py` (phân loại, tách CamelCase), `engines/devices/outlet_plan.py::plan_room_outlets()`, `outlet_candidates.py` tách `wall_sites()/site_reason()` (hành vi F044 không đổi).
- `RoomTools.outlet_plan()`, `placement_upsert_room(auto_outlets=True, skip_outlets=None)`; validator lấy cao độ theo `properties.outlet.rule`/`room_rule`; prompt `phase_devices.py`.
- So với bản vẽ kỹ sư trên ctr.ifc (`scratchpad/scripts/run_plan.py`): phòng ngủ (2 đầu giường 0,65 + 2 ổ 0,4), gian thờ (2 × 1,4 + 1), bếp (tủ lạnh 0,4, hút mùi 1,7, mặt bếp 1,2) khớp; WC 2/3 có ổ 1,2 m chống nước.

### Kiểm chứng
- Unit 698 passed (mới `tests/unit/engines/test_outlet_plan.py` 9 test; `test_room_tools.py::test_auto_outlets_from_engine_are_saved_valid_and_skippable`).
- **Đổi kỳ vọng test (AGENTS.md §2)**:
  - Test F040/F042/F044 cũ trong `tests/unit/phase1/test_room_tools.py` và `tests/unit/api/test_dev_candidates.py` đếm đúng số thiết bị do LLM đặt → truyền `auto_outlets=False`, nội dung kiểm không đổi.
  - `tests/integration/api/test_stage_routes.py`: số thiết bị draft 2 → 3 (thêm 1 ổ A* do engine).
  - `tests/unit/database/test_playbook_snapshot.py::test_luminaire_terminal_class_keeps_old_snapshot_hash` bỏ thêm 3 trường rỗng mới khỏi dict cũ.
- Integration `--run-cloud` (32 phút): 81 passed, 6 failed, 1 skipped. Sau khi sửa `test_stage_routes` (4 passed), còn 5 lỗi **có từ trước, không do F045**:
  - F036: `test_questionnaire_api_flow`, `test_snapshot_reads_migrated_playbook` (đếm 42 tham số), `test_assumed_values_are_flagged` (`muc_khao_sat`).
  - F040: `test_phase1_flow_fake_llm.py` chờ khóa `validation` (RoomSaveOutput giờ có `valid`).
  - F043: `test_orchestrator_fake_llm.py::test_routing_approval...` gọi `panel_save_draft` không còn trong toolset.
- Theo DoD, integration chưa xanh nên **chưa chạy e2e**. `check.sh`: chỉ ruff/format lỗi ở `extract_storeys.py` (file người dùng). check-architecture đạt.

### Còn lại / rủi ro
- Sửa 5 test integration cũ (đổi kỳ vọng test của feature khác → cần người dùng đồng ý) → chạy lại integration → e2e → F045 `pass`.
- Áp migration lên project chính (cần người dùng cho phép).
- ctr.ifc chưa đạt:
  - Kệ TV kê cách tường > 0,4 m → `khong_sat_tuong` (LLM bù).
  - 1 WC nhỏ có lavabo nằm trong vùng sen 1,2 m → 0 ổ + `OUTLET_MIN_COUNT`.
  - Ổ tủ lạnh và ổ mặt bếp sát nhau.
- Hiệu năng: ~11 s/phòng, gần hết ở `BuildingReader.openings()` → `create_shape` (141 lần, ~120 s cho ctr.ifc). Có từ F044, chưa tối ưu.
- Agent chưa chạy với LLM thật.

### File đã sửa
- Mới: `supabase/migrations/20261213000000_outlet_furniture_rules.sql`, `ifc_engine/furniture.py`, `engines/devices/furniture.py`, `engines/devices/outlet_plan.py`, `tests/unit/engines/test_outlet_plan.py`.
- Sửa: `contracts/playbook.py`, `contracts/placement.py`, `database/playbook_store.py`, `engines/devices/outlet_candidates.py`, `engines/validation/placements.py`, `tools/phase1/placement_drafts.py`, `tools/phase1/room_tools.py`, `agent/prompts/phase_devices.py`, `tests/support/playbook_fixture.py`, `tests/unit/database/test_playbook_snapshot.py`, `tests/unit/phase1/test_room_tools.py`, `tests/unit/api/test_dev_candidates.py`, `tests/integration/api/test_stage_routes.py`, `docs/architecture.md`, `docs/playbook-assumptions.md`, `feature_list.json`, `session-handoff.md`.
- Không commit (của người dùng): `ifc_engine/reader.py`, `uv.lock`, `tests/unit/phase0/test_wall_axis.py`, `extract_storeys.py`, dwg/xlsx, `out/`, `.claude/`.

## F044 — Tab dev "Ứng viên ổ cắm" vẽ cả mặt bằng tầng (như viewer.html) → vẫn `in_progress` — 2026-12-11

### Đã hoàn thành
- Yêu cầu người dùng: thay SVG chỉ-một-phòng bằng mặt bằng đầy đủ như `viewer.html`. Đã xác nhận kế hoạch trước khi code.
- `api/static/dev_candidates.js` viết lại: tải `GET /projects/{id}/floor-plan` (endpoint có sẵn, cùng dữ liệu với viewer.html/plan.js) và vẽ cả tầng chứa phòng (`storey_id` = GlobalId tầng): sàn, phòng (nhãn + diện tích), tường, cửa, cầu thang, lan can, nội thất…; bỏ thiết bị điện IFC. Zoom cuộn, kéo, bấm đúp/“Vừa tầng”, “Về phòng”; phòng đang chọn tô viền vàng nét đứt; bấm phòng khác 2 lần → nạp ứng viên phòng đó; bấm ký hiệu → bảng chi tiết bên phải; tooltip tag/lý do loại.
- Lớp phủ engine theo tọa độ thế giới, ký hiệu cỡ cố định trên màn hình: ứng viên (vòng xanh, chấm giữa = neo), LLM chọn (chấm đỏ), bị loại (×), thiết bị khác (ô vuông), tường W* (nét đứt cam) và cửa D*/N* như brief. Bật/tắt từng lớp engine và lớp kiến trúc.
- Hàm thuần mới: `storeyIndex()`, `archShapes()`, `viewBoxOf()`, `storeyBox()`, `overlayMarks()`; bỏ `candidateSvg()`. Không đổi backend.
- `dev.html` (bố cục mới của tab), `dev.css` (style `#c-plan`).

### Kiểm chứng
- Thay đổi test (ghi theo AGENTS.md §2): `tests/unit/api/test_dev_candidates.py::test_dev_candidates_js_draws_layers` (kiểm `candidateSvg`, đã bỏ) → `test_dev_candidates_js_draws_full_storey_with_overlay` (tầng, hình kiến trúc, bỏ thiết bị điện IFC/phần tử không hình, lớp phủ, viewBox lật trục y) + `test_dev_html_has_plan_stage_and_layer_toggles`.
- `check.sh`: unit 688 passed; ruff/format chỉ lỗi ở `extract_storeys.py` (file người dùng, có từ trước). check-architecture đạt.
- Chrome headless trên dữ liệu thật của `Ifc4_SampleHouse.ifc` (candidate_view + extract_floor_plan, fetch giả lập; script trong scratchpad, không commit): Entrance hall hiện cả tầng trệt, O1/O2 LLM chọn, bấm ký hiệu hiện chi tiết.
- **Không chạy** integration/e2e (việc UI, theo yêu cầu thường trực).

### Lưu ý
- Shell của phiên có `DEV_TOOLS_ENABLED=1` trong biến môi trường → `test_router_only_mounted_when_dev_tools_enabled` lỗi nếu chạy trong shell đó (Settings đọc env). Chạy với `env -u DEV_TOOLS_ENABLED`. Không phải lỗi code; có thể cân nhắc cho test monkeypatch.delenv.

### File đã sửa
`api/static/dev_candidates.js`, `api/static/dev.html`, `api/static/dev.css`, `tests/unit/api/test_dev_candidates.py`, `feature_list.json`, `session-handoff.md`.

## F044 — Ứng viên ổ cắm (engine sinh, LLM chọn) + chế độ dev xem trực quan → `in_progress` — 2026-12-08

### Đã hoàn thành
- Quyết định người dùng: ổ cắm theo hướng **engine sinh vị trí hợp lệ, LLM chọn** (linh hoạt cho mọi IFC nhà phố); đặc trưng chỉ dạng tag cho LLM (không vector số); chưa có IFC điện mẫu → tham số giả định; sau này hệ thống học từ file mẫu/phương án kỹ sư sửa.
- `engines/devices/outlet_candidates.py::outlet_candidates()` (thuần, tất định), contract `OutletCandidate`/`RejectedCandidate`/`OutletCandidates`, `RoomBrief.slot_tags`. Thiết kế: `docs/architecture.md` §10.9.
- `RoomTools.outlet_candidates()` thay `outlet_slots` trong brief; phòng không có tường → `notes` `GEOMETRY_MISSING` (trước im lặng). Prompt devices giải thích tag.
- Migration `20261212000000_outlet_candidate_params.sql`: `BO_TRI_O_CAM_LUOI_M` 0,5, `..._CACH_MEP_CUA_M` 0,15, `..._CACH_THIET_BI_M` 0,3, `..._GAN_M` 1,0, `..._TOI_DA_MOI_TUONG` 6 (Cần xác minh).
- Chế độ dev (`DEV_TOOLS_ENABLED=1`, mặc định tắt): `GET /dev/devices/rooms`, `GET /dev/devices/candidates`; tab "Ứng viên ổ cắm" trên `/dev`; `scripts/render_candidates.py <ifc> <thư mục>` (offline).
- Soi SVG trên 2 IFC mẫu: phát hiện và sửa (1) điểm sát nhau → gộp theo một bước lưới, (2) ctr.ifc tách tường thành nhiều đoạn chồng nhau → gộp theo khoảng cách thực giữa các tường (WC 27 → 10 ứng viên), (3) thêm tag `duoi_N*`.

### Kiểm chứng
- `tests/unit` 686 passed (mới: `tests/unit/engines/test_outlet_candidates.py`, `tests/unit/api/test_dev_candidates.py`, 2 test trong `test_room_tools.py`). `tests/e2e` 9 passed. check-architecture đạt; mypy đạt.
- `check.sh` vẫn báo ruff/format **chỉ ở `extract_storeys.py`** (file của người dùng, cố ý không sửa).
- **Không chạy** integration `--run-cloud`.

### Còn lại / rủi ro
- Migration đã áp lên **project test** (`bash scripts/test-db.sh push`, 2026-12-08; đọc lại đủ 5 tham số `BO_TRI_O_CAM_*`). **Chưa áp project chính** (người dùng chọn chỉ project test). Draft/snapshot ghim playbook cũ không có 5 tham số → ổ cắm báo `PLAYBOOK_MISSING_DATA`, không có `O*` cho tới khi áp migration và chạy lại stage devices.
- Chặn vùng cánh cửa **cả hai phía** (reader chưa đọc hướng mở) → tường ngắn có cửa thường không còn ứng viên. Giai đoạn sau: reader đọc `IfcDoor.OperationType`/hướng đặt, thiếu thì log `warning`.
- Tham số giả định, chưa đo độ phủ (cần IFC điện mẫu của kỹ sư). Agent chưa chạy thật với brief mới.
- Bản render ctr.ifc dùng `ifc_engine/reader.py` đang sửa dở (chưa commit) của người dùng.
- Trang `/dev/agent` vẫn public (`PUBLIC_PATHS`), ngoài phạm vi.

### File đã sửa
`engines/devices/outlet_candidates.py` (mới), `contracts/placement.py`, `tools/phase1/room_tools.py`, `tools/phase1/candidate_view.py` (mới), `agent/prompts/phase_devices.py`, `agent/dev_candidates.py` (mới), `api/routes/dev_devices.py` (mới), `api/app.py`, `api/static/dev.html`, `api/static/dev_candidates.js` (mới), `config/settings.py`, `.env.example`, `supabase/migrations/20261212000000_outlet_candidate_params.sql` (mới), `scripts/render_candidates.py` (mới), `tests/support/playbook_fixture.py`, tests mới/sửa ở trên, `docs/architecture.md` §10.9, `feature_list.json`.

## F043 — Tối ưu token Phase 2 (tool gộp + prompt chi tiết) → `in_progress` — 2026-12-08

### Đã hoàn thành
- Nguyên nhân tốn token: chuỗi 7 tool hàm thuần Phase 2 bắt Agent chép toàn bộ `panels/feeders/circuits` (kèm `meta`, `device_ids`) làm tham số ở mỗi bước; kết quả tool bị cắt 6000 ký tự nên nhà nhiều mạch không dựng lại được payload; toolset 21 tool (gồm 7 `ifc_*` + `playbook_get_parameters`).
- `tools/phase2/panel_plan_builder.py::PanelPlanBuilder`: `panel_get_overview` (tải tầng × nhóm mạch, tâm tải, cả 3 mode topology với panel_id/metrics) và `panel_build_plan` (backend chạy topology → propose → calc → balance → RCD → vị trí tủ → `PanelDraftService.save_payload()`; Agent chỉ truyền mode, service_groups, dedicated_device_ids, placements, request_id). Kết quả bảng gọn + issues gom theo mã.
- `PanelDraftService.save_payload()` (tách từ `panel_save_draft`, hành vi không đổi), `storey()`; `panel_get_draft(compact=True)` mặc định bỏ `meta`, rút `device_ids` thành `device_count`.
- `TOOLSETS[panels]` 21 → 6 tool; đối soát bỏ `panel_build_plan`. Tool cũ vẫn đăng ký (API/test).
- Prompt `agent/prompts/phase_panels.py` viết **chi tiết hơn** theo yêu cầu người dùng (không rút ngắn): bối cảnh, mô tả tool, quy trình A (mới) / B (phản hồi kỹ sư) / C (đối soát), tiêu chí chọn mode theo metrics, xử lý từng mã lỗi, định dạng câu trả lời. `build_panel_prompt` không đổi.
- Docs: `docs/architecture.md` §7.2, §11.1, §11.4.1 (mới).

### Benchmark token (`uv run python scripts/compare_panels_tokens.py`)
Sample house, bố trí thiết bị mọi phòng (27 thiết bị cần cấp điện), nguồn 1P-TT, ước lượng ký tự/4, kết quả tool cắt 6000:

| | Tool | Ký tự tĩnh (prompt + schema) | Vòng | Prompt token | Completion token | Tổng |
|---|---|---|---|---|---|---|
| Trước F043 (luồng tối thiểu của prompt cũ) | 21 | 38 177 | 11 | ~158 927 | ~4 354 | ~163 281 |
| F043 | 6 | 18 864 | 3 | ~16 054 | ~37 | ~16 091 (0,099×) |

Kết quả overview 1 927 ký tự, build 3 567 ký tự (< 6000). Prompt mới dài hơn nhưng schema giảm mạnh nên phần tĩnh vẫn giảm một nửa. Draft trong benchmark `valid=false` vì playbook test không có quy tắc phân mạch cho nhóm ổ cắm và ổ cắm không có p_w (DEVICE_UNASSIGNED ×8) — giới hạn dữ liệu test, giống ở cả hai luồng.

### Kiểm chứng
- `tests/unit` 674 passed (mới `tests/unit/tools/test_panel_plan_builder.py`, 7 test).
- Integration không cloud: 19 passed, 69 skipped. **Không chạy `--run-cloud`** (còn 3 lỗi F036 đã biết → mức 2 không đạt được).
- `tests/e2e` 9 passed.
- `check-architecture.sh` đạt; `check.sh` chỉ lỗi ruff ở `extract_storeys.py` (file người dùng, có từ trước).

### Đổi kỳ vọng test (nêu rõ theo AGENTS.md §2)
- `tests/e2e/test_phase2_flow.py`: kịch bản LLM đổi sang `panel_get_overview` → `panel_build_plan` (centralized, tủ tổng lắp nổi như trước). Assert `panel_validate`/`panel_save_draft` thay bằng kết quả `panel_build_plan` (`valid`, version 1, SLD ready); thêm assert tool cũ không có trong toolset. Các assert draft/sửa/duyệt/apply/IFC giữ nguyên.
- `tests/e2e/test_sizing_flow.py`: bỏ nhóm RCD dựng tay `RCD-1`; thêm quy tắc RCD test (`quy_tac_bao_ve_dong_ro`, RCCB chung 30 mA loại A) để `panel_build_plan` tự gom; assert `rcd_selections` khớp id nhóm RCD của draft panels và nhóm gồm mọi mạch có tải.
- `tests/e2e/test_routing_flow.py`: **sửa ngoài phạm vi** — assert `last_error` hỏng do thay đổi chưa commit của phiên "Sửa lỗi model" (orchestrator thêm `message`); đổi sang so `code`/`stage` + kiểm tra `message` nêu tham số thiếu.

### Việc còn lại / rủi ro
- Chạy Agent thật (OpenRouter) để đo token thực tế qua `/dev` và xem Agent có theo quy trình mới không (cần người dùng cho phép).
- Integration `--run-cloud` sau khi sửa 3 test F036.
- `overrides` chỉ gồm mạch chuyên dụng/nhóm dịch vụ/ưu tiên vị trí; gộp/tách mạch theo phòng phải qua `panel_modify_draft`.
- Tủ cùng tầng (tủ tổng + tủ tầng khi `TU_TONG_KIEM_TU_TANG=false`) được đặt độc lập; validation kiểm va chạm sau.
- `IFC_READ_TOOLS` trong `agent/pipeline.py` không còn stage nào dùng (giữ lại).
- Chưa commit: cây làm việc còn thay đổi chưa commit của phiên "Sửa lỗi model" (orchestrator, llm/…, docs §8.5) và thay đổi của người dùng (`ifc_engine/reader.py`, `test_wall_axis.py`, xlsx); `test_routing_flow.py` phụ thuộc thay đổi orchestrator đó.

### File đã sửa / thêm
tools/phase2/panel_plan_builder.py (mới); tools/phase2/panel_drafts.py; contracts/panels.py; agent/pipeline.py; agent/runtime_panels.py; agent/prompts/phase_panels.py; scripts/compare_panels_tokens.py (mới); tests/unit/tools/test_panel_plan_builder.py (mới); tests/e2e/{test_phase2_flow,test_sizing_flow,test_routing_flow}.py; docs/architecture.md; feature_list.json; session-handoff.md.

## Sửa lỗi ngoài feature — lỗi model không hiện, UI treo ở "Bắt đầu lượt chạy" — 2026-12-08

### Đã hoàn thành
- Nguyên nhân: `AsyncOpenAI` dùng timeout mặc định 600 s/lần thử + 1 retry (model free có thể treo ~20 phút không có sự kiện nào); mọi exception của model (429, hết quota, timeout) đi thành `TOOL_FAILED` không kèm thông điệp.
- `llm/base.py::LLMError` (code `LLM_FAILED`, `reason`/`provider`/`model`/`status`) + `llm_error_from()`/`classify_status()`; cả `OpenAIProvider`, `GroqProvider`, `GeminiProvider` bọc lỗi SDK, lỗi trong body HTTP 200 (OpenRouter) và phản hồi rỗng (`finish_reason=length` → `context_length`). Timeout/retry cấu hình qua `LLM_TIMEOUT_S` (180) / `LLM_MAX_RETRIES` (1) trong `config/settings.py`, truyền qua `llm/factory.py`.
- `Agent._generate()` phát `phase` = `llm_call` / `llm_wait` (mỗi 15 s) / `llm_done` (thời gian, token) và log lỗi model. Orchestrator: sự kiện `error` và `last_error` có thêm `message` (+ `llm` chi tiết); lỗi không mã chỉ lộ tên lớp. UI (`ui.js::describeEvent`, `app.js` last-error) hiển thị các trường này.
- `ErrorCode.LLM_FAILED` thêm vào `contracts/common.py` và bảng §8.5 `docs/architecture.md`.
- Đổi quy tắc kiểm chứng: `tests/unit/agent/test_pipeline_transitions.py::test_runner_failure_restores_previous_status` so `last_error` chính xác nên phải thêm `message` (hành vi mới có chủ đích).
- Kiểm chứng: `tests/unit` 667 passed (mới `tests/unit/llm/test_llm_errors.py`); integration fake (`test_orchestrator_fake_llm.py`, `test_stage_routes.py`, `test_phase1_flow_fake_llm.py`) 4 passed, 7 skipped (cloud); `check-architecture.sh` đạt; `check.sh` chỉ lỗi ruff ở `extract_storeys.py` (có từ trước).

### File đã sửa / thêm
llm/base.py; llm/openai_provider.py; llm/groq_provider.py; llm/gemini_provider.py; llm/factory.py; config/settings.py; .env.example; agent/agent.py; agent/orchestrator.py; contracts/common.py; docs/architecture.md; api/static/ui.js; api/static/app.js; tests/unit/llm/test_llm_errors.py (mới); tests/unit/agent/test_pipeline_transitions.py; session-handoff.md.

## F040 (sửa) — Agent bỏ phòng không có yêu cầu bảng hỏi → vẫn `in_progress` — 2026-12-08

### Đã hoàn thành
- Chẩn đoán từ trace thật (`GET /dev/agent/runs/31730c0a-…`, project `test_ctr`, model nemotron-3-ultra): danh sách `rooms` trong prompt chỉ có cột `requirements` (số yêu cầu bảng hỏi), PHÒNG KHÁCH = 0; prompt "bỏ phòng không cần thiết bị" → Agent suy luận "process each room that has requirements > 0", không gọi `devices_get_room_brief` cho PHÒNG KHÁCH, GIAN THỜ, BAN CÔNG → không có đèn. Lượt đó dùng hết 24/24 vòng.
- `agent/context_builder.py::room_index(service, lighting)` thêm cột `lights` (số đèn tính được, F038); `rooms_columns` có `lights`. Prompt `agent/prompts/phase_devices.py`: phòng requirements = 0 vẫn cần đèn/công tắc/ổ cắm, chỉ bỏ phòng `lights = 0 VÀ requirements = 0`. `PlacementBackend.run_agent()` / `registry()` dùng chung một `LightingTools` (cache, không tính hai lần).
- Kiểm chứng: `tests/unit` 648 passed (mới `tests/unit/agent/test_device_context.py`); `tests/e2e` 9 passed; `check-architecture.sh` đạt; `check.sh` chỉ lỗi ruff ở `extract_storeys.py` (file người dùng, có từ trước, cố ý không sửa). Integration không chạy.

### Việc còn lại / rủi ro
- Chưa chạy lại Agent thật để xác nhận phòng khách có đèn.
- Vấn đề riêng, chưa xử lý ở đây: mọi phòng của `ctr.ifc` có `walls: {}` → không có slot S*/O*, không đặt được công tắc/ổ cắm/thiết bị cố định (11 `REQUIREMENT_UNPLACED`). Người dùng đang có thay đổi chưa commit ở `ifc_engine/reader.py` và `tests/unit/phase0/test_wall_axis.py` — không đụng tới, không commit.
- Ngân sách 24 vòng: 11 phòng, mỗi phòng brief + upsert ≈ 22 vòng; thêm phòng có thể chạm giới hạn.

### File đã sửa / thêm
agent/context_builder.py; agent/prompts/phase_devices.py; agent/runtime.py; tests/unit/agent/test_device_context.py (mới); feature_list.json; session-handoff.md.

## F042 — Tên thiết bị điện → `in_progress` — 2026-12-08

### Đã hoàn thành
- Quyết định người dùng (2026-12-08): Agent được đặt tên thiết bị; thêm số thứ tự trong phòng.
- `PlacedDevice.name` + `PlacementProposal.name`/`RoomItem.name` (tên gốc lưu `properties.name_base`); `engines/devices/names.py::assign_names()` chạy mỗi lần lưu qua `PlacementService.with_names()`; đánh số chỉ khi trùng tên gốc trong một phòng; điểm chờ "Điểm chờ – <thiết bị>"; tên kỹ sư khóa giữ nguyên (`_carry_meta` mang tên cũ, nếu không thì lưu lại cùng request_id mất idempotent).
- Prompt devices thêm `"name"` (một dòng). IFC `Name` = tên; mặt bằng dùng `ui.js::deviceName()`, khung thông tin thêm dòng "Loại".
- Kiểm chứng: `tests/unit` 642 passed; `check-architecture.sh` đạt; `check.sh` chỉ lỗi ruff ở `extract_storeys.py` (file người dùng, có từ trước). Integration/e2e **không chạy** theo yêu cầu người dùng. Chưa kiểm tra bằng trình duyệt headless.

### Việc còn lại
- Chạy integration/e2e (payload thiết bị có thêm `name`, snapshot/so sánh payload trong e2e có thể cần cập nhật).
- Phase 2/SLD chưa dùng tên thiết bị.
- Kiểm tra trực quan mặt bằng.

### File đã sửa / thêm
engines/devices/names.py (mới); contracts/placement.py; tools/phase1/{placement_drafts,room_tools}.py; agent/prompts/phase_devices.py; ifc_engine/writers/devices.py; api/static/{ui,plan}.js; tests/unit/engines/test_device_names.py (mới), tests/unit/phase1/test_room_tools.py, tests/unit/api/test_plan_ui.py; docs/architecture.md (§10.8); feature_list.json; session-handoff.md.

## F041 — Đèn mang kết quả tính toán chiếu sáng → `in_progress` — 2026-12-08

### Đã hoàn thành
- Vấn đề: đèn đặt qua `placement_upsert_room` chỉ có vị trí (`p_w`, `load_class_id`, `terminal_class_id`, `rule_ids`, `properties` rỗng) dù backend đã tính đèn catalog/công suất → Phase 2 coi đèn là tải không rõ.
- Migration `supabase/migrations/20261211000000_luminaire_terminal_class.sql`: cột `den_chieu_sang.ma_lop_dau_cuoi` (FK `lop_dau_cuoi`), 3 đèn catalog → `ĐIỂM-001`. **Đã áp lên project test** (`bash scripts/test-db.sh push`), chưa áp project chính.
- `Luminaire.terminal_class_id`; `playbook_store._luminaire()`; `snapshot_revision()` bỏ trường mới khi mọi đèn None (`OPTIONAL_ITEM_FIELDS`) để snapshot đã ghim trước F041 vẫn khớp hash.
- `RoomTools.proposals()` gắn cho mọi item `type="light"`: `terminal_class_id`, `rule_ids` của tính toán chiếu sáng, `properties.luminaire`; brief báo `PLAYBOOK_MISSING_DATA` khi đèn chưa nối lớp đầu cuối. `PlacementService.build_device()`: `p_w` từ catalog (tra theo `properties.luminaire.id`), `load_class_id` từ lớp đầu cuối.
- Prompt/toolset Agent không đổi (không tốn thêm token).
- Kiểm chứng: `tests/unit` 637 passed (thêm `test_lights_carry_lighting_result`, `test_light_without_terminal_class_is_reported`, `test_luminaire_terminal_class_keeps_old_snapshot_hash`). Integration và e2e **không chạy** theo yêu cầu người dùng (2026-12-08) → `in_progress`.

### Việc còn lại
- Chạy e2e/integration: luồng Phase 2 giờ có đèn mang tải 9–18 W và nhóm mạch Chiếu sáng (trước bị bỏ do `p_w=None`), số mạch/tải trong e2e Phase 2/3 có thể đổi.
- UI `api/static/plan.js` đã hiện Công suất/Lớp phụ tải; thông tin đèn catalog chỉ xem trong "Tất cả trường" (chưa thêm dòng riêng).
- Áp migration lên project chính khi người dùng cho phép.

### Blocker / quyết định
- Liên kết đèn → lớp đầu cuối đặt trong playbook (cột mới) thay vì hard-code `ĐIỂM-001` trong code (AGENTS.md §3).
- Thông tin đèn lưu trong `properties.luminaire` (không thêm trường vào `PlacedDevice`, payload giữ `schema_version=2`).

### File đã sửa / thêm
supabase/migrations/20261211000000_luminaire_terminal_class.sql; contracts/playbook.py; database/playbook_store.py; tools/phase1/{room_tools,placement_drafts}.py; tests/support/playbook_fixture.py; tests/unit/phase1/test_room_tools.py; tests/unit/database/test_playbook_snapshot.py; docs/architecture.md (§10.5); docs/playbook-assumptions.md; feature_list.json; session-handoff.md.

## F038 + F039 + F040 — Chiếu sáng, điểm chờ, tool/prompt Phase 1 gọn → cả ba `in_progress` — 2026-12-08

### Đã hoàn thành
- **F038** tính toán chiếu sáng theo phương pháp quang thông: migration `20261210000000_lighting_design.sql` (`tieu_chuan_chieu_sang`, `den_chieu_sang`, `he_so_su_dung_den`, giả định MVP 'Cần xác minh'), `engines/lighting/lumen.py::compute_room_lighting()`, `engines/textmatch.py` (khớp từ khóa không dấu theo từ), `contracts/lighting.py::RoomLighting`, snapshot `lighting_standards/luminaires/utilization_factors` (`OPTIONAL_SNAPSHOT_FIELDS`), tool `lighting_calculate_room`.
- **F039** bộ sinh điểm chờ: `engines/terminals/points.py`, migration `20261210000001_terminal_points.sql` (junction_box theo ĐIỂM-006..013), `ifc_engine/inventory.py::positioned_elements`, `PlacementService.with_terminal_points()` chạy trong mọi `_save()`; kiểm tra `TERMINAL_POINT_MISSING`. `appliance` có lớp đầu cuối → `requires_supply=False`, tải nằm ở điểm chờ.
- **F040** tool/prompt gọn: `devices_get_room_brief` + `placement_upsert_room` (`tools/phase1/room_tools.py`), slot `engines/devices/slots.py` (tham số `bo_tri`, migration `20261210000002_device_layout_params.sql`), `PlacementService.upsert_room()` (lưu từng phòng, U3), `TOOLSETS[devices]` 22 → 7 tool, prompt mới + `agent/prompts/common.py`, `context_builder.room_index()`, `agent/replay.py` (phát lại lượt đã ghi).
- 3 migration mới đã áp lên **project test** (`bash scripts/test-db.sh push`). Chưa áp lên project chính.
- Kiểm chứng: unit `tests/unit` 634 passed; e2e `tests/e2e` 9 passed (có `test_devices_replay.py` mới). Integration **không chạy** theo yêu cầu người dùng (2026-12-08).
- Docs: `docs/architecture.md` §10.1, §10.5–§10.7, §8.5 (mã lỗi mới); `docs/playbook-assumptions.md` mục F038–F040.

### Benchmark token (cùng kịch bản, cùng bố trí — `uv run python scripts/compare_devices_tokens.py`)
Sample house, 2 phòng (Entrance hall, Bedroom), 13 thiết bị; token ước lượng = ký tự/4, kết quả tool cắt 6000 ký tự như OpenAIProvider:

| | Tool | Ký tự tĩnh (prompt + schema) | Vòng | Prompt token | Completion token | Tổng |
|---|---|---|---|---|---|---|
| Baseline F037 | 22 | 22 482 | 10 | ~78 842 | ~1 710 | ~80 552 |
| F040 | 7 | 10 265 | 5 | ~14 648 | ~196 | ~14 844 (0,18×) |

Baseline giả định LLM đi luồng tối thiểu của prompt cũ (load context, spaces, context từng phòng, 3 quy tắc cao độ, validate, save); LLM thật thường gọi nhiều hơn. Kích thước tĩnh riêng: `scripts/measure_devices_prompt.py` (ctr.ifc: 24 114 → 11 067 ký tự).

### Việc còn lại
- Chạy integration (`--run-cloud`) khi người dùng cho phép: đã sửa script fake LLM sang `placement_upsert_room` và thêm 3 bảng vào `test_playbook_migration.py` (`CALC_TABLES`, `ASSUMPTION_KEYS`), **chưa** cập nhật con số tổng `len(in_db) == 539` (đã sai từ F036).
- Chạy thử với LLM thật (OpenRouter) để đo token thực tế qua trang `/dev` (cần người dùng cho phép).
- Áp 3 migration lên project chính khi người dùng cho phép.
- Số liệu chiếu sáng/điểm chờ/slot thật thay giả định.

### Blocker / quyết định
- Điểm chờ biểu diễn bằng `junction_box` có `properties.terminal_point`; chỉ lớp đầu cuối có quy tắc cao độ junction_box **riêng** mới sinh điểm chờ từ IFC (dữ liệu quyết định, tránh sinh cho đèn/ổ cắm kiến trúc).
- `placement_validate`/`placement_save_draft` vẫn đăng ký (API/tool cũ) nhưng bỏ khỏi toolset Agent; test fake LLM đổi sang `tests/support/devices_script.py::upsert_call` (giữ nguyên proposed_id/vị trí nên kết quả cũ không đổi). Unit test toolset/chính sách đổi tên tool ví dụ sang tool mới — không nới tiêu chí.
- Sửa ngoài phạm vi: `ifc_engine/inventory.py` tách `_elements()` (output `read_inventory` không đổi) để dùng chung điểm đặt.
- Rủi ro: `ctr.ifc` không trả tường bao trong `SpaceGeometry.walls` (giới hạn reader có từ trước) → brief không có slot S*/O* cho file này; Agent phải dùng host + pos.
- `check.sh` vẫn chỉ lỗi ở `extract_storeys.py` (file người dùng, không sửa).

### File đã sửa / thêm
supabase/migrations/20261210000000_lighting_design.sql, 20261210000001_terminal_points.sql, 20261210000002_device_layout_params.sql; contracts/{common,playbook,placement,lighting}.py; database/playbook_store.py; engines/textmatch.py, engines/lighting/, engines/terminals/, engines/devices/; ifc_engine/inventory.py; tools/phase1/{placement_drafts,lighting_tools,room_tools}.py; agent/{pipeline,runtime,context_builder,replay}.py, agent/prompts/{common,phase_devices}.py; scripts/{measure_devices_prompt,compare_devices_tokens}.py; tests (unit mới: test_lighting, test_lighting_tool, test_terminal_points, test_terminal_points_service, test_device_slots, test_room_tools; e2e mới test_devices_replay; tests/support/{playbook_fixture,devices_script}.py; script fake LLM trong e2e/integration); docs/architecture.md, docs/playbook-assumptions.md, feature_list.json.

## F037 — Trace Agent + chính sách tool/ngân sách token + trang /dev → `in_progress` — 2026-12-08

### Đã hoàn thành
- Sprint mới: `sprint-contract.md` = Sprint 3 (F037 → F040: trace/kiểm soát Agent, tính toán chiếu sáng, điểm chờ, tối ưu tool/prompt Phase 1), quyết định người dùng U1–U6. Thêm F037–F040 vào `feature_list.json` (F038–F040 `not_started`).
- Migration `supabase/migrations/20261209000000_agent_trace.sql`: `agent_runs` (service_role chỉ UPDATE cột kết thúc, không DELETE), `agent_steps` (append-only, unique(agent_run_id, seq)), `agent_stage_policies` (một dòng/stage, upsert). **Đã áp lên project test**, chưa áp project chính.
- `contracts/agent_trace.py` (TokenUsage, ToolPolicy, StageBudget, AgentPolicy, AgentPolicyUpdate, AgentRunSummary, AgentStep); `ErrorCode.TOOL_CALL_LIMIT`, `AGENT_BUDGET_EXCEEDED`.
- `llm/`: `LLMResponse.usage/reasoning/model`, `openai_usage()` (OpenRouter: cached, reasoning, cost), `gemini_usage()`, `BaseLLM.sent_tool_chars()` (ký tự kết quả tool thực gửi sau khi cắt).
- `agent/trace.py` (`AgentTracer`, `run_traced_agent()`, `apply_policy()`, `load_policy()`), `agent/agent.py` (trace mỗi vòng/tool, `max_calls`, trần token → `AgentBudgetError`), `PlacementBackend.traced_agent()` dùng chung cho devices/panels/routing/sizing (runner truyền `run_id`).
- `database/agent_trace_store.py::AgentTraceStore`; `agent/dev_control.py::AgentDevControl`; API `api/routes/dev_agent.py` (`/dev/agent/runs`, `/runs/{id}`, `/policies`, `PUT /policies/{stage}`); trang `/dev` (`api/static/dev.{html,js,css}`, link "Dev" trên topbar).
- Docs: `docs/architecture.md` §4.1 (ER), §7.5 (mới), §8.5, §16.1; `docs/RELIABILITY.md` §2.

### Kiểm chứng
- Unit: `tests/unit` 611 passed (mới 25 test trong `tests/unit/agent/test_agent_trace.py`, `tests/unit/database/test_agent_trace_store.py`, `tests/unit/llm/test_usage.py`, `tests/unit/api/test_dev_agent_api.py`, `tests/unit/api/test_dev_ui.py`). mypy đạt; check-architecture 0 vi phạm.
- Integration `--run-cloud`: 84 passed, 3 failed, 1 skipped (14 phút). Test F037 đạt (`tests/integration/database/test_agent_trace_cloud.py`, kiểm tra trace thêm vào `tests/integration/agent/test_phase1_flow_fake_llm.py`). **3 lỗi thuộc F036**, không do F037: `test_questionnaire_api_flow` (chờ câu `load.TẢI-001` dạng cũ, template giờ là phiếu khảo sát), `test_snapshot_reads_migrated_playbook` (chờ 21 lớp phụ tải, F036 thêm thành 29), `test_assumed_values_are_flagged` (`CALC_TABLES` chưa có `muc_khao_sat`).
- E2E: **chưa chạy** (AGENTS.md §4: mức 2 lỗi thì không chạy mức 3). `tests/e2e/test_agent_trace_flow.py` đã viết.

### Việc còn lại
- Sửa 3 test integration của F036 (cần người dùng đồng ý vì là đổi kỳ vọng test của feature khác) → chạy lại integration → chạy e2e → F037 `pass`.
- Áp migration F036 + F037 lên project chính (cần người dùng cho phép). Trước khi áp, trên project chính trace/chính sách chỉ log WARNING, lượt Agent vẫn chạy bình thường.
- Kiểm tra trực quan trang `/dev` trên trình duyệt (chưa làm).
- F038 → F039 → F040. Replay lượt đã ghi chuyển sang F040.

### Quyết định
- Chính sách gộp vào một bảng `agent_stage_policies` (thay vì 2 bảng như kế hoạch) để ghi bằng một lệnh upsert, không cần RPC (AGENTS.md §3: ghi nhiều bảng phải qua RPC).
- Budget token tính trên usage provider báo; provider không báo usage → trần token không có tác dụng (không ước lượng).

### Rủi ro
- `check.sh` vẫn lỗi ruff/format ở `extract_storeys.py` (file của người dùng, có từ trước). Trong phiên tôi lỡ chạy `ruff format .` làm format lại file này, đã khôi phục nội dung từ HEAD; git có thể còn báo file "modified" do khác ký tự xuống dòng LF/CRLF (nội dung không đổi, `git diff` rỗng).
- Bảng trace lưu toàn bộ prompt/kết quả tool → dung lượng tăng theo số lượt; chưa có chính sách xóa dữ liệu cũ.

### File đã sửa
`sprint-contract.md`, `feature_list.json`, `supabase/migrations/20261209000000_agent_trace.sql` (mới), `contracts/agent_trace.py` (mới), `contracts/common.py`, `llm/{base,openai_provider,groq_provider,gemini_provider}.py`, `agent/{agent,trace (mới),dev_control (mới),runtime,runtime_panels,runtime_routing,runtime_sizing}.py`, `database/agent_trace_store.py` (mới), `api/app.py`, `api/frontend.py`, `api/routes/dev_agent.py` (mới), `api/static/{dev.html,dev.js,dev.css}` (mới), `api/static/index.html`, `tests/fakes/fake_supabase.py`, `tests/support/cloud_cleanup.py`, `tests/unit/{agent/test_agent_trace.py,database/test_agent_trace_store.py,llm/__init__.py,llm/test_usage.py,api/test_dev_agent_api.py,api/test_dev_ui.py}` (mới), `tests/integration/database/test_agent_trace_cloud.py` (mới), `tests/integration/agent/test_phase1_flow_fake_llm.py`, `tests/e2e/test_agent_trace_flow.py` (mới), `docs/architecture.md`, `docs/RELIABILITY.md`.

## F036 — Bảng hỏi theo phiếu khảo sát xlsx, điền sẵn từ IFC → `in_progress` — 2026-12-08

### Đã hoàn thành
- Phiếu `Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx` đưa vào playbook bằng migration mới `supabase/migrations/20261208000000_questionnaire_survey.sql`: bảng `muc_khao_sat` (23 mục nguyên văn), `cau_hoi_khao_sat` (47 câu: 7 câu phần đầu phiếu, câu cấp công trình theo mục, 8 cột bảng kê theo phòng), `lua_chon_khao_sat` (132 lựa chọn, có công suất/số pha quy đổi), `quy_tac_dien_san` (66 quy tắc ĐS-001..151); lớp phụ tải mới TẢI-022..029.
- Contract: `contracts/playbook.py` (SurveyItem, SurveyQuestion, SurveyOption, PrefillRule…), `contracts/questionnaire.py` (ModelInventory, Prefill, SurveySection, RoomRow; Question/Template/LoadContext mở rộng, giữ tương thích dạng cũ).
- `database/playbook_store.py`: đọc 4 bảng mới; `OPTIONAL_SNAPSHOT_FIELDS` để snapshot ghim cũ giữ nguyên `playbook_revision`.
- `ifc_engine/inventory.py::read_inventory()` (kiểm kê phần tử + phòng chứa), `engines/questionnaire/prefill.py::compute_prefill()` (điền sẵn tất định theo quy tắc playbook, nguồn `ifc`/`inferred`), `engines/questionnaire/survey.py` (`normalize_answer`, `survey_loads`, `survey_summary`).
- Tool: `questionnaire_get_template` (mode `survey`, fallback `legacy`), `questionnaire_submit` (câu khảo sát, `status.<mục>`, `note.<mục>` → LoadRequirement + context `survey`), `questionnaire_get_load_context` (trả `survey`). API: `resolve_inventory` cache theo model_revision (`api/app.py`, `api/routes/questionnaire.py`).
- Frontend `api/static/questionnaire.js` (`renderSurvey()`): phần đầu phiếu, mục I–VII dạng thẻ (trạng thái tự suy/chọn tay, ghi chú), bảng kê theo phòng (stepper số nguyên, "+ Thêm thiết bị"), nhãn "Từ IFC"/"Gợi ý" + ✓ xác nhận, thanh tổng hợp tiến độ; `app.js` chuyển sang form mới khi template `mode="survey"`.
- Test: `tests/unit/phase0/test_survey.py` (30), `tests/unit/api/test_questionnaire_ui.py` (7, node). Unit toàn bộ 586 passed; mypy đạt; check-architecture 0 vi phạm. Kiểm tra trực quan bằng Chrome headless trên template thật của `ctr.ifc` (HTML tĩnh trong scratchpad, không commit).
- Docs: `docs/architecture.md` §9.1, §9.4 (đoạn "Phiếu khảo sát (F036)"), §14.3; `docs/playbook-assumptions.md` (mục Phiếu khảo sát).

### Việc còn lại
- Migration `20261208000000_questionnaire_survey.sql` **đã áp lên project test** (`bash scripts/test-db.sh push`; đếm lại: muc_khao_sat 23, cau_hoi_khao_sat 47, lua_chon_khao_sat 132, quy_tac_dien_san 66, TẢI-022..029 = 8). **Chưa áp lên project chính** (cần người dùng cho phép) — chưa áp thì đọc playbook cho project mới trên project chính sẽ lỗi thiếu bảng.
- Chạy integration/e2e (người dùng yêu cầu không chạy phiên này) → mới chuyển `pass`.
- Kỹ sư rà giá trị giả định (công suất lựa chọn, từ khóa điền sẵn) — mọi dòng `'Cần xác minh'`.
- Điện nhẹ, nối đất, chống sét, vật tư, hồ sơ: mới lưu câu trả lời; chưa có phase dùng.

### Quyết định (người dùng 2026-12-08)
- Câu hỏi/lựa chọn/quy tắc nằm trong playbook (migration mới), không hard-code.
- Hai mức điền sẵn: "Từ IFC" và "Gợi ý" (màu khác, người dùng xác nhận).
- Chỉ bắt buộc 1 pha/3 pha; mục "Chưa rõ" vẫn nộp được, trả MissingData.
- Câu "Hệ nối đất" giữ ở mục 1.1 (ghi "kỹ sư điền") vì logic chọn `supply_profile_id` cần.

### Rủi ro
- `check.sh` vẫn lỗi ruff/format ở `extract_storeys.py` (file tham khảo của người dùng ở gốc repo, có sẵn từ trước, không sửa).
- `read_inventory` mất ~4,7 s trên `ctr.ifc` (đã cache theo model_revision trong API).

### File đã sửa
`supabase/migrations/20261208000000_questionnaire_survey.sql` (mới), `contracts/playbook.py`, `contracts/questionnaire.py`, `database/playbook_store.py`, `ifc_engine/inventory.py` (mới), `engines/questionnaire/{__init__,prefill,survey}.py` (mới), `tools/phase0/questionnaire_get_template.py`, `tools/phase0/questionnaire_submit.py`, `tools/phase0/questionnaire_get_load_context.py`, `api/app.py`, `api/routes/questionnaire.py`, `api/static/{questionnaire.js (mới),app.js,styles.css}`, `tests/support/{survey_seed.py (mới),playbook_fixture.py}`, `tests/unit/phase0/test_survey.py` (mới), `tests/unit/api/test_questionnaire_ui.py` (mới), `tests/e2e/test_frontend_smoke.py` (thêm asset), `docs/architecture.md`, `docs/playbook-assumptions.md`, `feature_list.json` (F036).

## F035 — Mặt bằng: mọi phần tử IFC theo lớp, lớp chiếu sáng/nối đất/chống sét, kéo thu gọn 2 cột → `in_progress` — 2026-12-08

### Đã hoàn thành
- `ifc_engine/floor_plan.py`: trích **mọi `IfcElement`** của tầng (`category_of()` mở rộng; bỏ lỗ mở/phần tử ảo, cụm assembly vẽ phần tử con), gắn `layer` (`layer_of()`: slab, covering, structure, furniture, equipment, other, lighting, ifcelec, grounding, lightning + lớp kiến trúc cũ), `role` tầng (`storey_roles()`: ground/roof). Nhận diện theo tên đã bỏ dấu (tủ lạnh/TV → equipment; tiếp địa/cọc → grounding; thu sét/kim thu → lightning). `fast_footprint()` tính dấu chân từ lưới không qua kernel. `footprint_polygons()` chuyển sang shapely vector hóa.
- `api/frontend.py`: `FLOOR_PLAN_VERSION = 2` (bỏ cache cũ).
- Frontend: chip lớp động theo tầng kèm số lượng (`storeyLayers()` trong `ui.js`), bật/tắt giữ khi đổi tầng, trần/ốp tắt sẵn; lớp Chiếu sáng = đèn IFC + đèn draft; ký hiệu nối đất/chống sét; `api/static/layout.js` (`initLayout()`): thanh chia kéo đổi độ rộng, thu gọn/mở (nút, bấm đúp, Enter, kéo hẹp < 120 px), lưu `localStorage`; `plan.js` vẽ lại theo `ResizeObserver`.
- Test: `tests/unit/ifc_engine/test_floor_plan.py` (+2), `tests/unit/api/test_plan_ui.py` (+2). Unit 548 passed. Kiểm tra tay bằng Chrome headless (server demo fake store + LLM giả lập; script `demo_ui.py` trong scratchpad, không commit).

- **Bổ sung (người dùng hỏi vì sao tầng 1 thiếu tường/cột):** `ctr.ifc` gán 11 tường + 10 cột vào tầng SÂN (−0,45 m) dù cao tới 3,3–7,2 m, nên mặt bằng chỉ theo tầng gán bị thiếu (có từ F034). `_add_crossing_elements()` vẽ thêm phần tử lớp mặt cắt gán ở **tầng thấp hơn** nếu đi qua mặt cắt tầng đang xem (`host_storey`, bảng thông tin ghi "Gán ở tầng (IFC)"); không mượn ngược từ tầng trên (mặt cắt SÂN 0,75 m nằm trên sàn TẦNG 1 → sẽ lặp cả tầng 1). Lưới dựng một lần (`shape_of` cache). Kết quả `ctr.ifc`: TẦNG 1 +11 tường +10 cột, TẦNG 2 +10 cột, MÁI +1 dầm; SÂN không đổi. `FLOOR_PLAN_VERSION = 3`. Test `test_element_crossing_cut_plane_is_drawn_on_every_storey`.

### Việc còn lại
- Theo yêu cầu người dùng **chưa chạy** integration `--run-cloud` và e2e → F035 giữ `in_progress`; `tests/e2e/test_frontend_smoke.py` đã thêm `layout.js` vào danh sách asset nhưng chưa chạy.
- Hiệu năng `ctr.ifc`: trích lần đầu ~146 s. Phần lớn là cửa đi/cửa sổ (5–19 s/phần tử trong kernel `create_shape`, vẫn vẽ bằng mặt cắt như F034); nội thất/thiết bị đã dùng đường nhanh. Nên cân nhắc đường nhanh cho cửa (chiếu lưới + cắt numpy) ở feature sau.

### Quyết định
- Người dùng 2026-12-08: lớp nối đất/chống sét **chỉ để xem** dữ liệu có sẵn trong IFC (không thiết kế; vẫn ngoài phạm vi §1.2). Lớp chiếu sáng chỉ gồm đèn; công tắc và tuyến cáp giữ lớp cũ. Sàn/mái hiện sẵn (tầng mái là storey riêng); trần/ốp tắt sẵn vì phủ kín phòng.
- Dấu chân nhanh dùng hợp bao lồi từng face set (xấp xỉ, đủ cho ký hiệu mặt bằng): lý do là `ctr.ifc` có máy giặt với một mặt đa giác 33.451 đỉnh làm `create_shape` chạy > 1 phút.

### Blocker / rủi ro
- `scripts/check.sh` vẫn THẤT BẠI ở ruff check/format của `extract_storeys.py` (file tham chiếu của người dùng, có sẵn từ F034) — không sửa. Mọi file khác đạt; check-architecture đạt. **Chưa commit** vì check.sh chưa xanh.

### File đã sửa
- Mới: `api/static/layout.js`.
- Sửa: `ifc_engine/floor_plan.py`, `api/frontend.py`, `api/static/{index.html,app.js,plan.js,ui.js,styles.css}`, `tests/unit/ifc_engine/test_floor_plan.py`, `tests/unit/api/test_plan_ui.py`, `tests/e2e/test_frontend_smoke.py`, `docs/architecture.md` (§16.2), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- `Ifc4_SampleHouse.ifc`: trích ~6,5–7,7 s (trước ~2,2 s; thêm 14 nội thất, 26 kết cấu, trần, sàn). `ctr.ifc` (4 tầng): ~146 s lần đầu (~165 s sau khi thêm phần tử vươn tầng), sau đó đọc cache.

## F034 — Mặt bằng 2D theo tầng + overlay thiết bị/tủ/tuyến + kéo thả → `in_progress` — 2026-12-08

### Đã hoàn thành
- `ifc_engine/floor_plan.py` (`extract_floor_plan()`): port logic `extract_storeys.py`, thêm mọi thiết bị điện IFC4 (`ELECTRICAL_TYPES`: IfcOutlet, IfcLightFixture, IfcSwitchingDevice, IfcElectricDistributionBoard, IfcJunctionBox, IfcCable*…) vẽ dấu chân + `point` (kể cả khi không có hình học).
- `api/frontend.py`: `GET /projects/{id}/floor-plan`, `GET /projects/{id}/floor-plan/properties/{global_id}` (chỉ đọc), cache JSON cạnh IFC kiến trúc trong `workspace_dir` theo `model_revision`.
- Frontend tone tối, bố cục 3 cột; `api/static/plan.js` (port `viewer.html`): tab tầng, lớp, chú giải, overlay draft devices/panels/routing (tự tải lại khi Agent lưu draft qua WebSocket), bấm mọi phần tử đều có thông tin, kéo thả thiết bị/tủ (`position_m`, `location.position_m`) và tuyến mạch nhánh (`via_points`) qua `draft/operations` có bước xác nhận + lý do. Logic thuần mới trong `ui.js`.
- Test mới: `tests/unit/ifc_engine/test_floor_plan.py`, `tests/unit/api/test_plan_ui.py`, `tests/integration/api/test_floor_plan_routes.py`; `tests/e2e/test_frontend_smoke.py` thêm marker/asset plan.js.
- Unit: 544 passed. Kiểm tra tay bằng Chrome headless trên server demo (fake store + LLM giả lập, script trong scratchpad, không commit): mặt bằng, thông tin thiết bị/tủ/tuyến, kéo tuyến mạch nhánh tạo routing v2 (via_points bị khóa); kéo thiết bị khi stage devices đã duyệt → backend trả INVALID_TRANSITION, UI hiển thị lỗi + cảnh báo trước.

### Việc còn lại
- Theo yêu cầu người dùng (2026-12-08) **chưa chạy** integration `--run-cloud` và e2e → F034 giữ `in_progress`. Cần chạy `tests/integration/api/test_floor_plan_routes.py` (đã chạy riêng 1 lần: pass), integration đầy đủ và `tests/e2e/test_frontend_smoke.py` rồi ghi evidence.
- Chưa thử với IFC lớn (`ctr.ifc`): lần trích đầu có thể chậm (create_shape từng phần tử), sau đó đọc cache.

### Quyết định
- Người dùng (2026-12-07): mặt bằng 2D cho phép **kéo thả** sửa vị trí; chỉ dựa logic `extract_storeys.py` + `viewer.html`; làm cả tuyến cáp. `docs/architecture.md` §1.2, §16.1, §16.2 đã cập nhật theo quyết định này.
- Tuyến cáp: chỉ thêm điểm đi qua cho mạch nhánh (backend không hỗ trợ via_points cho feeder, không sửa tọa độ đoạn).

### Blocker / rủi ro
- `scripts/check.sh` sẽ báo lỗi ruff (I001) và format ở `extract_storeys.py` (file gốc của người dùng ở thư mục gốc, untracked) — không sửa vì là file tham chiếu của người dùng. Chưa commit.

### File đã sửa
- Mới: `ifc_engine/floor_plan.py`, `api/static/plan.js`, `tests/unit/ifc_engine/test_floor_plan.py`, `tests/unit/api/test_plan_ui.py`, `tests/integration/api/test_floor_plan_routes.py`.
- Sửa: `api/frontend.py`, `api/static/{index.html,app.js,ui.js,styles.css}`, `tests/e2e/test_frontend_smoke.py`, `docs/architecture.md`, `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- `Ifc4_SampleHouse.ifc`: trích mặt bằng ~2,2 s (lần đầu), sau đó đọc cache.

## F033 — Nén gzip IFC trên Storage → `pass` — 2026-12-04

### Đã hoàn thành
- Nguyên nhân lỗi upload: Supabase Free giới hạn 50 MB/object; `ctr.ifc` 55.9 MB bị Storage trả 413, API báo 500 `SUPABASE_STORAGE_UNAVAILABLE`.
- `database/storage_codec.py` (`encode_object`/`decode_object`): gzip `mtime=0` cho bucket `ifc-files`, giữ đường dẫn `.ifc`; đọc theo magic gzip nên object cũ chưa nén vẫn dùng được. Nối vào `ArtifactStore.upload/download`, `ifc_storage.upload_ifc/download_ifc`. `ctr.ifc` 55.9 MB → ~14.3 MB lưu trữ (file gốc tới ~190 MB vừa giới hạn).
- `api/errors.py`: Storage 413 → HTTP 413 `STORAGE_OBJECT_TOO_LARGE`.
- Test: `tests/unit/database/test_storage_codec.py` (mới), 2 case mới trong `test_error_mapping.py`, `test_upload_large_ifc_is_stored_gzip_under_object_limit` (cloud). Unit 538 passed; integration --run-cloud 84 passed, 1 skipped (có sẵn); e2e 7 passed.

### Quyết định / thay đổi quy tắc kiểm chứng
- Người dùng chọn nén thay vì lên gói Pro (2026-12-04). `docs/architecture.md` §4.4 ghi quy tắc nén, §16.1 ghi mã 413.
- Test đọc thẳng object `ifc-files` (e2e full_pipeline/sizing_flow, integration export_build/design_apply/panel_apply) chuyển sang helper `tests/support/storage_read.py::stored_ifc()` để giải nén; assertion nghiệp vụ không đổi.

### Việc còn lại / rủi ro
- Project chính vẫn thiếu 11 migration (xem mục 2026-12-02); object IFC cũ trên project chính chưa nén vẫn đọc được, không cần chuyển đổi.
- IFC gốc > ~190 MB (sau nén > 50 MB) vẫn bị từ chối, nay với mã 413 rõ ràng.

### File đã sửa
- Mới: `database/storage_codec.py`, `tests/support/storage_read.py`, `tests/unit/database/test_storage_codec.py`.
- Sửa: `database/artifact_store.py`, `database/ifc_storage.py`, `api/errors.py`, `docs/architecture.md`, `feature_list.json`, `session-handoff.md`, `tests/unit/api/test_error_mapping.py`, `tests/integration/phase0/test_upload.py`, `tests/integration/{exports/test_export_build,ifc_engine/test_design_apply,phase2/test_panel_apply}.py`, `tests/e2e/{test_full_pipeline,test_sizing_flow}.py`.

### Hiệu năng
- gzip-6 `ctr.ifc`: nén ~2 s, giải nén ~0.2 s. Integration cloud toàn bộ ~13.7 phút; e2e ~2.4 phút.

## Playbook: dữ liệu giả định để chạy thử full pipeline — 2026-12-03

### Đã hoàn thành
- Người dùng (2026-12-03) cho phép Agent giả định số liệu playbook (bản test, chưa cần chính xác) để chạy full pipeline. Migration mới `supabase/migrations/20261203000001_playbook_mvp_test_data.sql`:
  - seed 12 bảng Phase 2/3 còn trống (`quy_tac_phan_mach` 12 nhóm mạch khớp `lop_dau_cuoi.nhom_mach`, `quy_tac_bao_ve_dong_ro` 13, `quy_tac_vi_tri_tu` 11, `kich_thuoc_tu_du_kien` 12, `quy_tac_tuyen_day` 9, `phuong_phap_lap_dat` B1/E, `kha_nang_mang_dong_cap` 80 (Cu, PVC/XLPE, 2/3 lõi, B1/E, 1,5–70 mm²), `he_so_hieu_chinh_nhiet_do` 22, `he_so_nhom_mach` 21, `ong_luon_day` 6, `mang_cap` 6, `phu_kien_tuyen` 36);
  - thêm tham số `HE_SO_DONG_THOI_TU_TANG/_TU_TONG/_NHOM_RCD`, `DIEN_TRO_NOI_DAT_RA_OHM`; `lop_phu_tai.he_so_nhu_cau`;
  - điền ô NULL của `danh_muc_day_cap`, `thiet_bi_dong_cat`, `tu_phan_phoi` (không ghi đè ô đã có); thêm 54 tủ (bản lắp nổi, tủ phụ, tủ tổng 48 ô).
  - Mọi dòng `'Cần xác minh'` + `ghi_chu_gia_dinh 'Giả định MVP: …'` (456 dòng mới, tổng 539) — liệt kê ở `docs/playbook-assumptions.md` (sinh từ DB project test).
- Đã áp lên **project test** (`bash scripts/test-db.sh push`). Snapshot dựng được: 42 tham số, catalog 300 mục.
- Kiểm chứng: unit 529 passed; integration `--run-cloud` 83 passed, 1 skipped (`test_graph_on_fixture.py::test_real_playbook_has_routing_parameters_and_blocks_on_missing_zone_costs` tự skip khi playbook đã có vùng `ceiling` — đúng thiết kế); e2e 7 passed; `check.sh`, `check-architecture.sh` đạt.
- Chạy kịch bản `tests/e2e/test_full_pipeline.py` với **playbook thật đọc từ project test** (fake store + LLM giả lập, script ở scratchpad, không commit): pass tới xuất IFC/CSV/SLD. `test_sizing_flow` chỉ lệch 1 khẳng định chuỗi tên cáp trong SVG (tên hiển thị catalog thật khác fixture) — không phải thiếu dữ liệu.

### Quyết định / thay đổi quy tắc kiểm chứng (theo yêu cầu người dùng)
- Trước đây 3 hệ số đồng thời cố ý không seed ("kỹ sư nhập"); nay giả định 0,8 / 0,7 / 0,7.
- Test sửa vì khóa trạng thái trước migration này (không đổi bất biến cờ giả định): `tests/integration/playbook/test_playbook_migration.py` (thêm `ASSUMPTION_KEYS` cho 12 bảng mới với khóa ghép `/`; `tu_phan_phoi` 96 dòng; `missing > 0` chỉ còn với `dau_noi_dien`; `SPD-2P`/`MCB-4P-6A` có số mô đun giả định; tổng 539; `HE_SO_DONG_THOI_*` = 3 dòng có cờ giả định), `tests/integration/playbook/test_repository.py` (42 tham số, số catalog mới; edge case thiếu tham số dùng mã không tồn tại).

### Việc còn lại / rủi ro
- **Chưa áp lên project chính** (cần người dùng cho phép, §9); project chính còn thiếu 11 migration trước đó (xem mục 2026-12-02).
- Số liệu là giả định thử nghiệm (IEC làm tròn, không theo hãng): sạc xe dùng RCD loại A (thực tế cần B/F), chỉ có phương pháp B1/E, `duong_cong` thiết bị để NULL.
- Chưa chạy pipeline với LLM thật trên IFC thật (cần người dùng cho phép).

### File đã sửa
- `supabase/migrations/20261203000001_playbook_mvp_test_data.sql` (mới), `docs/playbook-assumptions.md`, `tests/integration/playbook/test_playbook_migration.py`, `tests/integration/playbook/test_repository.py`, `session-handoff.md`.

## Xóa bảng phương án cũ + cột "Nội dung" review — 2026-12-03

### Đã hoàn thành
- UI review (commit `6752483`): `summarize()` cắt JSON 160 ký tự làm mất `ifc_class`; thay bằng `contentFields()` (`api/static/ui.js`) + `contentCell()` (`api/static/app.js`): mỗi trường một dòng, `ifc_class` lên đầu, JSON đầy đủ trong `<details>`. Test `tests/unit/api/test_frontend_ui.py::test_content_fields_show_ifc_class_first_untruncated`.
- Người dùng hỏi vì sao `phien_ban_phuong_an_bo_tri` trống sau khi duyệt: bảng cũ, không còn code ghi (phương án nằm ở `design_revisions` stage `devices`). Theo yêu cầu người dùng, thêm migration `supabase/migrations/20261203000000_drop_legacy_plan_tables.sql` xóa `phien_ban_phuong_an_bo_tri`, `phien_ban_phuong_an_tu_dien`, `panel_design_contexts`, RPC `panel_assert_source/register_context/load_context/save_revision/set_render`, hàm `panel_sld_has_content`, trigger `guard_placement_revision`. Không có caller trong code.
- Đã áp lên **project test** (`bash scripts/test-db.sh push`). Bỏ tên bảng khỏi `tests/fakes/fake_supabase.py` và `tests/support/cloud_cleanup.py`; ghi chú ở `docs/architecture.md` §17.2a.

### Việc còn lại
- **Chưa áp lên project chính** (cần người dùng cho phép, AGENTS.md §9). Migration xóa luôn dữ liệu còn trong các bảng cũ.
- `phase1_questionnaire_revisions`, `phase1_custom_devices` cũng là bảng cũ (§17.2) nhưng chưa xóa — ngoài phạm vi yêu cầu.

### File đã sửa
- `supabase/migrations/20261203000000_drop_legacy_plan_tables.sql` (mới), `tests/fakes/fake_supabase.py`, `tests/support/cloud_cleanup.py`, `docs/architecture.md`, `session-handoff.md`.

## Sửa bug frontend "Cannot read properties of null (reading 'replace')" — 2026-12-03

### Đã hoàn thành
- Nguyên nhân: stage chưa có draft → `loadSection()` gọi `renderEditForm()` với `state.section = null`, `state.items = []`; `fillFields()` gọi `editableFields(null, undefined)` → `entityOf()` chạy `section.replace` trên `null`.
- Sửa: `entityOf()` (`api/static/ui.js`) dùng `String(section || "")`; `editableFields()` trả `[]` khi không có item; `fillFields()` trong `renderEditForm()` (`api/static/app.js`) thoát sớm khi không có item.
- Test hồi quy `tests/unit/api/test_frontend_ui.py::test_ui_helpers_tolerate_missing_draft` (chạy `ui.js` bằng node; fail trước khi sửa, pass sau). `check.sh` đạt (528 unit), `check-architecture.sh` đạt, `tests/e2e/test_frontend_smoke.py` pass.

### Ghi chú vận hành (không sửa code)
- `Lỗi: 503` trong Nhật ký khi chạy devices = OpenRouter trả HTTP 503 (model `:free` quá tải); Orchestrator ghi `code` của exception. Chạy lại hoặc đổi `LLM_MODEL`.
- `SUPABASE_DATABASE_ERROR` (`PGRST205`) khi mở frontend: server của người dùng đã kết nối nhầm vào project chính (thiếu bảng `project_state`), trong khi `.env` trỏ project test; nghi do biến môi trường đặt trong phiên terminal. Khởi động lại server ở terminal mới.
- Phiên này tạo project `pytest-debug-create` trên project test khi tái hiện lỗi; `scripts/cleanup_test_cloud.py` dọn được.

### File đã sửa
- `api/static/ui.js`, `api/static/app.js`, `tests/unit/api/test_frontend_ui.py` (mới), `session-handoff.md`.

## Guard test cloud: cho phép `.env` trỏ vào project test — 2026-12-02

### Đã hoàn thành
- Kiểm tra (chỉ đọc) lịch sử migration project chính `tqbdvluuhzssinokysxd`: đã áp `20261111000000`, `20261111000001`; **chưa áp 11 migration** `20261114000000` → `20261202000004`. Remote có 3 bản ghi không khớp file local (`20261116171417`, `20261116171426`, `20261116171433`, nhiều khả năng là bản áp tay của project_schema/phase1_questionnaire) → cần đối chiếu rồi `supabase migration repair` trước khi push (cần người dùng cho phép, §9).
- `load_test_cloud_config()` (`tests/support/cloud_guard.py`): tách `_linked_project_ref()` và `_app_env_ref()`; cờ tùy chọn `SUPABASE_TEST_ALLOW_APP_ENV=1` trong `.env.test` cho phép `SUPABASE_URL` của `.env` trùng ref project test. Ref trùng `supabase/.temp/project-ref` luôn bị từ chối.
- Test mới trong `tests/unit/test_cloud_guard.py`: `test_allows_app_env_on_test_project_with_opt_in`, `test_opt_in_requires_exact_value` (0/true/yes/rỗng vẫn bị từ chối), `test_opt_in_never_allows_linked_project`. 17 passed.

### Quyết định / thay đổi quy tắc kiểm chứng
- **Nới guard theo yêu cầu người dùng**: người dùng muốn `.env` chính dùng project test. Mặc định không đổi (không có cờ → vẫn từ chối); chỉ bật bằng cờ tường minh. AGENTS.md §4.1 cập nhật ngoại lệ.

### Rủi ro
- Khi `.env` trỏ vào project test, `bash scripts/test-db.sh reset` xóa luôn dữ liệu app dev trên project đó.

### File đã sửa
- `tests/support/cloud_guard.py`, `tests/unit/test_cloud_guard.py`, `.env.test.example`, `AGENTS.md`, `session-handoff.md`.

## F032 — Dọn code cũ §17.1/§17.2 → `pass` — 2026-12-02

### Đã hoàn thành
- Xóa: tools cũ (`panel_calc`, `panel_contracts`, `panel_get_load_summary`, `panel_suggest_topology`, `panel_suggest_location`, `panel_validation`, `panel_write`, `sld_generator`, `routing`, `ifc_read`, `calc_preliminary_load`), `database/panel_store.py`, `ifc_engine/writer.py`, `electrical_design/`, `api/routes/{agent,review,panels}.py`, WebSocket `/agent/ws`, `Settings.enable_ifcmcp` + extra `ifcmcp` (`uv lock` gỡ 4 gói), 12 file lỗi thời trong `docs/`, `ENABLE_IFCMCP`/`STATE_DB` khỏi `.env.example`. README viết lại theo API §16.1.
- Test dùng route cũ chuyển sang `/stages` qua helper mới `tests/support/stage_api.py` (`run_stage()` POST run 202 rồi chờ `Orchestrator.background` xong; `draft()` = draft + `revisions/{version}`; `approve/operate/reopen`).
- `scripts/architecture-baseline.txt` rỗng; `ruff format --check .` đạt toàn repo.
- Test: unit toàn bộ pass (thêm `tests/unit/api/test_legacy_cleanup.py` 27); integration chạy chọn lọc các file bị sửa (`--run-cloud`): 11 passed (~250 s); e2e 7 passed (~210 s).

### Quyết định / thay đổi quy tắc kiểm chứng
- **Đổi cách gọi API trong test** (không đổi assertion nghiệp vụ): `/agent/run` đồng bộ → `/stages/{stage}/run` nền + chờ; approve không còn gửi `reviewer_id` (người duyệt = `settings.local_reviewer_id`); sửa draft không gửi `plan_id` (route lấy draft mới nhất). `test_phase2_flow` gọi applier trực tiếp với `local_reviewer_id`.
- **Mâu thuẫn tài liệu, chưa tự quyết**: §17.1 ghi xóa mọi file `docs/` trừ `architecture.md`, nhưng AGENTS.md §1 bắt buộc đọc `docs/PRODUCT.md`, `docs/RELIABILITY.md`; `docs/playbook-assumptions.md` được migration và `tests/integration/playbook/test_playbook_migration.py` đối chiếu → giữ 3 file này, ghi ở §17.2a. Cần người dùng quyết.
- `scripts/check_architecture.py` vẫn liệt kê `memory`, `electrical_design` trong danh sách cấm — không sửa (quy tắc kiểm chứng; vô hại).

### Việc còn lại / rủi ro
- Không chạy toàn bộ `tests/integration --run-cloud` (chỉ các file bị sửa + `tests/integration/api`).
- `.env` local còn khóa `ENABLE_IFCMCP`, `IFCMCP_*`, `STATE_DB` (Settings `extra="ignore"` nên vô hại); người dùng có thể tự xóa.
- HEAD đang detached (như các phiên trước).

### File đã sửa
- `M .env.example`
- `M README.md`
- `M api/app.py`
- `M api/frontend.py`
- `D  api/routes/agent.py`
- `D  api/routes/panels.py`
- `D  api/routes/review.py`
- `M api/websocket.py`
- `M config/settings.py`
- `D  database/panel_store.py`
- `D  docs/architecture-consultation.md`
- `M docs/architecture.md`
- `D  docs/backend-pipeline.md`
- `D  docs/frontend-demo.md`
- `D  docs/note.md`
- `D  docs/phase2-contract-examples.json`
- `D  docs/phase2-contracts.schema.json`
- `D  docs/phase2-dev-c-tools.md`
- `D  docs/phase2_tools.md`
- `D  docs/questionnaire_checklist_api.md`
- `D  docs/tool-schemas.json`
- `D  docs/tools_list.md`
- `D  docs/verification-report.md`
- `D  electrical_design/__init__.py`
- `D  electrical_design/__main__.py`
- `D  electrical_design/cli.py`
- `D  electrical_design/export_tools.py`
- `M feature_list.json`
- `D  ifc_engine/writer.py`
- `M pyproject.toml`
- `M scripts/architecture-baseline.txt`
- `M tests/e2e/test_full_pipeline.py`
- `M tests/e2e/test_phase1_flow.py`
- `M tests/e2e/test_phase2_flow.py`
- `M tests/e2e/test_rollback_flow.py`
- `M tests/e2e/test_routing_flow.py`
- `M tests/e2e/test_sizing_flow.py`
- `M tests/integration/agent/test_phase1_flow_fake_llm.py`
- `M tests/integration/agent/test_proposals.py`
- `M tests/integration/agent/test_reopen_reconcile.py`
- `M tests/integration/phase2/test_panel_apply.py`
- `D  tools/calc_preliminary_load.py`
- `D  tools/ifc_read.py`
- `D  tools/panel_calc.py`
- `D  tools/panel_contracts.py`
- `D  tools/panel_get_load_summary.py`
- `D  tools/panel_suggest_location.py`
- `D  tools/panel_suggest_topology.py`
- `D  tools/panel_validation.py`
- `D  tools/panel_write.py`
- `D  tools/routing.py`
- `D  tools/sld_generator.py`
- `M uv.lock`
- `?? tests/support/stage_api.py`
- `?? tests/unit/api/test_legacy_cleanup.py`

## F030 — API local §16.1 + sự kiện WebSocket; F031 — Frontend tối giản §16.2 → `pass` — 2026-12-02

### Đã hoàn thành
- F030: `api/routes/stages.py` (run/cancel/draft/draft/operations/approve/reopen/reconcile/revisions), `api/routes/artifacts.py` (list/download/retry), `GET /projects`, `GET /readiness`, WS `/projects/{id}/events` (replay `pipeline_events` + live). `api/errors.py` ánh xạ lỗi §16.1, `api/events.py` (`EventBus`), `contracts/events.py` (`PipelineEvent`). Orchestrator: `start_stage()` chạy nền, `run_stage(run_id=...)`, mọi sự kiện Agent đi qua `_event()` (lưu trước, phát sau, seq tăng dần/run), `event_sink` cho cả lượt tự kích hoạt. Store: `EventStore.replay`, `ProjectStore.list_projects`, `ArtifactStore.get/read`, `RevisionStore.history`. `agent/runtime_artifacts.py` (`ArtifactRetrier`). Auth `Authorization: Bearer` (giữ `X-API-Key`). `Settings.local_reviewer_id`.
- F031: `api/static/` (index.html, app.js, ui.js, styles.css); `electrical_design/web/` bị xóa; `/demo-assets` → `/static`.
- Test: unit `tests/unit/api/test_error_mapping.py` 12 (toàn unit 494 passed); integration `tests/integration/api/test_stage_routes.py` 4 passed (fake Supabase); e2e `tests/e2e/test_frontend_smoke.py` 1 (toàn e2e 7 passed). check.sh, check-architecture.sh đạt.

### Quyết định / thay đổi quy tắc kiểm chứng
- **Đổi assertion**: `tests/integration/agent/test_proposals.py::test_unknown_or_malformed_proposal_id` từ 422 → 400 cho id không phải UUID, vì §16.1 quy định input sai = 400 (tài liệu thắng). Lỗi Supabase/mạng trước trả 503, nay 500 theo §16.1.
- Thân lỗi thống nhất `{"error": {"code","message","issues"}}`; bỏ khóa `detail` cũ.
- `run`/`reconcile` trả 202 + `run_id`; transition sai báo 409 ngay. Một project chỉ một lượt chạy nền (`busy` → 409).
- Route cũ (`/review`, `/agent/run`, `/agent/ws`, `/panels`) giữ để không phá test/luồng hiện có; nên dọn trong một feature riêng.
- Trạng thái thay đổi trong bảng review suy từ `diff.changes` + issue `LOCK_CONFLICT` (ReconcileReport không được lưu trong draft). Chi tiết ghi vào §16.1/§16.2 của `docs/architecture.md`.

### Việc còn lại / rủi ro
- Chưa chạy `--run-cloud`: `EventStore.replay` (`.filter("seq","gt",...)`) mới chỉ chạy trên fake Supabase.
- Frontend chưa thử trên trình duyệt thật (không có Playwright); e2e cần `node` trên máy.
- `tests/integration/exports/test_export_build.py::test_export_build_writes_valid_model_and_csv_idempotently` lỗi một lần khi chạy cả `tests/integration` (thiếu `PanelName` trong Pset), chạy riêng thì 3 passed → có thể phụ thuộc thứ tự/trạng thái, chưa điều tra (không thuộc F030/F031).
- Migration F019 vẫn chưa áp lên project chính.

### File đã sửa
- Mới: `api/errors.py`, `api/events.py`, `api/routes/stages.py`, `api/routes/artifacts.py`, `api/static/{index.html,app.js,ui.js,styles.css,package.json}`, `agent/runtime_artifacts.py`, `contracts/events.py`, `tests/unit/api/{__init__,test_error_mapping}.py`, `tests/integration/api/{__init__,test_stage_routes}.py`, `tests/e2e/test_frontend_smoke.py`.
- Sửa: `agent/orchestrator.py`, `api/app.py`, `api/frontend.py`, `api/websocket.py`, `api/routes/project.py`, `config/settings.py`, `database/{artifact_store,event_store,project_store,readiness,revision_store}.py`, `.env.example`, `tests/integration/agent/test_proposals.py`, `docs/architecture.md` (§16.1, §16.2), `feature_list.json`, `session-handoff.md`.
- Xóa: `electrical_design/web/*`.

### Hiệu năng
- `test_stage_routes.py` ~24 s (4 test); `test_frontend_smoke` ~22 s; toàn e2e ~150 s.

## F029 — Export: IFC gộp, cable_schedule.csv, boq.csv → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/exports.py` (mới): `ExportManifest` (§12.6).
- `exports/` (mới): `csv_format.py` (`write_csv` UTF-8 BOM, `fmt`, `ExportDataError`), `cable_schedule.py` (`build_cable_schedule`, cột §15.3), `boq.py` (`build_boq`, cột §15.4, tổng theo tầng, góc/nhánh ống/máng BEND/TEE/CROSS, định mức `phu_kien_tuyen`).
- `ifc_engine/export_model.py` (mới): `stamp_layer()` thêm trường `Pset_MVP_Design` §15.1 vào bản sao layer trước khi gộp.
- `tools/phase3/export_build.py` (mới): `export_build()`, `export_id_for()` (UUIDv5 theo nguồn), upload tất định + `artifacts` stage `export`.
- `agent/runtime_export.py` (mới): `ProjectExporter` (nguồn ghim, layer từ apply, SLD final, lưu revision `export`); `api/app.py` cắm `exporter`; `api/routes/project.py` thêm `POST /projects/{id}/export`; `Orchestrator.export()` trả state + `export`.
- Test: unit `tests/unit/exports/` 11 (toàn unit 482 passed); integration `tests/integration/exports/test_export_build.py` 3 passed (fake Supabase, không cần cloud); e2e `tests/e2e/test_full_pipeline.py` 1 (toàn e2e 6 passed). check.sh, check-architecture.sh đạt.

### Quyết định
- Manifest lưu thành revision stage `export` (`created_by="system"`, `request_id="export:{export_id}"`); xuất lại cùng nguồn giữ `created_at` cũ → RPC trả bản đã có (idempotent, không version mới). Stage vẫn chuyển APPROVED bằng `set_stage_status` (không qua RPC duyệt) theo §3.4.
- §15.1 yêu cầu `ExportId` trong Pset của từng phần tử → đóng dấu bản sao layer (chỉ thêm thuộc tính, không đổi GlobalId), không sửa file layer đã apply.
- `phu_kien_tuyen` chưa có dữ liệu → phụ kiện góc/nhánh ghi dòng không mã + cảnh báo `PLAYBOOK_MISSING_DATA` (không chặn export). Thiếu `DU_PHONG_CHIEU_DAI_PCT` thì chặn export.
- Cách hiểu cột/quy tắc chưa nêu rõ ở §15 (nhãn `from` feeder từ nguồn, `phases` nối `;`, khớp phụ kiện theo từ khóa `loai`) ghi vào §15.4 của `docs/architecture.md`.

### Việc còn lại / rủi ro
- Endpoint tải artifact `/projects/{id}/artifacts/{artifact_id}/download` (trong `download_url`) chưa có — F030.
- Kiểm tra mở `model.ifc` trong Revit vẫn thủ công (`tests/acceptance/revit.md`).
- Migration F019 vẫn chưa áp lên project chính. Ổ C: hiện còn ~25 GB, e2e chạy được không cần đổi TMP.

### File đã sửa
- Mới: `contracts/exports.py`, `exports/__init__.py`, `exports/csv_format.py`, `exports/cable_schedule.py`, `exports/boq.py`, `ifc_engine/export_model.py`, `tools/phase3/export_build.py`, `agent/runtime_export.py`, `tests/unit/exports/{__init__,test_cable_schedule,test_boq}.py`, `tests/integration/exports/{__init__,test_export_build}.py`, `tests/e2e/test_full_pipeline.py`.
- Sửa: `agent/orchestrator.py`, `api/app.py`, `api/routes/project.py`, `docs/architecture.md` (§12.6, §15.4), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- `export_build` trên IFC mẫu (đóng dấu 3 layer + gộp + validate + 2 CSV) ~8–10 s; integration `test_export_build.py` ~36 s; e2e `test_full_pipeline` ~42 s.

## F028 — design_apply: layer_routing và layer_panels cuối → `pass` — 2026-12-02

### Đã hoàn thành
- `ifc_engine/writers/routing.py` (mới): `write_routing()` — `IfcCableSegment` mỗi `RouteSegment` (profile tròn theo `cable.outer_diameter_mm`, cáp chung ống/máng xếp cạnh nhau), `IfcCableFitting(JUNCTION)` tại điểm đổi hướng, `IfcCableCarrierSegment` theo `ContainmentRun.path` (ống `IfcCircleHollowProfileDef`, máng/trunking `IfcRectangleProfileDef`), `IfcCableCarrierFitting` BEND/TEE/CROSS (`IfcTriangulatedFaceSet`), `IfcDistributionCircuit` + `IfcRelAssignsToGroup` + `IfcRelServicesBuildings`, `IfcDistributionSystem`, `IfcRelConnectsPorts` CB → cáp → thiết bị/CB tổng tủ dưới.
- `ifc_engine/writers/panels.py`: `write_panels(selections, devices)` bản final (kích thước tủ thật, `Status="final"`, `IfcProtectiveDevice` aggregate vào tủ, port in/out); bản sơ bộ giữ nguyên hành vi.
- `ifc_engine/writers/common.py`: helper `point/direction/body_shape/nest_ports/external_ref` (`EXTERNAL_REF`).
- `ifc_engine/merger.py`: ánh xạ cuống tham chiếu chéo layer, sao chép thêm `IfcRelAggregates` (trừ khung), `IfcRelAssignsToGroup`, `IfcRelConnectsPorts`, `IfcRelServicesBuildings`; kiểm port nối phải thuộc phần tử.
- `ifc_engine/layers.py`: `build_design_layers()`, `panel_devices()`, `device_refs()`.
- `tools/phase3/design_apply.py` (mới): `design_apply()`, `carrier_sections()`; `agent/runtime_sizing.py::SizingApplier`; `api/app.py` đăng ký applier `Stage.SIZING`.
- Test: unit `tests/unit/ifc_engine/test_routing_writer.py` 8 (toàn unit 471 passed); integration `tests/integration/ifc_engine/test_design_apply.py` 2 (cùng `tests/integration/ifc_engine` 8 passed, `tests/integration/phase2/test_panel_apply.py --run-cloud` 1 passed vì merger đổi); e2e 5 passed (`test_sizing_flow` thêm assert layer cuối). check.sh, check-architecture.sh đạt.

### Quyết định
- Quan hệ chéo layer (mạch ↔ CB ở layer_panels ↔ thiết bị ở layer_devices) không tham chiếu chéo file được → layer ghi "cuống" (`Description="MVP_EXTERNAL_REF"`, cùng GlobalId, không hình học), merger ánh xạ sang thực thể thật; layer link riêng trong Revit vẫn mở được (cuống không có hình học). Ghi vào §6.4.
- §6.2 cho phép thiết bị trong tủ "khối hộp theo module hoặc không hình học", nhưng validator đòi mọi phần tử hệ thống có Body và đúng một tầng → CB có hình học là lát cắt hộp tủ theo tỉ lệ `modules` (không hard-code bề rộng mô đun 17,5 mm) và được chứa trực tiếp trong tầng của tủ (ngoài `IfcRelAggregates`). Không đổi quy tắc validator.
- CB của feeder từ điểm đấu nối nguồn (`upstream_panel_id=None`) đặt trong tủ phía dưới (tủ tổng) vì MVP chưa có thực thể "điểm đấu nối".
- Port IFC nối 1–1 → chỉ thiết bị cuối `stops` được nối port với cáp; thiết bị dừng giữa tuyến chỉ được gán vào mạch.
- Không dùng pset chuẩn `Pset_CableSegmentTypeCableSegment`… (helper `property_set` chỉ ghi IfcLabel/IfcReal, sai kiểu đo của template); dữ liệu nằm trong `Pset_MVP_Design`. Cần bổ sung nếu kiểm tra Revit yêu cầu.

### Việc còn lại / rủi ro
- Kiểm tra mở `model.ifc` trong Revit là thủ công (`tests/acceptance/revit.md`), chưa làm.
- **Ổ C: đầy (`3 MB trống)**: upload multipart trong e2e lỗi "error parsing the body" vì file tạm ghi vào C:. Lần chạy này đặt `TMP/TEMP` và `--basetemp` sang `D:/AI AGENT/MVP/.tmp-tests` (ngoài repo, xóa được). Cần giải phóng ổ C:.
- Migration F019 vẫn chưa áp lên project chính (từ phiên trước).

### File đã sửa
- Mới: `ifc_engine/writers/routing.py`, `tools/phase3/design_apply.py`, `tests/unit/ifc_engine/test_routing_writer.py`, `tests/integration/ifc_engine/test_design_apply.py`.
- Sửa: `ifc_engine/writers/common.py`, `ifc_engine/writers/panels.py`, `ifc_engine/merger.py`, `ifc_engine/layers.py`, `agent/runtime_sizing.py`, `api/app.py`, `tests/e2e/test_sizing_flow.py`, `docs/architecture.md` (§6.4, §12.6), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- `design_apply` trên IFC mẫu (sinh 2 layer + gộp + validate) `6–8 s; integration `test_design_apply.py` `16 s.

## F019 — Agent đề xuất thay đổi → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/pipeline.py` (mới): `ProposeChangeInput/Output`, `PipelineStatusOutput`, `StageStateView` (§8.6).
- `tools/common/pipeline_tools.py` (mới): `PipelineTools` — tool chung `pipeline_get_status`, `pipeline_propose_change`; đăng ký cho devices/panels/routing/sizing qua `PlacementBackend.add_pipeline_tools()`.
- `database/proposal_store.py`: `list`, `pending_feedback`, `mark_consumed`; `decide` trả `StoreConflict(INVALID_TRANSITION, reason=proposal_not_pending)`.
- `agent/orchestrator.py`: `accept_proposal` (reopen + accepted), `reject_proposal` (mới), `run_stage` ghép feedback từ proposal accepted chưa dùng (`proposal_feedback`) và đánh dấu đã dùng khi lượt chạy lưu được draft.
- `api/routes/proposals.py` (mới): `GET /projects/{id}/proposals?status=`, `POST .../{pid}/accept|reject`.
- Migration `20261202000004_change_proposal_feedback.sql`: cột `consumed_run_id`, `consumed_at`, check constraint, `change_proposals_guard` thay bằng bản chặn sửa consumed. Đã `bash scripts/test-db.sh push` lên project test.
- Test: unit `tests/unit/tools/test_propose_change.py` 14 (toàn unit 463 passed); integration `tests/integration/agent/test_proposals.py` 2 + `tests/integration/database/test_proposal_store_cloud.py` 1 (cùng `tests/integration/agent`, `tests/integration/database`: 32 passed, --run-cloud); e2e 5 passed. check.sh, check-architecture.sh đạt.

### Quyết định
- Feedback "cho lượt chạy tiếp theo" (§3.4) lưu bền vững trong `change_proposals` (cột mới) thay vì bộ nhớ process; chỉ coi là đã dùng khi lượt chạy lưu được draft mới (lượt lỗi/không có draft thì lượt sau vẫn nhận).
- `pipeline_propose_change` từ chối (`INVALID_TOOL_CALL`) target chưa từng duyệt hoặc questionnaire/export (accept sẽ không reopen được); gọi lại cùng lý do khi proposal còn pending → trả proposal cũ.
- Đổi test cũ có lý do: `tests/unit/agent/test_toolsets.py::test_devices_toolset_uses_placement_names` — trước đây loại trừ tool chung vì chưa hiện thực; nay yêu cầu đủ toolset.
- Sửa ngoài phạm vi (hẹp): `tests/fakes/fake_supabase.py` (mặc định cột mới + mô phỏng trigger `change_proposals_guard`).

### Việc còn lại / rủi ro
- **Migration mới chưa áp lên project chính** — cần người dùng cho phép rõ ràng trước khi push (nếu không, `run_stage` lỗi do thiếu cột `consumed_at` trên project chính).
- Chưa phát sự kiện WebSocket `type="proposal"`; frontend chưa có hộp Chấp nhận/Từ chối (F030/F031).

### File đã sửa
- Mới: `contracts/pipeline.py`, `tools/common/pipeline_tools.py`, `api/routes/proposals.py`, `supabase/migrations/20261202000004_change_proposal_feedback.sql`, `tests/unit/tools/test_propose_change.py`, `tests/integration/agent/test_proposals.py`, `tests/integration/database/test_proposal_store_cloud.py`.
- Sửa: `database/proposal_store.py`, `agent/orchestrator.py`, `agent/runtime.py`, `agent/runtime_panels.py`, `agent/runtime_routing.py`, `agent/runtime_sizing.py`, `api/app.py`, `tests/fakes/fake_supabase.py`, `tests/unit/agent/test_toolsets.py`, `docs/architecture.md` (§4.2, §5.5), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- Integration `test_proposals.py` ~20 s (chủ yếu Phase 0–1 trên IFC mẫu).

## F027 — Stage sizing: validate, draft, giải thích, SLD hoàn chỉnh → `pass` — 2026-12-02

### Đã hoàn thành
- `engines/validation/sizing.py` (mới): `validate_sizing()` (bước 3.9: phủ tuyến, quá tải, ΔU, ngắn mạch, RCD, tủ + mô đun dự phòng, ống/máng, chọn lọc, `PLAYBOOK_UNVERIFIED` mỗi mục catalog, `lock_conflicts()`).
- `engines/sizing/explain.py` (mới): `explain_entity()` — các bước tính đã thế số cho line/rcd_group/panel/containment + tham số + catalog đã dùng.
- `engines/sizing/cabinet.py`, `containment.py`, `runner.py`: `locked_cabinets` / `locked_containments` (giữ vỏ tủ/ống kỹ sư khóa, kiểm tra lại); `cable.cable_spec_for()`.
- `sld/renderer.py`: `render_final_sld()` (SLD hoàn chỉnh: CB, Icn, cáp, L, PP lắp, ΔU cộng dồn, Ik max/min, vỏ tủ, RCCB thật); SLD sơ bộ không đổi.
- `tools/phase2/panel_sld.py`: `PanelSldRenderer(stage="sizing")` → artifact `sld_final`, path `{project}/sizing/...`.
- `tools/phase3/sizing_drafts.py` (mới): `SizingDraftService` (`sizing_run` system; tool Agent `sizing_validate`, `sizing_get_draft`, `sizing_explain_entity`, `sizing_modify_draft`, `sizing_rerun`; `modify()` cho kỹ sư).
- `agent/runtime_sizing.py` (mới), `agent/prompts/phase_sizing.py`, `build_sizing_prompt`; `api/app.py` cắm runner/editor; `api/routes/review.py` thêm `stage=sizing`; `Orchestrator.approve` bắt lỗi auto sizing.
- Contract `SizingRunInput/Output`, `ExplainEntityInput/Output`, `SIZING_DRAFT_SECTIONS` (contracts/sizing.py).
- Test: unit `test_sizing_validation.py` 9, `test_sizing_explain.py` 3, `sld/test_final_sld.py` 3, `tools/test_sizing_drafts.py` 5 (toàn unit 449 passed); integration `tests/integration/phase3/test_sizing_stage.py` + `phase2/test_sld_artifact.py` passed (--run-cloud, project test); e2e 5 passed (mới `test_sizing_flow.py`). check.sh, check-architecture.sh đạt.

### Quyết định (cần kỹ sư/tài liệu xác nhận; ghi ở §12.6 "Chi tiết F027")
- Sửa catalog luôn tự khóa trường kể cả khi Agent sửa (engine chỉ giữ trường khóa khi kiểm tra lại); Agent chỉ bị `LOCK_CONFLICT` với khóa của thực thể `origin="engineer"`.
- Vỏ tủ/ống đã khóa không đạt → vẫn giữ lựa chọn + error (`CABINET_NOT_FOUND`/`CONTAINMENT_OVERFILL`), không tự thay.
- `sizing_run` không tạo version mới khi kết quả trùng draft mới nhất; playbook thiếu dữ liệu → `SizingBlocked` (PLAYBOOK_MISSING_DATA), duyệt routing vẫn thành công, `last_error` ghi mã.
- `thermal_ok=None` (thiếu I²t) không thành issue ở validate (engine đã cảnh báo trong `unresolved`).
- Sửa ngoài phạm vi (hẹp): `api/routes/review.py` (`ReviewStage` thêm sizing, F030 làm API đầy đủ); `tests/e2e/test_routing_flow.py` chỉ sửa chú thích + thêm assert `last_error` vì sizing nay tự chạy (trạng thái sizing vẫn `not_started` như trước).

### Việc còn lại / rủi ro
- Duyệt sizing chưa có applier (layer IFC cuối, F028). `sizing_rerun` chưa có endpoint API riêng (F030).
- Playbook thật: `HE_SO_DONG_THOI_NHOM_RCD` chưa seed, `tu_phan_phoi.kieu_lap_dat` nhiều NULL (xem F026) → sizing trên dữ liệu thật có thể `blocked`/`CABINET_NOT_FOUND`.
- Feeder không có đường cong trong catalog (MCB thiếu `duong_cong`) → `DISCONNECTION_NOT_ASSURED` + `PLAYBOOK_MISSING_DATA`.

### File đã sửa
- Mới: `engines/validation/sizing.py`, `engines/sizing/explain.py`, `tools/phase3/sizing_drafts.py`, `agent/runtime_sizing.py`, `agent/prompts/phase_sizing.py`, `tests/support/sizing_playbook.py`, `tests/unit/engines/{test_sizing_validation,test_sizing_explain}.py`, `tests/unit/sld/test_final_sld.py`, `tests/unit/tools/test_sizing_drafts.py`, `tests/integration/phase3/test_sizing_stage.py`, `tests/e2e/test_sizing_flow.py`.
- Sửa: `contracts/sizing.py`, `engines/sizing/{cabinet,containment,runner,cable}.py`, `sld/renderer.py`, `tools/phase2/panel_sld.py`, `agent/context_builder.py`, `agent/orchestrator.py`, `api/app.py`, `api/routes/review.py`, `tests/e2e/test_routing_flow.py`, `docs/architecture.md` (§12.6, §15.2), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- `run_sizing` trên fixture < 0,1 s; e2e sizing ~19 s (chủ yếu Phase 0–2 trên IFC mẫu); integration sizing ~13 s.

## F026 — Sizing: RCD, tủ, ống/máng → `pass` — 2026-12-02

### Đã hoàn thành
- `engines/sizing/cabinet.py` (mới): `select_rcd_and_cabinets()` — 3.7: CB tổng tủ (In ≥ Ib feeder, ≥ `TI_LE_CHON_LOC` × In lớn nhất phía dưới, Icn ≥ Ik max thanh cái), nâng CB đầu feeder theo chọn lọc (chọn lại cáp qua `size_line(min_in_a=…)`), RCCB nhóm `shared_rccb`, kiểm tra RCBO nhóm `per_circuit_rcbo`, chọn vỏ tủ nhỏ nhất có dự phòng `DU_PHONG_MO_DUN_PCT` (`CABINET_NOT_FOUND`).
- `engines/sizing/containment.py` (mới): `size_containment()` — 3.8: ống (lấp đầy + tỉ lệ đường kính), máng/trunking (lấp đầy diện tích hữu ích), tính tại điểm nhiều cáp nhất, một cỡ cho cả run (`CONTAINMENT_OVERFILL`).
- `engines/sizing/runner.py`: tách `run_sizing_loop()` (3.3–3.6); `run_sizing()` chạy thêm 3.7 → (CB feeder đổi thì `attach_checks()` tính lại 3.5/3.6) → 3.8; `SizingLoopResult` thêm `rcd_selections`, `panel_selections`, `containment_sizings`, `feeder_protection_updates`.
- `engines/sizing/protection.py`: tách `protection_spec()`; `cable.size_line()` thêm `min_in_a`.
- Contract §12.6 3.7/3.8 (`SelectRcdCabinetsInput/Output`, `SizeContainmentInput/Output`); tool `SizingTools.sizing_select_rcd_and_cabinets`, `sizing_size_containment`.
- Test: `test_rcd_cabinet.py` 11, `test_containment_sizing.py` 10 passed (toàn unit 429 passed). Integration/e2e: feature không khai báo, không chạy.

### Quyết định (cần kỹ sư/tài liệu xác nhận; đã ghi ở §12.6 "Chi tiết F026")
- "In lớn nhất phía dưới" không tính RCCB; CB tổng tủ và CB đầu feeder vào tủ dùng cùng yêu cầu chọn lọc (CB tổng tủ phụ coi như thiết bị cách ly, không xét chọn lọc giữa hai CB này).
- CB tổng còn phải có Icn/Icu ≥ Ik max thanh cái (§13.5 không ghi rõ) → `BREAKING_CAPACITY_INSUFFICIENT`.
- RCCB: IΔn bằng đúng `required_idn_ma`, loại ≥ yêu cầu (AC < A < F < B). Sai IΔn/loại → `DISCONNECTION_NOT_ASSURED`; In không đủ → `OVERLOAD_COORDINATION_FAILED`.
- `spare_pct = (modules_available/modules_used − 1) × 100`; tủ chưa có vị trí → không lọc kiểu lắp; tủ vượt envelope → warning `PANEL_LOCATION_INVALID` (va chạm thật cần IFC, chưa kiểm).
- Cáp một lõi tính `số pha + 2` sợi (pha, N, PE) cùng đường kính pha (thiên an toàn).

### Việc còn lại / rủi ro
- Playbook thật: `HE_SO_DONG_THOI_NHOM_RCD` chưa seed → mọi phương án có nhóm `shared_rccb` bị `blocked`; `tu_phan_phoi.kieu_lap_dat` nhiều dòng NULL → tủ có vị trí sẽ `CABINET_NOT_FOUND` (data `incomplete_items`).
- RCBO ở 3.4 (`select_protection`) chưa lọc IΔn/loại; 3.7 chỉ phát hiện, chưa tự chọn lại.
- F027: `sizing_run`/`SizingRunInput/Output`, `SizingPayload`, khóa `cabinet_catalog_id`/`containment.catalog_id`.

### File đã sửa
- Mới: `engines/sizing/{cabinet,containment}.py`, `tests/unit/engines/{test_rcd_cabinet,test_containment_sizing}.py`.
- Sửa: `contracts/sizing.py`, `engines/sizing/{runner,cable,protection}.py`, `tools/phase3/sizing_tools.py`, `tests/unit/engines/sizing_fixture.py` (tham số 3.7/3.8, RCCB, tủ, ống, máng), `docs/architecture.md` (§12.6), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- 21 unit test mới ~2,9 s; `run_sizing` trên fixture < 0,1 s.

## F025 — Sizing: sụt áp, ngắn mạch, vòng lặp → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/sizing.py`: thêm contract §12.6 3.5/3.6 (`VoltageDropResult`, `CheckVoltageDropInput/Output`, `ShortCircuitAction`, `ShortCircuitResult`, `BusbarFault`, `CheckShortCircuitInput/Output`).
- `engines/sizing/network.py` (mới): nguồn cấp, chuỗi feeder nguồn → tủ, tổng trở pha/PE.
- `engines/sizing/voltage_drop.py` (mới): `check_voltage_drop()` — ΔU cộng dồn từ điểm đấu nối, giới hạn theo lớp đầu cuối/quy tắc mạch/tham số, tiết diện gợi ý ≤ `TIET_DIEN_TOI_DA_*`, `VOLTAGE_DROP_UNRESOLVABLE`.
- `engines/sizing/short_circuit.py` (mới): `check_short_circuit()` — Ik max thanh cái, Ik min cuối tuyến, Icn, cắt tự động TN (Ia theo đường cong hoặc RCD) / TT (RA·IΔn ≤ 50 V), bền nhiệt k²S² ≥ I²t, `suggested_action`.
- `engines/sizing/runner.py` (mới): `run_sizing()` vòng lặp 3.3→3.6 (gốc xuống lá, ưu tiên feeder khi vượt `SUT_AP_PHAN_BO_TRUC_PCT`, tăng Icn khi catalog có), giữ trường khóa từ `previous`, chế độ `affected_only`.
- `engines/sizing/cable.py`: tách `ampacity_rows()`, `cable_options()`, `apply_locked()`, `line_owners()` (đổi tên từ `_owners`), thêm `min_breaking_ka_override`; `protection.py`: `min_breaking_ka`; `common.py`: `require_params()`, `is_locked()`.
- Tool `SizingTools.sizing_check_voltage_drop`, `sizing_check_short_circuit`.
- Test: unit `test_voltage_drop.py` 10, `test_short_circuit.py` 9, `test_sizing_runner.py` 9 passed (toàn unit 408 passed); fixture `sizing_fixture.py` thêm nguồn SP1 (1 pha, TN-C-S, Ik 6 kA) và bộ tham số §14.4. Integration/e2e: feature không khai báo, không chạy.

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- Feeder: giới hạn sụt áp = giới hạn nhỏ nhất của các mạch phía sau; `SUT_AP_PHAN_BO_TRUC_PCT` chỉ dùng để quyết định ưu tiên tăng feeder khi mạch nhánh fail (không phải giới hạn cứng).
- Chỉ biết `|Zs|` (Ik3 hoặc S/uk%) → Ik max coi Zs thuần kháng, Ik min thuần trở (thiên an toàn); `Zs_loop = 2·Zs`; nguồn 1 pha hiểu `ik3_ka` là dòng ngắn mạch pha–trung tính tại điểm đấu nối.
- R ngắn mạch lấy `r20_ohm_per_km` của catalog (không dùng `RHO_*_20` trực tiếp); ΔU quy đổi r20 bằng tỉ lệ `RHO_LAM_VIEC/RHO_20`.
- RA hệ TT: `nguon_cap.dien_tro_noi_dat_ra_ohm` trước, rồi tham số `DIEN_TRO_NOI_DAT_RA_OHM` (mã này chưa có trong bảng §14.4). Ngưỡng 50 V là hằng tiêu chuẩn trong code (như 1,45 của F024).
- TN: tuyến có RCD được coi đạt cắt tự động nếu Ik_min ≥ IΔn. TT: feeder không có RCD → `DISCONNECTION_NOT_ASSURED` + `add_rcd` (cần CB tổng/RCD ở 3.7 để xử lý).
- Runner không tự `change_curve`/`add_rcd` (để Agent/kỹ sư); `SizingLoopResult` là dataclass nội bộ engine, `SizingRunInput/Output` + `sizing_run` sẽ nối khi có 3.7/3.8.
- Tool 3.5/3.6 kiểm tra trên kết quả 3.4 mới của mọi tuyến (không qua vòng lặp).

### Việc còn lại / rủi ro
- Playbook chưa seed đường cong (`curve`), `i2t_a2s` của thiết bị → feeder MCB không có đường cong báo `PLAYBOOK_MISSING_DATA`, bền nhiệt luôn `None` + cảnh báo.
- Nguồn cấp thật cần `ik3_diem_dau_noi_ka` hoặc S/uk% hoặc R/X, nếu không 3.6 bị `blocked`.
- F026: 3.7/3.8 và ghép vào `run_sizing`; F027: `sizing_run`/`sizing_rerun` dùng `previous` để giữ trường khóa.

### File đã sửa
- Mới: `engines/sizing/{network,voltage_drop,short_circuit,runner}.py`, `tests/unit/engines/{test_voltage_drop,test_short_circuit,test_sizing_runner}.py`.
- Sửa: `contracts/sizing.py`, `engines/sizing/{cable,common,protection}.py`, `tools/phase3/sizing_tools.py`, `tests/unit/engines/sizing_fixture.py`, `docs/architecture.md` (§12.6), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- 53 unit test sizing ~2,9 s; vòng lặp fixture hội tụ trong 1–2 lượt.

## F024 — Sizing: lắp đặt, chọn In và tiết diện → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/sizing.py` (mới): contract §12.5 (`InstallationCondition`, `CableSpec`, `ProtectionSpec`, `OverloadCheck`, `VoltageDropCheck`, `ShortCircuitCheck`, `LineSizing`, `RcdSelection`, `PanelSelection`, `ContainmentSizing`, `SizingPayload`), `SizingWorkspace` và I/O tool 3.3/3.4.
- `engines/sizing/installation.py`: `assign_installation()` — phương pháp lắp theo `phuong_phap_lap_dat`, `k_temperature` theo nhiệt độ zone (`quy_tac_tuyen_day.nhiet_do_moi_truong_c`), `k_grouping` theo số route chồng hình học trong cùng containment; đoạn `k_total` nhỏ nhất là governing.
- `engines/sizing/protection.py` + `engines/sizing/cable.py`: `select_cable_protection()` theo §13.2 (In nhỏ nhất, Iz_yc = In/k_total, tiết diện nhỏ nhất đạt và ≥ min_phase, Iz = Iz_bảng·k_total, kiểm Ib ≤ In ≤ Iz, I2 ≤ 1,45·Iz, N/PE).
- `tools/phase3/sizing_tools.py`: `SizingTools.sizing_assign_installation`, `sizing_select_cable_protection` (bind workspace; bảng rỗng → `blocked` + `PLAYBOOK_MISSING_DATA`).
- Test: unit `tests/unit/engines/test_installation.py` 11 + `test_cable_selection.py` 14 passed (toàn unit 380 passed); fixture `tests/unit/engines/sizing_fixture.py`. Integration/e2e: feature không khai báo, không chạy.

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- **Contract mở rộng:** `InstallationCondition.insulation` (docs §12.5 đã cập nhật). Lý do: §12.6 yêu cầu tra `k_temperature` theo cách điện ở bước 3.3, trước khi chọn cáp. Chọn cách điện cho `k_total` nhỏ nhất trong các cách điện có cả ở bảng Iz và catalog cáp (thiên an toàn); 3.4 chỉ chọn cáp cùng cách điện.
- Tra hệ số nhiệt ở nhiệt độ ≥ gần nhất; nhóm mạch: `so_mach` nhỏ nhất ≥ n, nhiều `kieu_bo_tri` → hệ số nhỏ nhất; 1 mạch → 1,0 (không tra bảng). Nhiều phương pháp khớp → thứ tự A1…F.
- Thiết bị: RCBO cho nhóm `per_circuit_rcbo`, còn lại MCB rồi MCCB; 1 pha chấp nhận 1P/2P, 3 pha 3P/4P; catalog không ghi đường cong → coi là đường cong mặc định của `CircuitRule` (dữ liệu thật hiện chưa có cột `duong_cong`).
- Hằng số tiêu chuẩn trong code (theo §13.2, không lấy từ playbook): `1,45` (I2) và bảng PE (16/35 mm²) — `pe_section_mm2()`; dùng `pe_mm2` của catalog khi có. Cần quyết định có đưa vào `tham_so_thiet_ke` không.
- Tuyến không có route (ví dụ feeder từ điểm đấu nối nguồn) → `NO_ROUTE` **warning**, không có `LineSizing`.

### Việc còn lại / rủi ro
- Playbook project chính/test chưa seed `phuong_phap_lap_dat`, `kha_nang_mang_dong_cap`, `he_so_hieu_chinh_nhiet_do`, `he_so_nhom_mach`, `nhiet_do_moi_truong_c`, cột kỹ thuật của `danh_muc_day_cap` (đường kính, R20, k) → runtime thật sẽ `PLAYBOOK_MISSING_DATA`.
- Chưa có runner sizing/agent/API (3.5–3.9, `sizing_run`); chưa xử lý trường khóa của `LineSizing`.

### File đã sửa
- Mới: `contracts/sizing.py`, `engines/sizing/{__init__,common,installation,protection,cable}.py`, `tools/phase3/sizing_tools.py`, `tests/unit/engines/{sizing_fixture,test_installation,test_cable_selection}.py`.
- Sửa: `docs/architecture.md` (§12.5, §12.6), `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- 25 unit test sizing ~2,7 s.

## F023 — Stage routing: validate, draft, duyệt → `pass` — 2026-12-02

### Đã hoàn thành
- `engines/validation/routing.py` (mới): `validate_routing()` + `lock_conflicts()` — phủ tuyến (`NO_ROUTE`), liên tục 1 mm / trực giao / độ dài, vật cản + zone cấm (`ROUTE_THROUGH_FORBIDDEN_ZONE`), stops, containment, via_points, khóa. Mã mới `ROUTE_INVALID` (`data.check`).
- `engines/routing/router.py`: `CircuitRouter.path(stops, via)` + `route_circuits(fixed=...)` (stops cố định, via bắt vào nút gần nhất rồi chèn rẻ nhất); `route_feeders` trả `(routes, containments, issues)`.
- `engines/routing/containment_paths.py`: `plan_feeder_containments()` — trunking chung trong trục + ống riêng từng đoạn cho feeder (đóng gap F022: feeder chưa có `ContainmentRun`).
- `engines/routing/graph.py`: `RoutingGraph.obstacles`, `forbidden_zones` (không đổi revision).
- `tools/phase3/routing_drafts.py` (mới): `RoutingDraftService` — `routing_validate/save_draft/get_draft/modify_draft`, `modify(..., actor)`; `RoutingTools.graph()`.
- `agent/runtime_routing.py` (mới): `RoutingBackend/RoutingRunner/RoutingEditor`; prompt `agent/prompts/phase_routing.py`, `build_routing_prompt`; `api/app.py` cắm runner/editor routing; `review`/`agent/run` nhận `stage=routing`.
- `Orchestrator.approve(routing)`: chỉ ghi DB (không applier); tự chạy sizing **chỉ khi có runner sizing**.
- Test: unit `tests/unit/engines/test_routing_validation.py` 10 passed (toàn unit 355 passed); integration `tests/integration/phase3 tests/integration/agent --run-cloud` 19 passed; e2e 4 passed (mới `tests/e2e/test_routing_flow.py`).

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- **Contract mở rộng** (docs §8.5, §12.2, §12.4 đã cập nhật): `Route.via_points`, `RouteFeedersOutput.containments`, `ErrorCode.ROUTE_INVALID`.
- **Thay đổi kiểm chứng của F021:** `tests/unit/engines/test_risers.py` và `tests/integration/phase3/test_route_feeders.py` không còn khẳng định ống riêng feeder có id `conduit_containment_id(route_id)` (hàm đã bỏ); nay khẳng định mỗi đoạn ngoài trục thuộc một `ContainmentRun` conduit chỉ chứa feeder đó, trunking trục chứa đủ feeder. Lý do: §12.4 `routing_validate` yêu cầu mọi containment_id có run và run polyline phải liên tục/một tầng.
- `via_points`/`stops` chỉ hỗ trợ route mạch nhánh (MVP); feeder chỉ đổi `riser_id`. Via bắt vào nút gần nhất (ghi chú lệch vào `meta.notes`/`assumptions`).
- Sửa một mạch → đi lại **mọi** mạch với stops/via hiện có (tất định) để gom máng lại; route không đổi giữ meta cũ.
- `routing_graph_revision` do backend gán (đồ thị + trục đã chọn). Agent lưu lại payload làm mất trường khóa → `LOCK_CONFLICT` (phải dùng `routing_modify_draft`).
- Không có runner sizing (F024+) → duyệt routing vẫn thành công, sizing giữ `not_started` (log warning).

### Việc còn lại / rủi ro
- Playbook project chính/test vẫn chưa seed `quy_tac_tuyen_day` (F020) → runtime thật sẽ `PLAYBOOK_MISSING_DATA`; e2e dùng playbook giả `tests/support/routing_playbook.py`.
- Chưa có runner sizing; chưa có đối soát (reconcile) cho routing khi panels đổi.
- Lỗi tính lại khi sửa (NO_ROUTE sau khi đặt via) trả lỗi cho người gọi, không lưu bản nháp.

### File đã sửa
- Mới: `engines/validation/routing.py`, `tools/phase3/routing_drafts.py`, `agent/runtime_routing.py`, `tests/unit/engines/test_routing_validation.py`, `tests/integration/phase3/test_routing_stage.py`, `tests/e2e/test_routing_flow.py`, `tests/support/routing_playbook.py`.
- Sửa: `contracts/common.py`, `contracts/routing.py`, `engines/routing/{graph,router,containment_paths}.py`, `tools/phase3/routing_tools.py`, `agent/{orchestrator,context_builder}.py`, `agent/prompts/phase_routing.py`, `api/app.py`, `api/routes/{agent,review}.py`, `tests/unit/engines/test_risers.py`, `tests/integration/phase3/test_route_feeders.py`, `docs/architecture.md`, `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- e2e routing (SampleHouse, 2 mạch) ~24 s gồm Phase 0–2; integration `test_routing_stage` ~20 s (đọc `ctr.ifc` + dựng đồ thị chiếm phần lớn; tính lại khi sửa dùng `GraphCache`).

## F022 — Tuyến mạch nhánh và đường ống/máng → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/routing.py`: thêm `RouteCircuitsInput`, `RouteCircuitsOutput` (§12.4).
- `engines/routing/router.py`: `route_circuits()` / `CircuitRouter` — Dijkstra có trọng số giữa tủ và thiết bị, thứ tự stops NN + 2-opt, nhóm [công tắc, đèn nó điều khiển] cố định; ghép đường qua `path_segments()` (tách ra từ `FeederRouter.segments`, khóa gộp thêm chiều đi để đi xuống-lên rãnh tường thành hai đoạn); dự phòng `DU_PHONG_DAU_TU_M + n_stops × DU_PHONG_DAU_THIET_BI_M + L × DU_PHONG_CHIEU_DAI_PCT/100`.
- `engines/routing/containment_paths.py` (mới): `plan_containments()` — conduit riêng mỗi mạch (cắt theo `install`), cạnh `ceiling`/`shaft` có ≥ `SO_MACH_TOI_THIEU_DUNG_MANG` mạch → máng chung, cắt polyline tại nút rẽ/đổi zone/đổi tập route.
- `tools/phase3/routing_tools.py`: `RoutingTools.routing_route_circuits` (nhận thêm `circuits`, `routes` của draft).
- Test: unit `tests/unit/engines/test_route_circuits.py` 10 passed; integration `tests/integration/phase3/test_route_circuits.py --run-cloud` 3 passed (~45 s), `test_route_feeders.py` chạy lại 3 passed; `tests/e2e` 3 passed; `check.sh` (345 unit) và `check-architecture.sh` đạt.

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- **Quy ước zone → máng/ống:** `ceiling` → `tray`/`above_ceiling`, `shaft` → `trunking`/`in_shaft`; ống riêng: `wall_chase`/`wall_horizontal`/`panel_entry` → `embedded_wall`, `device_entry` → `above_ceiling`, `floor_screed` → `embedded_floor`. §12.4 chỉ nói "tray/trunking" và "install theo zone".
- **ContainmentRun là polyline** nên máng nhánh cây được cắt thành nhiều run; ống riêng của một mạch cũng là nhiều run (mỗi đoạn liên tục cùng `install`), id `uuid5(conduit:<route_id>:<k>)`. Feeder (F021) giữ `conduit_containment_id(route_id)` và vẫn chưa sinh `ContainmentRun`.
- **Ngưỡng gom máng** chỉ đếm các mạch trong cùng một lần gọi (gọi với `circuit_ids` con sẽ không gom máng với mạch ngoài tập).
- Đèn do nhiều công tắc điều khiển: gán vào công tắc có `device_id` nhỏ nhất. "Mạch chưa khóa" = route draft của mạch không có `meta.locked_fields`; mạch `spare` hoặc không có thiết bị bị bỏ qua khi `circuit_ids=None`.
- Mạch có bất kỳ thiết bị không nối được → cả mạch `NO_ROUTE` (error), không trả route một phần.

### Việc còn lại / rủi ro
- `ctr.ifc`: dầm/cột chia lưới bếp thành nhiều thành phần liên thông; integration test chỉ đặt thiết bị ở điểm có đường tới tủ (dò trong test).
- Chưa nối `RoutingTools` vào runtime Agent của stage routing; chưa có `routing_validate`/`routing_save_draft` (feature sau).
- Playbook vẫn chưa seed `quy_tac_tuyen_day` (xem F020).

### File đã sửa
- Mới: `engines/routing/containment_paths.py`, `tests/unit/engines/test_route_circuits.py`, `tests/integration/phase3/test_route_circuits.py`.
- Sửa: `contracts/routing.py`, `engines/routing/router.py`, `tools/phase3/routing_tools.py`, `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- Unit 10 test ~1,2 s. Integration: đọc `ctr.ifc` + dựng đồ thị chiếm phần lớn; Dijkstra dừng sớm theo đích nên đi tuyến 6 mạch không đáng kể; gọi lại dùng `GraphCache` (1 đồ thị).

## F021 — Trục đứng và tuyến feeder → `pass` — 2026-12-02

### Đã hoàn thành
- `contracts/routing.py`: thêm contract tool §12.4 `ListRiserInput`, `ListRiserOutput`, `RouteFeedersInput`, `RouteFeedersOutput`.
- `engines/routing/risers.py`: `list_riser_candidates()` — ứng viên `shaft_space` / `stair_wall` / `wall_chase` (tường trong chồng thẳng hàng), qua ≥ 2 tầng liên tiếp; điểm = Manhattan XY tới các tủ + chiều cao trục × hệ số vùng (`quy_tac_tuyen_day`); id uuid5 tất định.
- `engines/routing/router.py`: `route_feeders()` / `FeederRouter` — A* tủ trên → chân trục → dọc trục → tủ dưới; đoạn trong trục chung `riser_containment_id(riser_id)`; `NO_ROUTE` theo từng feeder; dự phòng chiều dài từ `DU_PHONG_DAU_TU_M`, `DU_PHONG_CHIEU_DAI_PCT`.
- `tools/phase3/routing_tools.py`: `RoutingTools.routing_list_riser_candidates`, `routing_route_feeders` (ToolResult; `blocked` khi thiếu playbook).
- Test: unit `tests/unit/engines/test_risers.py` 9 passed; integration `tests/integration/phase3/test_route_feeders.py --run-cloud` 3 passed (~45 s); `tests/e2e` 3 passed; `check.sh` (335 unit passed) và `check-architecture.sh` đạt.

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- **Feeder cùng tầng** đi thẳng, không qua trục (`riser_id=None`); §12.4 chỉ mô tả feeder khác tầng.
- **Dự phòng feeder** = `2 × DU_PHONG_DAU_TU_M + L × DU_PHONG_CHIEU_DAI_PCT/100` (hai đầu đều là tủ); §12.4 chỉ cho công thức của mạch nhánh.
- **ContainmentRun trong trục:** `RouteFeedersOutput` theo §12.4 chỉ có `routes`, `issues` nên tool **không** trả `ContainmentRun`; chỉ gán `containment_id` chung (trục) và `conduit` riêng mỗi route. Việc tạo đối tượng `ContainmentRun` (chọn `tray`/`trunking`) để cho F022 `containment_paths` — tài liệu chưa nói rõ bước nào tạo, cần xác nhận.
- **Điểm trục cạnh tường** đặt lệch `thickness/2 + CACH_TUONG_M` khỏi tim tường vào phía có phòng trên nhiều tầng hơn (để nút trục nằm trong lưới §12.3). Phạt quy tắc = chiều cao trục × `he_so_chi_phi` của vùng `shaft`/`wall_chase`; ứng viên không đi qua mọi tầng có tủ xếp sau.
- Nhãn loại phòng `hop_ky_thuat`/`cau_thang` định nghĩa lại trong engine (engines không được import `ifc_engine`).
- `routing_route_feeders` tính lại danh sách ứng viên để tìm `riser_id` (tất định); `riser_id`/`feeder_id` lạ → `ValueError` → `INVALID_TOOL_CALL`.

### Việc còn lại / rủi ro
- Fixture IFC không có hộp kỹ thuật/cầu thang/tường đọc được qua nhiều tầng → trên `ctr.ifc` danh sách ứng viên rỗng; integration test đặt trục **trong ngữ cảnh test** (monkeypatch `RoutingTools._candidates`). Cần fixture nhà phố nhiều tầng có hộp kỹ thuật để kiểm chứng ứng viên trên IFC thật.
- `ctr.ifc`: dầm/cột chặn phần lớn cạnh `panel_entry` dọc tường tầng 1 (chỉ một số vị trí tủ nối được) — ảnh hưởng tới gợi ý vị trí tủ thật; cần xem lại khi có dữ liệu.
- Playbook vẫn chưa seed `quy_tac_tuyen_day` (xem mục F020). Chưa nối `RoutingTools` vào runtime Agent của stage routing (làm cùng các tool routing còn lại).

### File đã sửa
- Mới: `engines/routing/risers.py`, `engines/routing/router.py`, `tools/phase3/routing_tools.py`, `tests/unit/engines/test_risers.py`, `tests/integration/phase3/test_route_feeders.py`.
- Sửa: `contracts/routing.py`, `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- Unit test_risers 9 test ~3,5 s. Integration: đọc `ctr.ifc` + dựng đồ thị chiếm phần lớn; đi tuyến 2 feeder không đáng kể; gọi lại cùng revision dùng `GraphCache` (1 đồ thị).

## F020 — Đồ thị đi tuyến → `pass` — 2026-12-01

### Đã hoàn thành
- `contracts/routing.py`: contract §12.2 (`SegmentZone`, `RouteSegment`, `Route`, `RiserCandidate`, `ContainmentRun`, `RoutingPayload`).
- `engines/routing/graph.py`: `build_routing_graph()` (engine thuần, shapely + networkx), `routing_graph_revision()`, `GraphCache`, `parse_routing_rules()`; tham số `KHOANG_HO_TRAN_M`, `CACH_DAY_SAN_M`, `BUOC_LUOI_TUYEN_M`, `CACH_TUONG_M`, `KHOANG_CACH_VAT_CAN_M` và hệ số `quy_tac_tuyen_day` lấy từ playbook; thiếu → `PlaybookBlocked`.
- `tools/phase3/routing_graph.py`: `routing_model()` (đọc `BuildingReader`, dầm/cột qua `search`) và `build_graph()` (dùng `PlaybookSnapshot`).
- Test: `tests/unit/engines/test_routing_graph.py` 11 passed; `tests/integration/phase3/test_graph_on_fixture.py --run-cloud` 3 passed (42 s). `check.sh` (326 unit passed) và `check-architecture.sh` đạt.
- Dependency mới: `networkx>=3,<4` (`uv add`), đúng §2 (engines được dùng networkx).

### Quyết định (cần kỹ sư/tài liệu xác nhận)
- **Mặt phẳng đi ngang một z mỗi tầng:** có trần → `max(trần + KHOANG_HO_TRAN_M)` của các phòng; không phòng nào có trần → `min(đáy sàn trên − CACH_DAY_SAN_M)`; không có cả hai → `elevation + height − CACH_DAY_SAN_M`, nếu cũng không có thì bỏ tầng + `GEOMETRY_MISSING`(storey). §12.3 không nói cách gộp nhiều trần khác cao độ.
- **Xuyên tường:** chỉ phía trên cửa đi nếu tường có cửa; tường không cửa → một điểm giữa đoạn tường chung. Tường xiên không tạo cạnh (issue info). "Nhóm tường cấm (playbook)" chưa có bảng trong schema → chỉ áp `is_external=True` và loại phòng `space:<loại>` có `cho_phep=false`.
- **Hệ số loại phòng** không có dòng `space:<loại>` → 1 (không đổi trọng số); cạnh xuyên tường lấy hệ số lớn hơn của hai phòng.
- **`routing_graph_revision`** gồm thêm danh sách `RiserCandidate` (ngoài model_revision, layer hashes, tham số, quy tắc vùng) để cache không trả nhầm đồ thị khi đổi trục.
- Cửa/cửa sổ (bbox) cũng là vật cản (§12.3 mục 4 "lỗ mở"); thiết bị/tủ mất mọi cạnh nối → issue `NO_ROUTE` warning.

### Việc còn lại / rủi ro
- Playbook (project test, có lẽ cả project chính) **chưa seed `quy_tac_tuyen_day`** → dựng đồ thị với playbook thật bị chặn `PLAYBOOK_MISSING_DATA` (routing_rule/he_so_chi_phi). Cần seed hệ số vùng trước F021+.
- `ctr.ifc`: `BuildingReader.space_geometry` không tìm thấy tường của phòng → không có cạnh xuyên tường; các phòng mỗi tầng rời nhau. Cần xem lại `wall_contacts` với mô hình này.
- Chưa chạy lại toàn bộ `tests/integration --run-cloud` (thay đổi chỉ thêm file mới + dependency); không có e2e cho F020.

### File đã sửa
- Mới: `contracts/routing.py`, `engines/routing/__init__.py`, `engines/routing/graph.py`, `tools/phase3/__init__.py`, `tools/phase3/routing_graph.py`, `tests/unit/engines/test_routing_graph.py`, `tests/integration/phase3/__init__.py`, `tests/integration/phase3/test_graph_on_fixture.py`.
- Sửa: `pyproject.toml`, `uv.lock`, `feature_list.json`, `session-handoff.md`.

### Hiệu năng
- Dựng đồ thị (sau khi đọc IFC): Ifc4_SampleHouse ~0,03 s (1 090 nút, 2 068 cạnh); ctr.ifc ~0,07 s (1 747 nút, 3 158 cạnh). Đọc IFC chiếm phần lớn (2,3 s / 5,1 s).

## Sprint 3 — Integration cloud: F016, F017, F018 → `pass` — 2026-12-01

### Đã hoàn thành
- Chạy trên Supabase project test (`.env.test`): `tests/integration/phase2/test_sld_artifact.py`, `tests/integration/phase2/test_panel_apply.py`, `tests/integration/agent/test_reopen_reconcile.py` với `--run-cloud` → 4 passed; toàn bộ `uv run pytest tests/integration --run-cloud` → 61 passed (10 phút 05 giây). Thay đổi `stamp` (fingerprint §5.3) của F018 không làm hỏng test cloud.
- `feature_list.json`: F016, F017, F018 `status: pass` kèm evidence (validator đạt, 19 pass). `check.sh` và `check-architecture.sh` đạt.

### Việc còn lại
- Như mục F018 bên dưới: vị trí tủ khi tâm tải đổi chỉ cảnh báo; đối soát routing/sizing chưa có.

### File đã sửa
- `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F018 Rollback và chạy lại một phần (`in_progress`) — 2026-12-01

### Đã hoàn thành
- Contract `contracts/reconcile.py` (`ChangeSet`, `ReconcileEntity`, `ReconcileReport`).
- Engine `engines/reconcile/`: `fingerprint.py` (đầu vào phụ thuộc §5.3 cho circuit/feeder/rcd_group/panel.location, `plan_fingerprints`), `changeset.py` (`device_changeset`), `merge.py` (`classify` dùng chung, `reconcile_panels`: giữ thực thể không đổi, tính lại phần bị ảnh hưởng, `LOCK_CONFLICT` mức error, device mới → `unassigned`, mạch/nhóm RCD rỗng → xóa kèm lý do).
- `tools/phase2/panel_drafts.py`: `stamp` dùng fingerprint §5.3; `save_reconciled` (created_by=system, ghim tạm thực thể unchanged khi cân pha/gom RCD, gộp issue đối soát vào validation, lý do trong `diff.removed`).
- `agent/runtime_panels.py`: `PanelsRunner.reconcile`; Agent chỉ chạy (toolset đối soát, không `panel_save_draft`) khi còn thiết bị chưa gán.
- `agent/orchestrator.py`: `_auto_reconcile` sau `approve` (stage kế tiếp đang STALE + có runner); `run_stage` trả thêm `data` (báo cáo đối soát).
- API: `POST /projects/{id}/review/reopen?stage=` (`from_version`, `reason`); `POST /projects/{id}/agent/run` nhận `reconcile`.
- Docs: `docs/architecture.md` §5.6 "Hiện thực (F018)".

### Kiểm chứng
- `check.sh` đạt (315 unit), `check-architecture.sh` đạt (0 vi phạm mới).
- `uv run pytest tests/e2e`: 3 passed (gồm `tests/e2e/test_rollback_flow.py`).
- `uv run pytest tests/integration` (không `--run-cloud`): 7 passed, 54 skipped (cloud) — gồm `tests/integration/agent/test_reopen_reconcile.py` (2 test, fake store).

### Quyết định (kèm lý do)
- **Đổi test** `tests/unit/agent/test_pipeline_transitions.py::test_reconcile_positive_after_upstream_reapproved`: trước đây khẳng định panels vẫn `stale` sau khi duyệt lại devices rồi gọi `reconcile` thủ công; §5.4 (sequence diagram) quy định Orchestrator tự gọi `reconcile(panels)` sau `approve(devices)` → test nay khẳng định panels `stale` sau reopen và `in_review` (runner gọi với `reconcile=True`) sau khi duyệt lại. Không nới ngưỡng nào.
- Fingerprint cũ (hash thực thể) không tương thích → `classify` chấp nhận thêm so sánh với fingerprint tính trên context cũ đã ghim (tương thích revision trước F018).
- Vị trí tủ khi tâm tải đổi: chỉ cảnh báo (`STALE_SOURCE` warning), không tự tính lại vị trí (cần hình học tầng; để kỹ sư/Agent xử lý).
- Integration test F018 dùng fake store (AGENTS §4 cho phép) để không chạm cloud theo yêu cầu người dùng.

### Việc còn lại / rủi ro
- Chưa chạy `tests/integration --run-cloud`; `stamp` đổi cách tính fingerprint ảnh hưởng `tests/integration/phase2/test_panel_apply.py` → chạy khi được phép rồi đặt F016/F017/F018 `pass`.
- Đối soát routing/sizing (lan truyền điện học §5.4 bước 6) chưa có — chỉ có khung `classify`; làm ở feature routing/sizing.
- `stage_reopen` chỉ đánh dấu stale stage đã từng duyệt (routing/sizing chưa duyệt giữ nguyên).

### File đã sửa
- Mới: `contracts/reconcile.py`, `engines/reconcile/__init__.py`, `engines/reconcile/fingerprint.py`, `engines/reconcile/changeset.py`, `engines/reconcile/merge.py`, `tests/unit/engines/test_fingerprint.py`, `tests/unit/engines/test_reconcile.py`, `tests/integration/agent/test_reopen_reconcile.py`, `tests/e2e/test_rollback_flow.py`.
- Sửa: `tools/phase2/panel_drafts.py`, `agent/runtime_panels.py`, `agent/orchestrator.py`, `api/routes/agent.py`, `api/routes/review.py`, `tests/unit/agent/test_pipeline_transitions.py`, `docs/architecture.md` (§5.6), `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F017 Phase 2 end-to-end (`in_progress`) — 2026-12-01

### Đã hoàn thành
- Context §11.2: `tools/phase2/panel_context.py::build_panel_design_context()` + ghim qua RPC `context_register` (`ContextStore.get` mới theo `context_id`).
- `agent/runtime_panels.py`: `PanelBackend`, `PanelsRunner`, `PanelsEditor`, `PanelsApplier`; đăng ký trong `api/app.py` (runners/editors/appliers `Stage.PANELS`). Prompt `agent/prompts/phase_panels.py`, `context_builder.build_panel_prompt()`.
- `panel_apply` (`tools/phase2/panel_apply.py`) + `ifc_engine/writers/panels.py::write_panels()`; `ifc_engine/layers.py::build_layer` hỗ trợ `Stage.PANELS`. Working model = base + layer_devices + layer_panels.
- API: `POST /projects/{id}/agent/run` nhận `stage`; review routes nhận `?stage=panels` (tạm, F030 làm API stage đầy đủ).
- Test: `tests/e2e/test_phase2_flow.py` (fake Supabase, LLM kịch bản), unit `tests/unit/tools/test_panel_context.py`, `tests/unit/ifc_engine/test_layers_panels.py`; viết `tests/integration/phase2/test_panel_apply.py` (cloud, playbook test qua `StaticPlaybook`) — **chưa chạy**. Playbook Phase 2 giả cho test: `tests/support/panel_playbook.py`.

### Kiểm chứng
- `uv run pytest tests/e2e`: 2 passed (phase1 + phase2). `check.sh` đạt (302 unit passed), `check-architecture.sh` đạt (0 vi phạm mới).

### Quyết định (kèm lý do)
- Người dùng yêu cầu không chạy integration test → F017 giữ `in_progress` (DoD cần mức 2; F016 cũng còn `in_progress`).
- `circuit_group` suy từ lớp đầu cuối duy nhất của lớp phụ tải khi thiết bị không có `terminal_class_id` (không đoán khi có nhiều) — ghi ở §11.4 "Hiện thực (F017)".
- Không thêm route `/stages/{stage}/...` (thuộc F030); chỉ thêm tham số `stage` vào route cũ.

### Việc còn lại / rủi ro
- Chạy `uv run pytest tests/integration/phase2/test_sld_artifact.py tests/integration/phase2/test_panel_apply.py --run-cloud`; đạt thì đặt F016, F017 `pass` kèm evidence.
- `api/routes/panels.py` (code Phase 2 cũ: `tools.panel_contracts`, `database.panel_store`) vẫn còn, chỉ mount khi có `panel_service_factory`; dọn ở F032.
- `GET /projects/{id}/ifc` lấy working model mới nhất theo `created_at` → sau khi duyệt panels trả model có tủ.

### File đã sửa
- Mới: `agent/runtime_panels.py`, `tools/phase2/panel_context.py`, `tools/phase2/panel_apply.py`, `ifc_engine/writers/panels.py`, `tests/support/panel_playbook.py`, `tests/e2e/test_phase2_flow.py`, `tests/integration/phase2/test_panel_apply.py`, `tests/unit/tools/test_panel_context.py`, `tests/unit/ifc_engine/test_layers_panels.py`. Sửa: `agent/prompts/phase_panels.py`, `agent/context_builder.py`, `api/app.py`, `api/routes/agent.py`, `api/routes/review.py`, `database/context_store.py`, `ifc_engine/layers.py`, `docs/architecture.md` (§11.4), `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F016 SLD sơ bộ (`in_progress`) — 2026-12-01

### Đã hoàn thành
- `sld/renderer.py`: `render_preliminary_sld()` sinh SVG A3 ngang tất định — trang cây tủ (nguồn → tủ tổng → tủ tầng, nhãn feeder Ptt/Ib/pha) + mỗi tủ một trang (thanh cái, mạch dọc, bảng số/tên/pha/Pb/Ptt/Ib, nhóm RCD là thanh cái phụ trong khung nét đứt, chú thích `PLAYBOOK_UNVERIFIED`). Chia trang theo `MAX_CIRCUITS_PER_PAGE` (16), nhóm RCD không bị cắt nếu vừa một trang.
- `contracts/sld.py`: `RenderSldInput`, `RenderSldOutput` (§11.4) + `SldPage` (bổ sung, ghi ở §11.4).
- `tools/phase2/panel_sld.py`: `PanelSldRenderer` (callable `render_sld` cho `PanelDraftService`, tool system `panel_render_sld`): Storage bucket `artifacts` theo đường dẫn §4.4, `project_files` `sld_svg`, `artifacts` `sld_preliminary` qua RPC `artifact_set`; idempotent; lỗi → artifact `failed`.
- Viết `tests/integration/phase2/test_sld_artifact.py` (marker `cloud`) — **chưa chạy**.

### Kiểm chứng
- `uv run pytest tests/unit/sld tests/unit/tools/test_panel_sld.py`: 13 passed. `check.sh` (297 unit passed), `check-architecture.sh`, `validate_feature_list.py` đạt.

### Quyết định (kèm lý do)
- Người dùng yêu cầu không chạy integration test trong phiên này → F016 giữ `in_progress` (DoD cần mức 2).
- `stage="sizing"` trả `INVALID_TOOL_CALL` — SLD hoàn chỉnh thuộc Phase 3.
- Hằng số bố cục (mm) để trong renderer: là kích thước bản vẽ, không phải giá trị kỹ thuật điện.

### Việc còn lại / rủi ro
- Chạy `uv run pytest tests/integration/phase2/test_sld_artifact.py --run-cloud`; đạt thì đặt F016 `pass` kèm evidence.
- Nối `PanelSldRenderer` vào `PanelDraftService` ở nơi dựng toolset/API (chưa có wiring `TOOLSETS[panels]`), endpoint `POST /projects/{id}/artifacts/{artifact_id}/retry`.
- Đổi renderer làm SVG khác byte cho cùng revision → upload `upsert=false` báo `VERSION_CONFLICT` (artifact `failed` qua `PanelDraftService`).

### File đã sửa
- Mới: `contracts/sld.py`, `sld/__init__.py`, `sld/renderer.py`, `tools/phase2/panel_sld.py`, `tests/unit/sld/__init__.py`, `tests/unit/sld/test_renderer.py`, `tests/unit/tools/test_panel_sld.py`, `tests/integration/phase2/test_sld_artifact.py`. Sửa: `docs/architecture.md` (§11.4), `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F014 integration → F014, F015 `pass` — 2026-12-01

### Đã hoàn thành
- Viết `tests/integration/phase2/test_location_on_fixture.py` (marker `cloud`): playbook thật của project test + `Ifc4_SampleHouse.ifc`. **F014 → `pass`, F015 → `pass`** (F015 chờ phụ thuộc F014).

### Kiểm chứng
- `uv run pytest tests/integration/phase2 --run-cloud`: **4 passed** (~43 s): 3 test F014 + 1 test F015. Chỉ chạy thư mục phase2.
- `check.sh`, `check-architecture.sh`, `validate_feature_list.py` đạt.

### Quyết định (kèm lý do)
- Playbook test chưa seed `BUOC_QUET_VI_TRI_TU_M`, `LOP_TRAT_TOI_THIEU_M` và `quy_tac_vi_tri_tu` → test kiểm `PLAYBOOK_MISSING_DATA` với playbook thật, rồi bổ sung giá trị **chỉ trong ngữ cảnh test** (không ghi vào playbook) để kiểm AC.
- IFC mẫu đặt tên phòng tiếng Anh, playbook nhận diện theo từ khóa tiếng Việt → `space_type=None`; test thêm `ObjectRule` nhận diện phòng (chỉ trong test).

### Việc còn lại / rủi ro
- Seed tham số/quy tắc vị trí tủ vào playbook (dữ liệu kỹ sư duyệt) — chưa có thì tool thật trả `blocked`.
- Nối `panel_suggest_location` và `PanelDraftService` vào `TOOLSETS[panels]`/API.

### File đã sửa
- Mới: `tests/integration/phase2/test_location_on_fixture.py`. Sửa: `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F015 integration test — 2026-12-01

### Đã hoàn thành
- Viết `tests/integration/phase2/test_panel_drafts.py` (marker `cloud`): RPC `design_save_revision` thật, hình học `Ifc4_SampleHouse.ifc`. F015 **vẫn `in_progress`**: `validate_feature_list.py` từ chối `pass` khi phụ thuộc F014 chưa `pass` (không đổi quy tắc kiểm chứng).

### Kiểm chứng
- `uv run pytest tests/integration/phase2/test_panel_drafts.py --run-cloud`: **1 passed** (~14 s). Chỉ chạy test của feature (theo yêu cầu người dùng), không chạy toàn bộ integration.
- F015 không có e2e trong `verification.e2e`.

### Việc còn lại / rủi ro
- Như mục F015 bên dưới (nối `TOOLSETS[panels]`/API, SLD F016, `origin` khi chỉ tính lại); integration F014 (`tests/integration/phase2/test_location_on_fixture.py`) vẫn chưa viết — xong F014 thì chuyển F014 rồi F015 sang `pass`.

### File đã sửa
- Mới: `tests/integration/phase2/{__init__,test_panel_drafts}.py`. Sửa: `feature_list.json`, `session-handoff.md`.

## Sprint 3 — F015 Validate, draft, sửa Phase 2 — 2026-12-01

### Đã hoàn thành
- **F015 `in_progress`** (code + unit đạt, chưa có integration): contract `PanelPlanPayload` (§11.3), mã `PANEL_PLAN_INVALID`;
  engine `validate_panel_plan()` (`engines/validation/panels.py`, 8 nhóm theo bảng §11.4), `verify_location()` (`engines/location/panel_location.py`);
  service `PanelDraftService` (`tools/phase2/panel_drafts.py`): `panel_validate`, `panel_save_draft`, `panel_get_draft`, `panel_modify_draft`, `modify(actor="engineer")`.

### Kiểm chứng
- `tests/unit/engines/test_panel_validation.py` **15 passed** (mỗi nhóm kiểm tra có test); `tests/unit/tools/test_panel_drafts.py` **6 passed** (fake `RevisionStore`).
- `check.sh` đạt (**284 unit passed**); `check-architecture.sh` đạt (baseline 1 dòng, 0 mới); `validate_feature_list.py` đạt.
- **Chưa viết/chạy** `tests/integration/phase2/test_panel_drafts.py` (người dùng yêu cầu không chạy integration) → giữ `in_progress`.

### Quyết định (kèm lý do)
- Thêm mã `PANEL_PLAN_INVALID` + `data.check` (§8.5): bảng §11.4 có nhóm Topology/RCD/Dòng nhưng §8.5 không có mã tương ứng; theo mẫu `PLACEMENT_INVALID`.
- Thiết bị thuộc > 1 mạch dùng `DEVICE_UNASSIGNED` (`check=multiple_circuits`) vì bảng §11.4 gắn nhóm "Gán thiết bị" với mã này.
- `panel_save_draft` chỉ tính lại 2.5 (đúng §11.4); `modify` tính lại 2.5–2.7 cho tủ bị ảnh hưởng: 2.6 mở rộng tới tủ cấp trên (tải feeder đổi), mạch ngoài phạm vi khóa tạm `phases`; 2.7 chỉ tủ có thay đổi, giữ nhóm RCD có khóa.
- Agent lưu/sửa trường khóa → raise `LOCK_CONFLICT` (như Phase 1); `panel_validate` chỉ báo issue.
- `move_to` circuit → `panel_id` đặt `number` = max + 1 của tủ đích và gỡ khỏi nhóm RCD cũ.
- Chi tiết ở §11.4 đoạn "Hiện thực F015".

### Việc còn lại / rủi ro
- Viết + chạy integration F015 (và F014) rồi chuyển `pass`.
- Chưa nối `PanelDraftService` vào `TOOLSETS[panels]`/API; code cũ `tools/panel_validation.py` vẫn còn.
- SLD (F016) chưa có: `render_sld` là callable tiêm vào.
- Thực thể chỉ đổi do tính lại (Ib…) nhận `origin` của actor sửa — có thể cần `origin="rule"` riêng.

### File đã sửa
- Mới: `engines/validation/panels.py`, `tools/phase2/panel_drafts.py`, `tests/unit/engines/test_panel_validation.py`, `tests/unit/tools/test_panel_drafts.py`.
- Sửa: `contracts/panels.py`, `contracts/common.py`, `engines/location/panel_location.py`, `docs/architecture.md` (§8.5, §11.4), `feature_list.json`, `session-handoff.md`.

### Benchmark
- 21 test F015 ~3 s.

## Sprint 3 — F014 Vị trí tủ (`panel_suggest_location`) — 2026-12-01

### Đã hoàn thành
- **F014 `in_progress`** (code + unit đạt, chưa có integration): contract `SuggestLocationInput` (bổ sung `mounting`), `LocationCandidate`,
  `SuggestLocationOutput` (`contracts/panels.py`); engine thuần `engines/location/panel_location.py` (`suggest_location`, `StoreyGeometry`);
  tool `PanelLocationTools.panel_suggest_location` + `storey_geometry()` (`tools/phase2/panel_location.py`).

### Kiểm chứng
- `uv run pytest tests/unit/engines/test_panel_location.py`: **12 passed** (AC1 phòng cấm, AC2 tường mỏng hơn chiều sâu + lớp trát, cửa/vùng mở cánh/thiết bị, tất định, thiếu tham số, tool trên `Ifc4_SampleHouse`).
- `check.sh` đạt (**263 unit passed**); `check-architecture.sh` đạt (baseline 1 dòng); `validate_feature_list.py` đạt.
- **Chưa viết/chạy** `tests/integration/phase2/test_location_on_fixture.py` (người dùng yêu cầu không chạy integration) → giữ `in_progress`.

### Quyết định (kèm lý do)
- `mounting` thêm vào input: §11.4 không có nhưng cần để biết có kiểm độ dày tường hay không.
- Phòng không có `PanelLocationRule` → được phép (playbook chưa seed `quy_tac_vi_tri_tu`; kỹ sư nhập), ghi `assumptions`.
- "Cạnh tường quá gần góc" → chỉ yêu cầu tủ nằm trọn trong cạnh phòng, vì playbook chưa có tham số khoảng cách góc (không hard-code).
- Vùng mở cánh xấp xỉ bằng đĩa bán kính = bề rộng cửa; `access` = khoảng cách tới cửa đi gần nhất. Trọng số các thành phần score = 1 (chưa có tham số).
- Chi tiết ở §11.4 đoạn "Hiện thực F014".

### Việc còn lại / rủi ro
- Viết + chạy integration test F014 rồi chuyển `pass`.
- Chưa nối `panel_suggest_location` vào `TOOLSETS[panels]`; code cũ `tools/panel_suggest_location.py` vẫn còn.
- Hướng `yaw_deg` (pháp tuyến vào phòng) chưa được writer tủ (F-sau) kiểm chứng.

### File đã sửa
- Mới: `engines/location/{__init__,panel_location}.py`, `tools/phase2/panel_location.py`, `tests/unit/engines/test_panel_location.py`.
- Sửa: `contracts/panels.py`, `docs/architecture.md` (§11.4), `feature_list.json`, `session-handoff.md`.

### Benchmark
- 12 test F014 ~3,5 s (phần lớn là đọc `Ifc4_SampleHouse.ifc`).

## Sprint 3 — F013 Phân mạch, dòng thiết kế, cân pha, nhóm RCD — 2026-12-01

### Đã hoàn thành
- **F013 `pass`**: contract `Circuit`, `RcdGroup`, `PhaseLoad`, `ProposeCircuitsInput/Output`, `CalcCurrents*`, `BalancePhases*`, `GroupRcd*`
  (`contracts/panels.py`); engine `engines/circuits/proposer.py` (`propose_circuits`), `currents.py` (`calc_currents`, `feeder_loads`),
  `phase_balance.py` (`balance_phases`), `rcd_groups.py` (`group_rcd`), `common.py` (tham số, id UUID5, `PlaybookBlocked`);
  tool `PanelCircuitTools` (`tools/phase2/circuits.py`): `panel_propose_circuits`, `panel_calc_currents`, `panel_balance_phases`, `panel_group_rcd`.

### Kiểm chứng
- `uv run pytest tests/unit/engines/test_circuits.py tests/unit/engines/test_phase_balance.py tests/unit/engines/test_rcd_groups.py`: **22 passed**.
- `check.sh`: đạt (**251 unit passed**) — chỉ khi có `tests/fixtures/Ifc4_SampleHouse.ifc`; fixture này đã bị xóa trong commit `3186c28`
  ("add ctr.ifc"), nên đã tạm khôi phục từ `3186c28^` để chạy rồi xóa lại. Thiếu fixture → 7 failed + 17 errors (đều `FileNotFoundError`).
- `check-architecture.sh` đạt (baseline 1 dòng). `validate_feature_list.py` đạt. **Không chạy** integration/e2e (theo chỉ dẫn người dùng; F013 không khai báo).

### Quyết định (kèm lý do)
- `ProposeCircuitsInput.circuit_group_to_panel` (mới, mặc định rỗng): khắc phục hạn chế F012 — `storey_to_panel` không gán được thiết bị cho tủ `sub`.
- Thiết bị 3 pha luôn thành mạch riêng; trên tủ 1 pha → `DEVICE_UNASSIGNED`. Thiếu `CircuitRule` → unassigned + `PLAYBOOK_MISSING_DATA`.
- `kđt`: feeder vào tủ `main` dùng `HE_SO_DONG_THOI_TU_TONG`, tủ `storey`/`sub` dùng `_TU_TANG`. Hai tham số này **không seed** (kỹ sư nhập) → với
  playbook hiện tại feeder luôn `p_demand_w=None` + `partial`.
- RCD: `priority` lớn hơn thắng (theo comment cột `uu_tien`); `khuyen_nghi` chỉ ghi `assumptions` (không có mã issue phù hợp trong §8.5).
- Chi tiết ở §11.4 đoạn "Hiện thực F013".

### Việc còn lại / rủi ro
- `tests/fixtures/Ifc4_SampleHouse.ifc` bị xóa ở HEAD → `check.sh` lỗi 24 test nếu không khôi phục. Người dùng cần quyết định (khôi phục hoặc đổi fixture).
- Chưa nối `panel_*` vào `TOOLSETS[panels]`, chưa có orchestrator dựng `PanelDesignContext`; code cũ `tools/panel_*.py` vẫn còn.
- Cân pha với tủ con 1 pha chỉ đổi `feeder.phases`, không đổi `panel.phases` của tủ con (F012 hiện luôn tạo tủ theo số pha nguồn nên chưa phát sinh).
- Lock: chỉ hỗ trợ `phases`, `demand_factor` (mạch), `simultaneity_factor` (feeder); `rcd_group_id` khóa chưa được giữ.

### File đã sửa
- Mới: `engines/circuits/{__init__,common,proposer,currents,phase_balance,rcd_groups}.py`, `tools/phase2/circuits.py`,
  `tests/unit/engines/{test_circuits,test_phase_balance,test_rcd_groups}.py`.
- Sửa: `contracts/panels.py`, `tests/unit/engines/panel_context.py`, `docs/architecture.md` (§11.4), `feature_list.json`, `session-handoff.md`.

### Benchmark
- 22 test engine F013 ~0,4 s.

## Sprint 3 — F012 Tổng hợp tải và cây cấp điện — 2026-12-01

### Đã hoàn thành
- **F012 `pass`**: contract `contracts/panels.py` (LoadDevice, PanelDesignContext, PanelLocation, Panel, Feeder, LoadSummary*, ServiceGroupSpec,
  SuggestTopology*, TopologyOption); engine `engines/load/summary.py` (`summarize_loads`, `device_loads`, `design_current_a`, `load_center`) và
  `engines/topology/suggest.py` (`suggest_topology`, `TopologyBlocked`); tool `PanelTopologyTools.panel_get_load_summary` /
  `panel_suggest_topology` (`tools/phase2/load_summary.py`) bind `PanelDesignContext`.
- `pyproject.toml`: `filterwarnings` bỏ DeprecationWarning `The '(timeout|verify|proxy)' parameter is deprecated` của postgrest/storage3/
  supabase_functions (theo yêu cầu người dùng; lọc theo thông điệp vì thư viện dùng `stacklevel=2`).

### Kiểm chứng
- `uv run pytest tests/unit/engines/test_load_summary.py tests/unit/engines/test_topology.py`: **21 passed**.
- `check.sh`: đạt (**229 unit passed**) — chỉ khi có `tests/fixtures/Ifc4_SampleHouse.ifc` (đã tạm khôi phục từ HEAD rồi xóa lại, xem rủi ro).
  `check-architecture.sh` đạt (baseline 1 dòng). `validate_feature_list.py` đạt.
- **Không chạy** integration/e2e theo chỉ dẫn người dùng phiên này (F012 không khai báo test integration/e2e).

### Quyết định (kèm lý do)
- `LoadDevice` thêm `requires_supply`; `load_class_id`/`circuit_group` cho phép `None` (context chứa công tắc). Ghi tại §11.2.
- `demand_factor` lấy từ `CircuitRule` theo `circuit_group` (đúng §11.4 "quy_tac_phan_mach"), không từ `LoadClass`.
- Tủ tổng đặt ở tầng có cao độ gần ±0,00 nhất; mọi tủ theo số pha nguồn; envelope lớn nhất khi nhiều kiểu lắp; feeder `simultaneity_factor=None`
  (để F013). Thiếu `TU_TONG_KIEM_TU_TANG`/envelope/tầng → `blocked` + `PLAYBOOK_MISSING_DATA`. Ghi ở §11.4 (đoạn "Hiện thực F012").

### Việc còn lại / rủi ro
- **Working tree có thay đổi không phải của phiên này**: `tests/fixtures/Ifc4_SampleHouse.ifc` bị xóa (24 unit test phụ thuộc → lỗi khi thiếu),
  `tests/fixtures/ctr.ifc` mới chưa track, `AGENTS.md` bị sửa. Không commit các file này; người dùng cần quyết định.
- Chưa nối `panel_*` vào `TOOLSETS[panels]` và chưa có orchestrator dựng/ghim `PanelDesignContext` (bảng `design_contexts`).
- `storey_to_panel` không biểu diễn được thiết bị thuộc tủ dịch vụ (mode `service_groups`) → F013 cần cơ chế gán theo `circuit_group`.
- Code cũ `tools/panel_get_load_summary.py`, `tools/panel_suggest_topology.py` vẫn còn (thay thế bởi `tools/phase2/`), xóa khi nối toolset.

### File đã sửa
- Mới: `contracts/panels.py`, `engines/load/summary.py`, `engines/topology/{__init__,suggest}.py`, `tools/phase2/{__init__,load_summary}.py`,
  `tests/unit/engines/{panel_context,test_load_summary,test_topology}.py`.
- Sửa: `docs/architecture.md` (§11.2, §11.4), `pyproject.toml`, `feature_list.json`, `session-handoff.md`.

### Benchmark
- 21 test engine F012 ~0,7 s.

## Sprint 2 — F010 + F011, kết thúc sprint — 2026-12-01

### Đã hoàn thành
- **F010 `pass`**: đặt thiết bị mô hình mới — `contracts/placement.py`, engine `engines/validation/placements.py`, `engines/load/preliminary.py`,
  `tools/phase1/{playbook_tools,placement_context,placement_drafts}.py`; draft ghi thẳng `design_revisions` (schema v2), khóa trường khi kỹ sư sửa
  (`POST /projects/{id}/review/operations`), `TOOLSETS[devices]` dùng tên `placement_*`; `agent/runtime.py` viết lại (DevicesRunner/Editor/Applier).
- **Cao độ lắp đặt theo loại thiết bị** (quyết định người dùng hôm nay): bảng `quy_tac_cao_do_lap_dat` (migration `20261202000003`, 10 dòng
  giả định MVP trong `docs/playbook-assumptions.md`), tool `playbook_get_mounting_rule`.
- **F011 `pass`**: `ifc_engine/{ids,layers,merger,validator}.py`, `ifc_engine/writers/{common,devices}.py`, tool system `placement_apply`;
  e2e đầu tiên `tests/e2e/test_phase1_flow.py`; checklist thủ công `tests/acceptance/revit.md`.
- Xóa code Phase 1 cũ: `tools/{ifc_write,validation,calculation,playbook,ifcmcp_read}.py`, cầu nối `phien_ban_phuong_an_bo_tri`.

### Kiểm chứng (theo thứ tự)
- Mức 1 `uv run pytest tests/unit`: **208 passed**.
- `bash scripts/test-db.sh reset`: 12 migration từ DB trống. Mức 2 `uv run pytest tests/integration --run-cloud`: **53 passed** (~364 s).
- Mức 3 `uv run pytest tests/e2e`: **1 passed** (`test_phase1_flow`, fake store + LLM giả lập).
- `check.sh`, `check-architecture.sh` (baseline **1 dòng**: `database/panel_store.py`), `init.sh` đạt; `cleanup_test_cloud.py --check` sạch.

### Đánh giá sprint theo `sprint-contract.md`
| Mục | Kết quả |
|---|---|
| F006–F011 | 6/6 `pass` (evidence đạt `validate_feature_list.py`) |
| Chung 1: baseline ≤ 1 dòng | Đạt (`database/panel_store.py`) |
| Chung 2: không hard-code giá trị điện trong `engines/`, `tools/phase0/`, `tools/phase1/`, `ifc_engine/` | Đạt: cao độ, dung sai, kích thước khối, Ik, điện áp… đều từ playbook. Còn hằng **dung sai hình học** (0,05 m, 1e-4) và ánh xạ lớp IFC/PredefinedType — không phải giá trị kỹ thuật điện |
| `uv run pytest tests/e2e` chạy `test_phase1_flow.py` | Đạt |

### Rubric F010 / F011 (tự đánh giá; cần người dùng/Agent độc lập xác nhận)
| # | F010 | F011 | Bằng chứng |
|---|---|---|---|
| R1 | 2 | 2 | unit 208, integration 53, e2e 1 |
| R2 | 2 | 2 | AC → test trong `evidence` (LOCK_CONFLICT, xóa = diff, toolset; SHA-256 gộp, GlobalId base, validate, e2e) |
| R3 | 2 | 2 | check-architecture đạt; engine chỉ import `contracts` |
| R4 | 2 | 2 | lệch/bổ sung contract ghi §8.5, §10.4, §6.4, §14.3 |
| R5–R6 | 2 | 2 | validate_feature_list đạt; test cho LOCK_CONFLICT, VERSION_CONFLICT, PLAYBOOK_MISSING_DATA, PLACEMENT_INVALID, IFC_VALIDATION_FAILED đường lỗi |
| R7 | 2 | 2 | request_id idempotent; apply chạy lại sau crash (`test_placement_apply_rerun_same_artifacts`) |
| R8–R9 | 2 | 2 | quy tắc từ snapshot; layer/merge tất định (so hash) |
| R10–R12 | 2 | 2 | check.sh đạt; clean-state đạt |

### Quyết định (kèm lý do)
- **F010 và F011 commit chung một commit**: đường duyệt của F010 cần applier của F011 (writer cũ đã bị thay); tách đôi sẽ để lại commit trung gian
  làm hỏng test luồng duyệt.
- Mã lỗi mới `PLACEMENT_INVALID`, `REQUIREMENT_UNPLACED` (§8.5) — §8.5 chưa có mã cho lỗi đặt thiết bị.
- **Sửa lỗi F007**: `PlaybookRepository.read_tables` đọc song song dùng chung client supabase (httpx HTTP/2) giữa các thread → `LocalProtocolError`
  chập chờn trên cloud. Đổi mặc định sang đọc tuần tự (~4 s/snapshot với 23 bảng).
- **Đổi test cũ có lý do**: `test_devices_toolset_keeps_phase1_tools_until_f010` → `test_devices_toolset_uses_placement_names` (F010 bỏ tên cũ);
  `test_phase1_flow_fake_llm` dùng `placement_save_draft`, kiểm `layer_devices`/`working_model`; `test_playbook_migration` đếm 83 dòng giả định
  (thêm 10 dòng cao độ) và khai báo bảng mới. `tools/registry.py`: schema `proposals` chỉ ghi đè cho tool cũ khai báo `list[dict]`.
- e2e dùng fake Supabase để `uv run pytest tests/e2e` chạy không cần `--run-cloud`; cùng luồng trên cloud ở `tests/integration/agent`.

### Việc còn lại / rủi ro
- **Chưa áp migration lên project chính** (5 migration Sprint 2: `20261202000000`–`20261202000003` + grants). Code nhánh khác dùng bảng cũ sẽ vỡ.
- Snapshot playbook đọc tuần tự ~4 s; mỗi API bảng hỏi/upload gọi `snapshot()` → chậm. Nên cache theo TTL hoặc client riêng mỗi thread (Sprint 3).
- Frontend demo `electrical_design/web` và CLI `electrical_design/export_tools.py` dùng API/runtime cũ → hỏng tới F031/F032.
- Code Phase 2/3 cũ còn: `tools/ifc_read.py`, `tools/calc_preliminary_load.py`, `ifc_engine/writer.py`, `tools/routing.py`, `tools/panel_*`; đọc
  `tu_phan_phoi`/`thiet_bi_dong_cat` theo cột cũ → không chạy với playbook mới (F012–F017).
- Tool chung `pipeline_get_status`, `pipeline_propose_change` chưa hiện thực.
- Kiểm tra mở bằng Revit (`tests/acceptance/revit.md`) chưa chạy — cần người dùng.
- Fixture chỉ có 1 tầng có phòng, không có hộp kỹ thuật (U4): cần fixture nhiều tầng trước Sprint 3.

### File đã sửa
- Mới: `contracts/{placement,artifacts}.py`, `engines/{__init__,validation/__init__,validation/placements,load/__init__,load/preliminary}.py`,
  `ifc_engine/{ids,layers}.py`, `ifc_engine/writers/{__init__,common,devices}.py`, `tools/phase1/{__init__,playbook_tools,placement_context,placement_drafts,placement_apply}.py`,
  `supabase/migrations/20261202000003_mounting_heights.sql`, `tests/unit/{engines,phase1,ifc_engine}/*`, `tests/integration/{phase1,ifc_engine}/*`,
  `tests/e2e/test_phase1_flow.py`, `tests/acceptance/revit.md`.
- Sửa: `agent/{runtime,pipeline}.py`, `agent/prompts/phase_devices.py`, `api/{app}.py`, `api/routes/review.py`, `contracts/{common,playbook}.py`,
  `database/playbook_store.py`, `ifc_engine/{reader,merger,validator}.py`, `tools/registry.py`, `docs/{architecture,playbook-assumptions}.md`,
  `tests/unit/agent/test_toolsets.py`, `tests/integration/{agent/test_phase1_flow_fake_llm,playbook/test_playbook_migration}.py`,
  `tests/support/playbook_fixture.py`, `feature_list.json`, `session-handoff.md`.
- Xóa: `tools/{ifc_write,validation,calculation,playbook,ifcmcp_read}.py`.

### Benchmark
- Sinh layer devices (3 thiết bị) ~0,7 s; gộp với base 2,2 MB ~1,5 s; validate ~2,4 s. Unit 208 test ~18 s; e2e ~14 s; integration cloud ~6 phút.

## Sprint 2 — F009 Bảng hỏi trên playbook Supabase — 2026-12-01

### Đã hoàn thành
- **F009 `pass`**: `contracts/questionnaire.py`, `database/questionnaire_store.py`, 4 tool `tools/phase0/questionnaire_*.py`, router mới `api/routes/questionnaire.py`.
  Câu hỏi nguồn cấp bắt buộc → `supply_profile_id` (ghi vào `project_state`); `requirement_id` tất định; thiết bị tùy chỉnh `CUSTOM-<project>-<n>`.
- Xóa `tools/phase1/questionnaire_*.py`, `tools/phase1/checklist_*.py`. Thêm `tests/support/playbook_fixture.py` (playbook giả cho test F009–F011).

### Kiểm chứng
- Mức 1: 187 passed. Mức 2: **47 passed** (~362 s). Mức 3: chưa có. `check.sh`, `check-architecture.sh` đạt; cleanup sạch.

### Quyết định (kèm lý do)
- Bổ sung `QuestionnaireTemplate.current_revision`, `LoadContext.playbook_revision` (ghi §9.4).
- Nhóm phòng theo `space_type` hoặc tên phòng IFC chuẩn hóa (không có bảng ánh xạ tên phòng trong code).
- **Đổi test cũ có lý do:** `tests/integration/agent/test_phase1_flow_fake_llm.py::submit_questionnaire` gửi body mới (§9.4).
- API bảng hỏi cũ (checklist, load-groups, demo HTML) bị bỏ → frontend demo `electrical_design/web` hỏng phần bảng hỏi tới F031.

### File đã sửa
- Mới: `contracts/questionnaire.py`, `database/questionnaire_store.py`, `tools/phase0/questionnaire_{get_template,create_custom_device,submit,get_load_context}.py`,
  `tests/support/playbook_fixture.py`, `tests/unit/phase0/test_questionnaire.py`, `tests/integration/phase0/test_questionnaire_store.py`.
- Sửa: `api/routes/questionnaire.py` (viết lại), `api/app.py`, `agent/{runtime,orchestrator}.py`, `database/playbook_store.py`, `tests/integration/agent/test_phase1_flow_fake_llm.py`,
  `docs/architecture.md` (§9.4), `feature_list.json`. Xóa: `tools/phase1/{questionnaire_get_template,questionnaire_submit,questionnaire_get_load_context,checklist_client,checklist_terminal}.py`.

## Sprint 2 — F008 Upload IFC4 và tool đọc IFC — 2026-12-01

### Đã hoàn thành
- **F008 `pass`**: `contracts/project.py`; `ifc_engine/geometry.py` + `BuildingReader` (`ifc_engine/reader.py`); `tools/phase0/ifc_inspect.py`
  (7 tool §9.3, `ToolResult`), `tools/phase0/ifc_upload.py` (`ifc_upload_architecture`, `check_ifc_file`); route `POST /projects` gọi tool mới.
- Xóa `tools/ifc_inspect.py`; `agent/runtime.py`, `agent/context_builder.py` dùng `IfcInspection` mới (quy tắc nhận diện lấy từ snapshot đã ghim).
- `database/project_store.py` bỏ import `ifc_engine.reader` → baseline kiến trúc còn **1 dòng** (`database/panel_store.py`).

### Kiểm chứng
- Mức 1: 173 passed (12 mới). Mức 2 `--run-cloud`: **45 passed** (~273 s). Mức 3: chưa có test e2e (F011).
- `check.sh`, `check-architecture.sh` đạt; `cleanup_test_cloud.py --check` sạch.

### Quyết định (kèm lý do)
- `space_type` chỉ suy từ quy tắc playbook (không hard-code tên phòng); phòng không khớp → `None`. Fixture không có hộp kỹ thuật → mọi upload fixture có `GEOMETRY_MISSING(shaft)`.
- Fixture không có `IfcRelSpaceBoundary`: tường bao/cửa/kề nhau suy từ hình học (trục `Axis` + footprint), dung sai hình học là hằng trong `ifc_engine/geometry.py` (không phải giá trị điện).
- `file_id = uuid5(project_id, sha256)` để đường dẫn Storage tất định (§4.4) và upload idempotent; IFC khác cho project đã có IFC → `VERSION_CONFLICT`.
- API upload trả thêm khóa `upload` (IfcUploadOutput) cạnh state; lỗi IFC trả 422 `{error: {code, message, details}}`.

### Việc còn lại / rủi ro
- Tiếp theo: **F009** (bảng hỏi trên playbook, câu hỏi nguồn cấp).
- `BuildingReader` dựng lưới cho mọi tường/sàn/trần (~2 s với fixture); nhà 5 tầng có thể chậm hơn — chưa benchmark.
- Tường không có biểu diễn `Axis` dạng `IfcPolyline` bị bỏ qua khi tìm tường bao (Revit xuất `Axis` cho tường thẳng; tường cong chưa hỗ trợ).
- Code cũ `tools/ifc_read.py` (đọc IFC Phase 1 cũ) còn — thay ở F010.

### File đã sửa
- Mới: `contracts/project.py`, `ifc_engine/geometry.py`, `tools/phase0/{__init__,ifc_inspect,ifc_upload}.py`, `tests/unit/phase0/{__init__,test_ifc_inspect_contracts}.py`,
  `tests/integration/phase0/{__init__,test_upload}.py`.
- Sửa: `ifc_engine/reader.py`, `api/routes/project.py`, `agent/{runtime,context_builder}.py`, `database/project_store.py`, `scripts/architecture-baseline.txt`,
  `docs/architecture.md` (§9.3), `feature_list.json`, `session-handoff.md`. Xóa: `tools/ifc_inspect.py`.

### Benchmark
- Đọc fixture + hình học 4 phòng: ~2 s. Unit 173 test ~13 s; integration cloud 45 test ~273 s.

## Sprint 2 — F007 PlaybookRepository và snapshot — 2026-12-01

### Đã hoàn thành
- **F007 `pass`**: `contracts/playbook.py`; `database/playbook_store.py` (`PlaybookRepository.snapshot()/load()`, `build_snapshot()`);
  `tools/common/playbook_tools.py` (`playbook_get_parameters`, `playbook_query_catalog`, `register_playbook_tools()`).
- `Orchestrator(playbook_source=...)` ghim `playbook_revision` khi `run_stage()`; `UNPINNED_PLAYBOOK` đã xóa; `record_draft()` báo lỗi nếu chưa ghim.
- Gỡ Excel: `openpyxl` (pyproject, uv.lock, requirements-load.txt), `Settings.playbook_path`, `PLAYBOOK_PATH`; Excel reader thay bằng
  `load_catalog_from_snapshot()` / `checklist_catalog_from_snapshot()`. Baseline kiến trúc 4 → 2 dòng (`panel_store.py`, `project_store.py`).

### Kiểm chứng (theo thứ tự)
- Mức 1: 161 passed (19 mới). `test-db.sh reset`: 11 migration. Mức 2: **42 passed** (~247 s). Mức 3: chưa có test e2e.
- `check.sh`, `check-architecture.sh` (2 baseline, 0 mới), `init.sh` đạt; `cleanup_test_cloud.py --check` sạch.

### Quyết định (kèm lý do)
- **Blocker, sửa ngoài phạm vi hẹp nhất:** project test không cấp quyền mặc định cho bảng do migration tạo → `service_role` bị 42501 trên **mọi** bảng playbook
  (cả bảng cũ). Thêm migration `20261202000002_playbook_grants.sql`: `revoke all` rồi `grant select` cho `service_role`, `authenticated` (playbook chỉ ghi qua
  migration; `anon` không có quyền). Cần áp cùng các migration F006 khi lên project chính.
- **Siết quy tắc kiểm chứng (theo plan U2):** `scripts/check_architecture.py` cấm `openpyxl` mọi nơi (trước đây miễn `scripts`, `tests`).
- **Sửa test cũ (thêm, không nới):** `tests/integration/agent/test_phase1_flow_fake_llm.py` kiểm thêm `source_refs.playbook_revision` load được từ Storage.
- Contract mở rộng so với khung §14.7 (`verification_status`, `assumption_note`, `RoomRule`, `LoadClass.phases`, `ObjectRule.common_spaces`, `SupplyProfile` có dữ liệu
  ngắn mạch, nằm ở `contracts/playbook.py`) — đã ghi §8.6, §11.2, §14.7.
- `created_at` không tính vào hash; snapshot đã có trong Storage được dùng lại (giữ `created_at` gốc) để upload `upsert=false` idempotent.
- Catalog bảng hỏi: revision = `playbook_revision` của snapshot project (đã gồm `CUSTOM-*`), thay cho hash items. Tạm tới F009.
- `playbook_get_parameters`/`playbook_query_catalog` chưa đăng ký vào registry `devices` (không thuộc toolset devices §7.2); Phase 2/3 gọi `register_playbook_tools()`.

### Việc còn lại / rủi ro
- Tiếp theo: **F008** (upload IFC4, `ifc_inspect`, bỏ baseline `project_store.py → ifc_engine.reader`).
- Mỗi API bảng hỏi gọi `snapshot()` (đọc 22 bảng song song + 1 upload/download Storage, ~0,5–1 s). Chưa có retry/timeout riêng theo RELIABILITY §4 cho đọc playbook.
- Snapshot dùng chung ở gốc bucket `playbook-snapshots` không bị dọn (nội dung xác định theo revision, không phải dữ liệu test); snapshot có thiết bị tùy chỉnh của test bị xóa.
- `docs/backend-pipeline.md` (tài liệu cũ, §17.1 đánh dấu xóa) vẫn nhắc `PLAYBOOK_PATH`.
- Mapping phạm vi tải theo mã cứng (`TẢI-002`…) trong `calc_preliminary_load`/bảng hỏi vẫn còn (code cũ, TODO F009/F010).

### File đã sửa
- Mới: `contracts/playbook.py`, `tools/common/{__init__,playbook_tools}.py`, `supabase/migrations/20261202000002_playbook_grants.sql`,
  `tests/unit/database/test_playbook_snapshot.py`, `tests/integration/playbook/test_repository.py`.
- Sửa: `database/{playbook_store,artifact_store}.py`, `agent/{orchestrator,runtime}.py`, `api/app.py`, `api/routes/questionnaire.py`, `config/settings.py`,
  `tools/{calc_preliminary_load,calculation}.py`, `tools/phase1/{questionnaire_get_template,questionnaire_submit}.py`, `scripts/{check_architecture.py,architecture-baseline.txt}`,
  `pyproject.toml`, `uv.lock`, `requirements-load.txt`, `.env.example`, `tests/integration/agent/test_phase1_flow_fake_llm.py`, `docs/architecture.md`,
  `feature_list.json`, `session-handoff.md`.

### Benchmark
- Đọc 10 bảng playbook: tuần tự ~1,8 s, song song ~0,4 s. Integration cloud 42 test ~247 s; unit 161 test ~4 s.

## Sprint 2 — F006 Migration playbook đích — 2026-12-01

### Đã hoàn thành
- **F006 `pass`**: `supabase/migrations/20261202000000_playbook_target_schema.sql` (cấu trúc) và
  `20261202000001_playbook_target_data.sql` (chuyển dữ liệu + seed giả định U1); `docs/playbook-assumptions.md` (73 dòng giả định);
  `tests/integration/playbook/test_playbook_migration.py` (9 test, marker `cloud`).
- Domain `trang_thai_kiem_chung` thêm `'Đã phê duyệt'`; 14 bảng mới §14.4–14.6; `thiet_bi_dong_cat` (gộp `mo_dun_thiet_bi`, 86 dòng),
  `tu_phan_phoi` (42), `danh_muc_day_cap` (40) cấu trúc lại qua `*_v2`; `mo_dun_thiet_bi` đã xóa.
- Seed Phase 0–1: `nguon_cap` (4 hồ sơ 1P/3P × TT/TN-C-S), `tham_so_thiet_ke` (38 giá trị đề xuất §14.4), `lop_phu_tai.he_so_cong_suat/so_pha`,
  `quy_tac_phong.cao_do_lap_dat_m`, `quy_tac_doi_tuong` NHẬN-016 (hộp kỹ thuật), NHẬN-017 (cầu thang). Tất cả `'Cần xác minh'` + `'Giả định MVP: …'`.

### Kiểm chứng (theo thứ tự)
- `bash init.sh` đạt. Mức 1 `uv run pytest tests/unit`: 142 passed.
- `bash scripts/test-db.sh reset`: áp 10 migration từ DB trống (project test). Mức 2 `uv run pytest tests/integration --run-cloud`: **38 passed** (29 cũ + 9 mới, ~228 s).
- Mức 3 `uv run pytest tests/e2e`: chưa có test (no tests ran) — e2e đầu tiên thuộc F011.
- `bash scripts/check.sh` đạt; `bash scripts/check-architecture.sh` đạt (4 baseline, 0 mới); `cleanup_test_cloud.py --check` không sót.

### Rubric F006 (tự đánh giá)
| # | Điểm | Bằng chứng |
|---|---|---|
| R1 | 2 | unit 142; integration 38; e2e không áp dụng (migration, không có luồng API) |
| R2 | 2 | AC1 → `test_calc_tables_numeric_columns`; AC2 → `test_legacy_rows_migrated_with_status`; contract AC3 → `test_module_table_removed_and_merged`; AC4 → `test_assumed_values_are_flagged` |
| R3 | 2 | check-architecture đạt, không đổi code Python |
| R4 | 2 | lệch DDL ghi ở `docs/architecture.md` §14.2.7, §14.3, §14.6 |
| R5 | 2 | `validate_feature_list.py` hợp lệ |
| R6 | 2 | CheckViolation: domain lạ, phê duyệt dòng thiếu số, giả định không `'Cần xác minh'`; migration tự `raise` khi mất dòng/khoảng giá trị |
| R7 | 2 | Migration chạy lại từ DB trống tất định; test ghi chỉ trong transaction rollback |
| R8 | 2 | Giá trị giả định chỉ nằm trong seed SQL, không có số trong Python |
| R9–R12 | 2 | check.sh đạt; clean-state đạt |

### Quyết định (kèm lý do)
- **Nới NOT NULL ở bảng cấu trúc lại (§14.6)**: dữ liệu cũ không có số (kA, kích thước, điện trở…). Cột cho phép `NULL` nhưng CHECK `*_du_so_lieu`
  buộc đủ số khi dòng không `'Cần xác minh'` (không xóa ngầm, không phê duyệt được dòng thiếu số). Đã ghi §14.6.
- **Cột `ghi_chu_gia_dinh` chuẩn** ở 23 bảng tính toán (U1 cần chỗ ghi `'Giả định MVP'`, nhiều bảng §14.4 không có cột ghi chú). Đã ghi §14.2.7.
- `thiet_bi_dong_cat.loai` thêm `spd`, `meter` để giữ đủ 55 dòng `mo_dun_thiet_bi`. Thêm `ten_hien_thi`, `ghi_chu` (nguồn `CatalogItem.display_name`, text cũ).
- `quy_tac_doi_tuong.lop_dau_cuoi_ma` nullable cho dòng nhận diện không gian (khớp `ObjectRule.terminal_class_id: str | None`).
- `cau_hinh_cong_trinh.dien_ap_goi_y_v` → `dien_ap_goi_y` (text mô tả, AC1). `dau_noi_dien.dong_dien_cho_phep_a` → numeric (toàn `NULL`).
- Không giả định: `HE_SO_DONG_THOI_*` ("kỹ sư nhập"), cao độ Giếng trời, `ma_nguon_mac_dinh`, TẢI-021 — xem `docs/playbook-assumptions.md`.

### Việc còn lại / rủi ro
- Tiếp theo: **F007** (`PlaybookRepository.snapshot()/load()`, gỡ `openpyxl`, ghim `playbook_revision`).
- **Thiếu tài liệu cho F010**: `quy_tac_phong.cao_do_lap_dat_m` chỉ có một cao độ/phòng (§14.3); công tắc, ổ cắm, điều hòa trong cùng phòng có thể cần
  cao độ khác nhau. Cần người dùng quyết định trước F010 (thêm cao độ theo `lop_dau_cuoi`?).
- `nguon_cap` dùng 230/400 V, Ik3 6/10 kA là giả định, mâu thuẫn ghi chú `huong_dan` ('Không tự mặc định…') — đã ghi trong `docs/playbook-assumptions.md`.
- Code cũ Phase 2 đọc bảng bị đổi, **sẽ lỗi trên project test** (ngoài phạm vi, không sửa theo contract §3): `tools/ifc_read.py`
  (`tu_phan_phoi` cột cũ `ma_tu_goi_y`/`so_pha` text…, `mo_dun_thiet_bi`, `thiet_bi_dong_cat.ma_cau_hinh_mo_ta`). Test hiện tại không phủ đường này.
- `tu_dien_du_lieu` (bảng tham khảo) vẫn nhắc `mo_dun_thiet_bi` và số bản ghi cũ — giữ nguyên theo §14.3.
- Migration **chưa** áp lên project chính (U3).

### File đã sửa
- Mới: `supabase/migrations/20261202000000_playbook_target_schema.sql`, `supabase/migrations/20261202000001_playbook_target_data.sql`,
  `docs/playbook-assumptions.md`, `tests/integration/playbook/{__init__,test_playbook_migration}.py`.
- Sửa: `docs/architecture.md` (§14.2, §14.3, §14.6), `feature_list.json` (F006), `session-handoff.md`.

### Benchmark
- `test-db.sh reset` (10 migration) ~1 phút; integration cloud 38 test ~228 s; test playbook 9 test ~10 s.

## Sprint 1 implement: F003 → T0 → F001 → F002 → F004 → F005 — 2026-12-01

### Đã hoàn thành (6 feature sprint đều `pass` trong `feature_list.json`)
- **F003** `contracts/common.py`: contract §8.2–§8.4, `ErrorCode` (mọi mã §8.5 + `INVALID_TRANSITION`), `canonical_hash()`. mypy strict sạch.
- **T0** (thuộc F000, không đổi status): `tests/support/cloud_guard.py`, `tests/support/cloud_cleanup.py`, `tests/conftest.py` (`--run-cloud`,
  marker `cloud`, fixture `cloud_project`), `scripts/test-db.sh`, `scripts/cleanup_test_cloud.py`, `init.sh` bước 3 kiểm `.env.test`.
- **F001** migration `20261201000000_runtime_schema.sql`: 8 bảng runtime, đổi tên bảng questionnaire (uuid + FK), 7 RPC + `questionnaire_save`
  (+ shim `phase1_save_questionnaire`), trigger bất biến lịch sử, bucket `artifacts`/`playbook-snapshots`. `test-db.sh reset` áp 8 migration từ DB trống.
- **F002** store Supabase (`database/{project,revision,context,event,artifact,proposal}_store.py`, `errors.py`, `revision_rows.py`); xóa `memory/`,
  `Settings.state_db`; baseline kiến trúc 5 → 4 dòng. Phase 1 chạy được qua API trên project test (upload → bảng hỏi → agent → duyệt → IFC điện).
- **F004** `ToolRegistry` trả `ToolResult`, tool `agent`/`system`, `subset()`; `agent/pipeline.py::TOOLSETS`; `config/logging.py` (JSONL, context, redaction).
- **F005** `agent/pipeline.py` (`StageStatus`, `Phase`, `derive_phase`, `TRANSITIONS`, `check_transition`) + `agent/orchestrator.py` viết mới
  (run/modify/approve/reopen/reconcile/accept_proposal/export/cancel/recover), adapter `DevicesRunner`/`DevicesApplier`; transition sai → HTTP 409.

### Kiểm chứng (đã chạy theo thứ tự)
- Mức 1 `uv run pytest tests/unit`: **142 passed**.
- Mức 2 `uv run pytest tests/integration --run-cloud` (project test, guard đạt): **29 passed** (~4 phút, mạng tới Supabase ap-northeast-1).
- Mức 3 `uv run pytest tests/e2e`: **chưa có test e2e** (no tests ran) — API stage mới thuộc F030; luồng Phase 1 qua API đã có ở integration.
- `bash scripts/check.sh` đạt (ruff, format, mypy contracts, feature_list 6 pass, unit). `bash scripts/check-architecture.sh` đạt: 4 vi phạm baseline, 0 mới.
- `uv run python scripts/cleanup_test_cloud.py --check`: không sót `pytest-*`. `supabase/.temp/project-ref` không đổi; không chạy `supabase link`.

### Đánh giá rubric (tự đánh giá; cần người dùng/Agent độc lập xác nhận)
| # | F003 | F001 | F002 | F004 | F005 | Bằng chứng |
|---|---|---|---|---|---|---|
| R1 | 2 | 2 | 2 | 2 | 2 | unit 142, integration 29; e2e không áp dụng (lý do trong evidence) |
| R2 | 2 | 2 | 2 | 2 | 2 | bảng AC → test trong `evidence` từng feature |
| R3 | 2 | 2 | 2 | 2 | 2 | check-architecture đạt, baseline giảm |
| R4 | 2 | 2 | 2 | 2 | 2 | `contracts/common.py`; lệch/chi tiết đã ghi `docs/architecture.md` §3.4, §4.3, §8.5 |
| R5 | 2 | 2 | 2 | 2 | 2 | `validate_feature_list.py` hợp lệ |
| R6 | 2 | 2 | 2 | 2 | 2 | VERSION_CONFLICT, STALE_SOURCE, INVALID_TRANSITION, INVALID_TOOL_CALL, TOOL_FAILED có test |
| R7 | 2 | 2 | 2 | 2 | 2 | idempotent save/approve/apply/upload; log JSONL có run_id/tool; redaction test |
| R8 | 2 | 2 | 2 | 2 | 2 | không có giá trị kỹ thuật điện trong code mới |
| R9 | 2 | — | — | — | — | `canonical_hash` tất định; các feature khác không phải engine/IFC/SLD |
| R10–R12 | 2 | 2 | 2 | 2 | 2 | check.sh đạt; clean-state đạt |

### Quyết định (kèm lý do)
- **Dọn dữ liệu test bằng psycopg + DB URL project test** (thêm `psycopg[binary]` nhóm dev): migration cũ/ mới không cấp DELETE cho `service_role`
  (lịch sử bất biến); không nới quyền để chữa test (AGENTS §9).
- **Đổi quy tắc kiểm chứng có lý do**: `tests/unit/test_harness_smoke.py::test_registry_rejects_unknown_arguments` trước kỳ vọng `execute()` raise
  `ValidationError`; AC F004 yêu cầu `execute()` trả `ToolResult` → test sửa để kiểm `INVALID_TOOL_CALL`. `tests/integration/.../test_phase1_flow_fake_llm.py`
  kỳ vọng 409 (không phải 422) cho transition sai theo §16.1.
- **Mã mới `INVALID_TRANSITION`** (plan Sprint 1 cho phép "mã transition riêng"); đã thêm vào §8.5.
- **Cầu nối Phase 1 → `design_revisions`** tới F010: writer cũ vẫn ghi `phien_ban_phuong_an_bo_tri`; mỗi draft ghi thêm revision `devices`
  (`payload.legacy_plan_id/legacy_version`) để `stage_states.draft_*` là nguồn sự thật. `TOOLSETS[devices]` giữ tên tool cũ (TODO F010).
- `playbook_revision` Phase 1 chưa ghim → hằng tất định `UNPINNED_PLAYBOOK` (TODO F007).
- Questionnaire: `POST .../questionnaire/submit` gọi `Orchestrator.sync_questionnaire()` → `stage_states(questionnaire)=approved`, ghim revision;
  nộp lại khi stage sau đã duyệt → stage đó `stale`.
- `Orchestrator.recover()` suy trạng thái trước `RUNNING` (không lưu) — quy tắc ghi ở §3.4.

### Việc còn lại / rủi ro
- **Chưa áp migration lên project chính.** Migration đổi tên `phase1_*` → code nhánh khác còn dùng tên cũ sẽ vỡ; người dùng quyết định thời điểm.
  Code nhánh này (QuestionnaireStore) cần migration mới khi chạy với project chính.
- `Orchestrator.recover()` chưa được gọi tự động khi khởi động API (cần hook startup; nên làm ở F030).
- `accept_proposal` chưa gắn `suggested_actions` làm feedback (F019); `reconcile` chưa có logic đối soát (F018); `export` chỉ chuyển trạng thái (F029).
- Test cloud chậm (~4 phút) do độ trễ mạng; warning DeprecationWarning từ thư viện supabase (4 cảnh báo) chưa xử lý.
- Ổ C: còn ~5 GB (đã hết ENOSPC); `test-db.sh` vẫn đặt cache npm/TEMP trong repo.

### File đã sửa
- Mới: `contracts/{__init__,common}.py`, `agent/pipeline.py`, `config/logging.py`, `database/{errors,revision_rows,revision_store,context_store,event_store,artifact_store,proposal_store}.py`,
  `supabase/migrations/20261201000000_runtime_schema.sql`, `scripts/test-db.sh`, `scripts/cleanup_test_cloud.py`, `tests/support/*`, `tests/fakes/*`,
  `tests/unit/{contracts,database,tools,agent,config}/*`, `tests/unit/test_cloud_guard.py`, `tests/integration/{test_cloud_smoke.py,database/*,agent/*}`.
- Sửa: `agent/{agent,orchestrator,runtime}.py`, `api/{app,frontend,websocket}.py`, `api/routes/{agent,project,questionnaire,review}.py`,
  `config/settings.py`, `database/{project_store,readiness}.py`, `tools/registry.py`, `tools/phase1/questionnaire_submit.py`,
  `electrical_design/{cli,export_tools}.py`, `init.sh`, `pyproject.toml`, `uv.lock`, `scripts/architecture-baseline.txt`, `tests/conftest.py`,
  `tests/unit/test_harness_smoke.py`, `docs/architecture.md`, `docs/RELIABILITY.md`, `feature_list.json`, `session-handoff.md`.
- Xóa: `memory/project.py`, `memory/session.py`.

### Benchmark
- Integration cloud: 29 test ~257 s; `test-db.sh reset` (8 migration, có seed playbook) ~1 phút; unit 142 test ~5 s.

## Planning Sprint 1 + chuyển test sang Supabase cloud — 2026-12-01
- Đã làm (planning agent, không viết code tính năng): lập `sprint-1-plan.md` cho F003 → T0 → F001 → F002 → F004 → F005,
  mỗi feature có file cần sửa, thiết kế, bảng tiêu chí → tên test.
- Quyết định người dùng (ghi ở `sprint-contract.md` §3a D1–D6, `AGENTS.md` §4.1): không dùng Supabase local (thiếu RAM);
  test DB chạy trên **project Supabase cloud riêng cho test**, Agent tự reset/push migration và ghi/xóa dữ liệu ở đó không cần hỏi.
  `Stage` chỉ trong `contracts/common.py`; F002 AC1 = `git grep "import sqlite3"` rỗng (trừ `scripts/check_architecture.py`);
  logging tối thiểu làm trong F004.
- Đổi quy tắc kiểm chứng (theo yêu cầu người dùng, có lý do ở trên): AGENTS.md §4 mức 2 thành `pytest tests/integration --run-cloud`;
  thêm §4.1; §9 ngoại lệ cho project test; rubric §3 thêm tín hiệu 0 cho test cloud sai project; clean-state-checklist thêm mục dọn `pytest-*`;
  RELIABILITY §6.4; F001 AC1 trong `feature_list.json` đổi "Supabase local" → project test cloud.
- Thêm `.env.test.example`; `.gitignore` cho phép file đó và bỏ qua `.npm-cache/`, `.tmp/`.
- Người dùng thêm `tests/fixtures/Ifc4_SampleHouse.ifc` (IFC4, 2,2 MB, 2 tầng, 4 IfcSpace) — chưa commit.
- Còn lại: T0 (guard, conftest `--run-cloud`, `scripts/test-db.sh`, `scripts/cleanup_test_cloud.py`) chưa code — xem plan.
- Blocker: (1) người dùng cần tạo project test và điền `.env.test`; (2) **ổ C: còn 0 GB** → npx/temp lỗi `ENOSPC`
  (đã thử `npx supabase@latest` = 3.4.0 khi đặt cache vào `.npm-cache`/`.tmp` trong repo). Thư mục tạm của Claude Code nằm trên C:.
- Cảnh báo: `supabase db reset/push --remote` không kèm URL nhắm vào project chính đang link — chỉ dùng qua `scripts/test-db.sh`.
- File sửa: `AGENTS.md`, `sprint-contract.md`, `evaluator-rubric.md`, `clean-state-checklist.md`, `docs/RELIABILITY.md`,
  `feature_list.json`, `.gitignore`, `session-handoff.md`; mới: `sprint-1-plan.md`, `.env.test.example`.

## Harness cho coding Agent — 2026-11-30
- Đã làm: viết `docs/architecture.md` (kiến trúc đích toàn MVP) và bộ harness: `AGENTS.md`,
  `init.sh`, `scripts/check.sh`, `scripts/check-architecture.sh` (+ `check_architecture.py`,
  `architecture-baseline.txt`), `scripts/validate_feature_list.py`, `feature_list.json`
  (F000–F032), `sprint-contract.md` (Sprint 1: F000–F005), `evaluator-rubric.md`,
  `clean-state-checklist.md`, `docs/PRODUCT.md`, `docs/RELIABILITY.md`, `tests/{unit,integration,e2e,fixtures}`.
- Kiểm chứng: `bash init.sh` thoát 0; `tests/unit/test_harness_smoke.py` 3 passed;
  `validate_feature_list.py` hợp lệ (33 feature, 0 pass); check-architecture đạt với baseline 5 dòng,
  thoát 1 khi thử thêm `engines/_probe.py` import `supabase`, và `--write-baseline` từ chối vi phạm mới.
- Theo yêu cầu người dùng đã chạy `ruff check --fix` + `ruff format` cho code cũ: `agent/orchestrator.py`,
  `agent/runtime.py`, `tools/phase1/questionnaire_get_load_context.py`, `tools/sld_generator.py`;
  so AST với HEAD: giống hệt (chỉ đổi thứ tự import). `bash scripts/check.sh` nay đạt toàn bộ. F000 = pass.
- Quyết định: type check dùng mypy (strict) chỉ cho package đích `contracts/engines/sld/exports`
  thay vì pyright (pyright cần tải Node). Baseline kiến trúc chỉ được thu nhỏ.
- `uv lock` bị kẹt khóa git cache ở AppData do process git khác; đã lock bằng
  `UV_CACHE_DIR=.uv-cache`.
- File sửa: `.gitignore` (cho phép `tests/fixtures/**/*.ifc`, bỏ qua `.mypy_cache/`),
  `pyproject.toml` (mypy vào nhóm dev, `[tool.mypy]`, marker, per-file-ignores `tests/**`), `uv.lock`.
- Docs cũ trong `docs/` chưa xóa (architecture.md §17.1 đánh dấu cần xóa).

## Frontend demo — 2026-11-17
- Added buildless Vietnamese UI under `electrical_design/web/`: project upload/
  reopen, per-room questionnaire, WebSocket activity/cancel, bbox SVG preview,
  proposal table/JSON, global validation, explicit human approval and IFC download.
- Static shell/assets are public so token entry is reachable; project data,
  diagnostics and geometry remain protected by existing API authentication.
- Added browser WebSocket token subprotocol (base64url, no token in URL); header
  clients remain supported. Tokens stay in tab memory only.
- Added `python -m electrical_design preview --port 8001`: UI-only app without
  credentials or write routes, with clearly labeled sample data and disabled writes.
- Manual form preserves other rooms/building requirements, stable answer IDs,
  unknown power, and advanced multi-answer data. Checklist projects are read-only
  in this basic form to avoid replacing their richer submission format.
- Final verification: 6 JavaScript unit tests passed; local Python suite excluding
  the unchanged large IFC tests passed 40 (4 live tests skipped, 2 IFC deselected).
  Ruff lint/format passed (77 Python files). Wheel built and HTML/CSS/JS assets
  verified inside it. HTML has 54 unique IDs; all 47 static JS ID references resolve.
- No required implementation work remains for this basic frontend. Browser visual
  verification remains unavailable for the permission reason below.
- Preview CLI was tested with a missing .env file; it starts the UI-only app
  without consulting credentials. CLI Vietnamese help now prints as UTF-8 even
  in redirected Windows terminals.
- Browser QA was attempted via CUA but permission to visit localhost was declined.
  Do not retry via another browser surface, CLI browser, or screenshot workaround.
  No visual browser verification has been claimed. Continue code/API checks only.
- No Supabase writes, live LLM requests or remote deployment done for this feature.
- See `docs/frontend-demo.md` for operation and explicit 2D/preview limitations.

## Upload incident follow-up — 2026-11-17
- User's `POST /projects` returned 500; curl then attempted to JSON-parse plain
  `Internal Server Error`. No successful live upload has been claimed.
- Read-only Supabase probes with current `.env`: projects/project_files columns
  readable; placement revisions return 42501; questionnaire revisions return
  PGRST205; bucket lookup returns Bucket not found. Bucket/schema absence should
  be rechecked with a privileged key because the current key is publishable.
- Confirmed locally (without printing it) SUPABASE_KEY is `sb_publishable_*`.
  User must replace it with a backend `sb_secret_*` or legacy service_role key.
  Do not grant anon/public broader rights as a workaround.
- Added server-key format checking before default API startup; standalone
  read-only Playbook clients retain public-key compatibility.
- Added `python -m electrical_design check-backend`: read-only schema/bucket
  checks, no credentials/records printed and no remote mutations.
- Added structured HTTP 503 responses for database/storage/network errors and
  preserved original upload errors if failed-status cleanup also fails.
- Verified 23 focused tests (new readiness tests + existing API/writer regressions)
  passed; Ruff lint and format passed (74 Python files).
- Required user action: update local SUPABASE_KEY, run check-backend, apply only
  missing migrations/create private bucket if necessary, restart backend and retry.
- No remote bucket, permission policy or migration was changed during diagnosis.

## Final status — 2026-11-17
- Device-placement implementation and verification are complete for the documented MVP.
- Read `docs/backend-pipeline.md` for startup/contracts/limits and
  `docs/verification-report.md` for exact evidence.
- 32 test cases covered: final fast run `pytest -q --live -m 'not ifc'`
  passed 30, plus 2 real IFC tests passed. Previous full run passed 31 before
  adding the upload regression. Source `ctr.ifc` remained unchanged.
- Ruff lint passed; 72 Python files formatted; compile checks and wheel build passed.
- `docs/tool-schemas.json` contains 30 exported schemas; IfcMCP is optional and
  privileged approval/apply/mutation operations are excluded from the agent.
- No implementation work remains within the documented device-placement scope.
- Deployment prerequisites: set LLM_MODEL and apply Supabase migrations. No live
  LLM proposal or live PostgreSQL migration execution has been claimed.

## Scope and decisions
- Finish the device-placement backend; the LLM proposes positions. Do not expose or implement `engine_plan_placements`.
- Read `docs/architecture-consultation.md` and `docs/tools_list.md`.
- Keep approval and IFC application outside LLM tools. Preserve the original `ctr.ifc`; test with temporary copies.
- Existing untracked user files: `docs/architecture-consultation.md`, `docs/tools_list.md`, `test/`. Preserve them.

## Completed: initial architecture audit
- Read existing IFC reader/writer, validation, questionnaire, providers and persistence contracts.
- Found empty orchestrator, agent loop, context, API, memory and utility modules.
- Found missing placement-revision migration, missing LLM settings, incomplete package/dependency declarations.
- Existing tests rely on a live Supabase and real IFC; add isolated regression coverage alongside explicit live checks.

## In progress / next
1. Establish repeatable test and formatting tooling.
2. Complete IFC reading and tool registry with detailed descriptions and project-bound paths.
3. Implement persistent orchestrator, bounded agent loop and review/apply API.
4. Repair write/validation contracts and add database migration.
5. Run tests, IFC round trips, formatter/linter and document operation and remaining limitations.

## Completed: core implementation (awaiting regression verification)
- Added schema-validated tool registry; project-bound native IFC inspection and optional official IfcMCP read adapter.
- Added durable SQLite state/chat, bounded agent loop, phase prompts, context builder and Supabase-bound runtime.
- Added FastAPI upload/state/download, agent REST/WebSocket and exact-version human approval API.
- Added project/file schema and placement-revision migration with database-side serialization and immutable proposals.
- Fixed missing LLM settings, Groq assistant history, IFC room storey lookup, orientation mismatch.
- Approval and application now rerun validation rather than trusting client-supplied results.
- Next: verify tests and live integrations; finish remaining utility modules and docs; format/lint all source.

## Environment
- Windows PowerShell; repo `D:\AI AGENT\MVP\MVP`.
- Python 3.12 in `.venv\Scripts\python.exe`; IFCOpenShell and FastAPI installed.
- Never print `.env` or secrets.

## Completed: regression coverage and real IFC integration
- Isolated tests now exercise questionnaire revision identity, demand/no-double-counting,
  project-bound tool registry, native IFC reads, all 10 IfcMCP queries, REST/WebSocket,
  exact-version approval, create/update/remove, replay, forged validation and upload failure.
- A scripted LLM drives the REAL PlacementBackend → Orchestrator → tools → IFC writer
  pipeline successfully (remote storage is a double).
- Real `ctr.ifc` round-trip test passed in the full suite; no changes to the source IFC.
- Installed official IfcMCP from commit `7ab6fca86733a5cda959114e56244eee0a4ec822`.
  Distribution name is `ifcopenshell-mcp`, Python import is `ifcmcp`; optional extra and lockfile added.
- Four Supabase read-only tests passed before pagination changes; final suite exposed
  that 3 Playbook tables have semantic primary keys rather than `id`. Pagination now
  orders by the correct keys; rerun live tests before final delivery.
- All Python source formatted with Ruff. Lint passed before the latest small edits.
- Local Windows sandbox hangs on asyncio's internal sockets. Run async/API tests with
  approved escalation. Do not mistake sandbox hangs for an agent-loop defect.
- PostgreSQL migrations have not been applied/executed: Docker daemon is unavailable.
- `.env` has provider keys but no LLM_MODEL. No paid live LLM call has been made.

## Completed: final integration and delivery
- Corrected pagination to use each real Playbook table's primary key; all four
  Supabase reads passed again.
- Updated `docs/tools_list.md` and exported schema JSON from the actual registry.
- Added upload/download regression; invalid IFC headers now return HTTP 422.
- Added CLI `serve` and schema-export entry point; completed previously empty modules.
- Built and inspected the wheel; secrets, IFC files and cache are excluded.
- Stopped the three sandbox-only test processes that hung on Windows async sockets.
- Future panel/routing phases remain intentionally unavailable; preview utilities
  are implemented but never presented as verified electrical design.
