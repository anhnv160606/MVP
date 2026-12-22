# Session handoff

Các phiên trước 2026-12-16 (Agent tự xây, F000–F051): `docs/archive/session-handoff-agent.md`.

## M11 — Form sửa cho tủ, mạch, tuyến, tiết diện → `in_progress` — 2026-12-22

### Quyết định (người dùng)
- Làm M11 trước M07; duyệt phương án trước khi code. Chỉ chạy test của feature, không chạy integration/e2e.
- Xóa tủ: mạch và tủ con chuyển về tủ cấp nguồn. Xóa mạch: thiết bị thành chưa gán (`DEVICE_UNASSIGNED`) cho tới khi gán lại hoặc chạy lại.

### Đã hoàn thành
- **Form ở backend** (`EntityForm`, `POST …/draft/form` nhận thêm `entity_type`): `PanelForms` (`tools/phase2/panel_form.py`), `RoutingForms` (`tools/phase3/routing_form.py`), `SizingForms` (`tools/phase3/sizing_form.py`). Mỗi lớp có `form()` và `operations()` (đổi thao tác gọn thành thao tác chuẩn); `PanelsEditor`, `RoutingEditor`, `SizingEditor` gọi chúng khi `actor="engineer"`. Bảng trường: `docs/architecture.md` §8.3.1.
- **Dịch vụ bản nháp**: xóa tủ dồn mạch về tủ cấp nguồn (`_detach_panel`); tên feeder tự đổi theo tên tủ; engine giữ số pha tủ tầng kỹ sư đã khóa (`engines/panels/plan.py`).
- **Lỗi có sẵn đã sửa**: kỹ sư sửa lại hoặc xóa trường chính mình đã khóa thì bị `LOCK_CONFLICT` chặn duyệt (panels, routing).
- **Workbench**: nút Sửa/Xóa/Thêm mạch ở bảng thông tin, Thêm tủ trên mặt bằng, Sửa/Xóa/Thêm ở tab Review, "Chọn cáp, CB" từ tuyến. Form có thêm danh sách đổi thứ tự và danh sách điểm (bấm mặt bằng để thêm).

### Đổi test có sẵn (kèm lý do)
- `tests/integration/api/test_device_edit_routes.py`: `routing/draft/form` khi chưa có draft trả `404`, không còn `409 no_form`, vì routing đã có form. **Chưa chạy lại.**

Form sửa theo trường (`#edit-form`, `editableFields()`) đã bỏ vì form mới thay nó ở mọi stage:
- `tests/unit/api/test_frontend_ui.py`: ca hồi quy "chưa có bản nháp" chuyển từ `editableFields` sang `sectionActions`.
- `tests/e2e/test_frontend_smoke.py`: `fields` lấy từ `contentFields`; phần tử phải có đổi từ `edit-form` sang `draft-add`. **Chưa chạy lại** file e2e này.

### Kiểm chứng
- Test mới: `test_panel_form.py`, `test_sizing_form.py`, `test_routing_form.py`, `test_entity_form_routes.py` (API → Editor → form, backend giả), `test_entity_forms_ui.py` (khóa, hoàn tác, giá trị sai bị từ chối, chạy lại engine vẫn giữ tủ và mạch kỹ sư thêm).
- Chạy `tests/unit/{tools,workflow,api}`, ruff, mypy, `validate_feature_list.py`, `check-architecture.sh`: đạt. **Chưa chạy** toàn bộ unit (`check.sh`), integration, e2e.
- Edge headless trên máy chủ thử trong bộ nhớ (giao diện và dịch vụ bản nháp thật, dữ liệu giả, không nối Supabase): thêm tủ bằng cách bấm mặt bằng, thêm mạch, xóa tủ, đổi trục, đổi thứ tự, thêm điểm đi qua, đổi cáp, hoàn tác/làm lại.

### Còn lại / rủi ro
1. Chưa thử trên project thật. Đường API → Editor → form mới chạy với backend giả, chưa chạy cùng Supabase và IFC thật.
2. Chạy lại stage panels có thể dựng lại tủ tầng kỹ sư đã xóa, tùy kiểu tủ; hộp xác nhận xóa có nói rõ.
3. Thêm mạch dự phòng (không thiết bị) xong thì cột phải về hướng dẫn chung thay vì mở mạch vừa thêm; mạch vẫn được lưu.

### File đã sửa
- Mới: ba file `*_form.py` và năm file test ở trên.
- Sửa: `contracts/editing.py`, `engines/panels/{main_panel,plan}.py`, `tools/phase2/panel_drafts.py`, `tools/phase3/routing_drafts.py`, `workflow/{orchestrator,runtime,runtime_panels,runtime_routing,runtime_sizing}.py`, `api/routes/stages.py`, `api/static/{app,plan,ui,entity_form}.js`, `api/static/{index.html,styles.css}`, ba file test nêu trên, `docs/architecture.md`, `plugin/skills/design-panels/SKILL.md`, `feature_list.json`, `sprint-contract.md`.

## M23 — Đi tuyến trên IFC Revit thật, kỹ sư chọn trục, tuyến nét đứt 2D, cáp 3D → `in_progress` — 2026-12-22

### Quyết định (người dùng)
- `tests/fixtures/ctr_tran_gia.ifc` (người dùng thêm) đã có trần giả.
- Tường có phòng ở hai phía là tường trong, dù IFC ghi `IsExternal=True` (Revit gắn cờ này cho mọi tường).
- Trục đứng: engine gợi ý mọi ứng viên, kỹ sư chọn một trục và khóa cứng. Sau routing, mặt bằng vẽ tuyến bằng nét đứt (theo ảnh mẫu).
- Sizing giữ nguyên engine; sau sizing, tab 3D phải hiện đủ cáp. Sau 4 phase phải có toàn bộ cấp điện và chiếu sáng; điện nhẹ, nối đất, chống sét làm sau.
- Người dùng cho phép tự làm hết trong lượt (không thể can thiệp khoảng 3 giờ), nên các quyết định dưới đây không chờ duyệt.

### Đã hoàn thành
- **Đồ thị đi tuyến** (`engines/routing/graph.py`):
  - `infer_internal_walls()` bỏ cờ ngoài cho tường có phòng hai phía.
  - Vùng sàn không có IfcSpace (hành lang, cầu thang, khe giữa phòng ≤ `UNMODELED_GAP_M`) thành lưới suy ra (`_add_unmodeled`).
  - Cạnh xuyên qua tường kép (`_double_crossings`) và qua biên mở giữa hai phòng không có tường (`_open_crossings`).
  - Mặt phẳng đi tuyến hạ xuống dưới đáy dầm (`_under_beams`), không thấp hơn trần.
  - Thiết bị bị cửa sổ hoặc cột chặn thì đi vòng âm tường dọc tường chứa nó (`_detour`); vật cản chứa chính điểm thiết bị được miễn (`exempt`).
  - Phiên bản đồ thị mang `algorithm: "m23"`.
- **Ứng viên trục** (`engines/routing/risers.py`): dùng tường đã suy ra; điểm trục dịch ra khỏi hình chiếu dầm/cột (`RISER_NUDGE_STEPS`).
- **Contract và bản nháp:**
  - `RoutingPayload.riser_candidates` (section `riser_candidates`).
  - `ErrorCode.RISER_UNCONFIRMED`: warning khi feeder đi qua trục chưa khóa `riser_id`.
  - `RoutingDraftService.compute()` lưu ứng viên, cảnh báo trục và issue của đồ thị.
- **Workbench:**
  - Tuyến nét đứt (`.route` dùng `stroke-dasharray 7 4`). Ứng viên trục hiện mờ, trục chưa khóa hiện vàng, trục đã khóa có chấm khóa. Nút "Chọn trục này và khóa" / "Khóa trục này" gửi `riserLockOps()` (`api/static/ui.js`) qua `POST /stages/routing/draft/operations`.
  - Tab 3D có công tắc "Cáp" (`cableBoxes()`, `drawCables()`); bấm cáp hiện mã cáp và CB từ section `lines` của bản nháp sizing.
  - Nhìn từ trên với mặt cắt: cáp của tầng đang cắt được hạ xuống ngay dưới mặt cắt và vẽ đè (`cableFlatten()`). Không có bước này thì trần giả và mặt cắt che hết cáp.
- **Tài liệu:**
  - `docs/architecture.md` §12.3 (mục 1, 2, 3, 5, 9, dịch điểm trục), §12.4 (chọn/khóa trục), §8.5 (`RISER_UNCONFIRMED`), §17 Workbench mục 5–6 (nét đứt, cáp 3D).
  - Skill `plugin/skills/design-routing/SKILL.md` thêm `riser_candidates` và `RISER_UNCONFIRMED`: host AI không được khóa thay kỹ sư.

### Đổi test có sẵn (kèm lý do)
Quy tắc tường trong mới là quyết định của người dùng, nên các fixture từng cô lập phòng bằng "tường ngoài" không còn cô lập được. Tôi sửa fixture, không nới điều kiện kiểm:
- `test_routing_graph.py`:
  - Test xuyên tường đổi tên thành `test_crossing_above_door_and_through_shared_wall_flagged_external`, giờ mong cả W_AB và W_AC.
  - Dầm trong test hạ mặt phẳng dời sang x 2,5–2,7, để không chặn đèn.
- `test_risers.py`: phòng R3 dời xa hơn 3 m, có tường riêng.
- `test_route_circuits.py`: phòng X dời xa, có tường WX.

### Kiểm chứng
- `bash scripts/check.sh` đạt (994 unit test); `bash scripts/check-architecture.sh` đạt (0 vi phạm). **Không chạy integration và e2e.**
- Test mới:
  - `test_wall_with_space_on_one_side_keeps_external_flag`
  - `test_unmodeled_gap_and_open_boundary_become_routable`
  - `test_route_plane_drops_under_beam_when_ceiling_allows`
  - `test_device_under_window_detours_along_its_wall`
  - `test_double_wall_between_rooms_is_crossed_through_both_walls`
  - `test_wall_candidate_axis_moves_out_of_beam_footprint`
  - `test_candidates_are_saved_and_engine_riser_warns_until_engineer_locks`
  - 5 test JS trong `tests/unit/api/test_riser_cable_ui.py`
- **Chạy thử chỉ đọc** trên `ctr_tran_gia.ifc`, dùng thiết bị và tủ đã duyệt của project chính `test5`:
  - Không ghi gì lên Supabase. Thiết bị gắn trần còn z cũ của `ctr.ifc` nên được hạ về trần trong bộ nhớ, để mô phỏng việc chạy lại devices.
  - Đồ thị: từ 90 mảnh rời còn 1 thành phần mỗi tầng (bể nước tách riêng). z đi tuyến: TẦNG 1 là 2,8 m, TẦNG 2 là 6,1 m.
  - Kết quả: 19/19 mạch có tuyến; feeder TĐT → TĐ-TẦNG 2 đi qua trục `6bcd3f58…`. Sizing ra 20 tuyến cáp (1,5 / 2,5 / 4 / 16 mm²) sau 2 vòng lặp.
- **Edge headless trên Workbench chỉ đọc** (app thật, middleware chặn mọi lệnh ghi, bản nháp devices/routing/sizing tính trong bộ nhớ):
  - Mặt bằng: TẦNG 1 có 12 tuyến, TẦNG 2 có 9 tuyến, nét đứt.
  - Bấm trục → "Engine chọn tạm, chưa khóa" kèm nút khóa.
  - 3D: "Cáp 20"; nhìn từ trên cắt ở TẦNG 1 thấy đủ cáp.
  - Ảnh ở `out/m23/` (không commit).
  - Lỗi `setPointerCapture` trong log đến từ sự kiện chuột giả của script, không phải lỗi app.

### Còn lại / rủi ro
1. **Phải chạy lại stage devices** trên project dùng `ctr_tran_gia.ifc` (hoặc tạo project mới). Đèn đặt theo `ctr.ifc` cũ nằm ở z 3,13, cao hơn trần giả, nên sẽ `NO_ROUTE`.
2. Dữ liệu playbook còn thiếu (`PLAYBOOK_MISSING_DATA`, phải bổ sung trên project chính, cần người dùng cho phép):
   - MCB-1P-32A chưa có đường cong và ngưỡng cắt tức thời.
   - Bảng `mang_cap` chưa có mục `trunking` cho kiểu lắp `embedded_wall`, dùng cho đoạn trục trong rãnh tường.
3. Feeder "Nguồn → TĐT" chưa có điểm đấu nối nguồn trên đồ thị, nên báo `NO_ROUTE` warning và cáp vào nhà chưa được sizing.
4. `ctr_tran_gia.ifc` chỉ ra **một** ứng viên trục, nên kỹ sư chưa có gì để so sánh.
5. Chưa chạy integration/e2e; chưa thử bấm khóa trục thật, vì lượt thử chỉ đọc.
6. Phần MCP của M22 vẫn hoãn.

### File đã sửa
- Mới: `tests/unit/api/test_riser_cable_ui.py`. Fixture `tests/fixtures/ctr_tran_gia.ifc` do người dùng thêm.
- Sửa:
  - Engine và contract: `engines/routing/graph.py`, `engines/routing/risers.py`, `contracts/routing.py`, `contracts/common.py`, `tools/phase3/routing_drafts.py`
  - Workbench: `api/static/{index.html,plan.js,styles.css,ui.js,viewer3d.js,viewer3d_logic.js}`
  - Test: `tests/unit/engines/{test_routing_graph,test_risers,test_route_circuits}.py`, `tests/unit/workflow/test_routing_run.py`
  - Tài liệu và theo dõi: `docs/architecture.md`, `plugin/skills/design-routing/SKILL.md`, `feature_list.json`, `sprint-contract.md`, `session-handoff.md`

## M22 — Đi tuyến chạy bằng engine, không LLM → `in_progress` — 2026-12-21

### Đã hoàn thành
- Người dùng duyệt kế hoạch: engine tự chọn trục (ứng viên đứng đầu), kỹ sư bấm Chạy, chỉ unit test; **phần MCP chưa làm** (giữ nguyên `TOOLSETS[routing]` và skill `design-routing`).
- `engines/routing/run.py` (mới, hàm thuần): `assign_risers()` nhóm feeder theo trục (feeder khác tầng → ứng viên đứng đầu; trục kỹ sư khóa được giữ), `routable_circuits()`, `locked_orders()` (stops/via kỹ sư khóa).
- `RoutingDraftService.compute()`/`routing_run()` (`tools/phase3/routing_drafts.py`): đi tuyến feeder theo nhóm trục + mạch nhánh một lượt, giữ `kind` ống/máng đã khóa, lưu draft `created_by="system"`; trùng bản mới nhất thì không lưu. `stamp()` giữ `origin` của thực thể kỹ sư đã khóa khi engine đi lại. `_save()` nhận thêm issue (cảnh báo trục).
- Contract `RoutingRunOutput` (`contracts/routing.py`).
- `RoutingRunner` (`workflow/runtime_routing.py`), đăng ký trong `api/app.py`: Workbench không còn `409 no_runner`. Thiếu tham số → `TransitionError(PLAYBOOK_MISSING_DATA)`.
- Workbench: ẩn ô feedback AI ở stage routing (`api/static/app.js`).
- Tài liệu: `docs/architecture.md` §12.1, §12.4 (mục "Chạy stage routing bằng engine"), `docs/mcp-architecture.md` §4.

### Còn lại
1. Chưa chạy integration, e2e (theo lựa chọn người dùng); chưa thử trên Workbench với IFC thật. `tests/integration/phase3/test_route_feeders.py` cho thấy `ctr.ifc` không có ứng viên trục → feeder giữa tầng sẽ `NO_ROUTE` và bản nháp không duyệt được cho tới khi có cách chọn/khai báo trục.
2. Phần MCP: thu hẹp `TOOLSETS[routing]` về `routing_get_draft`/`routing_modify_draft`, viết lại skill `design-routing` (cùng thay đổi), cập nhật `docs/mcp-architecture.md` §5.
3. Phương án tủ đổi làm mất mạch có route kỹ sư đã khóa → kiểm tra khóa báo `LOCK_CONFLICT` mà kỹ sư không còn thực thể để mở khóa; chưa xử lý.
4. Duyệt panels khi routing đang `STALE` sẽ tự đối soát bằng runner này (§5.4); không tự chạy routing lần đầu.

### Quyết định khi làm (kèm lý do)
- Trục chỉ cần khi có feeder nối hai tủ khác tầng; cảnh báo "không có ứng viên trục" chỉ gắn vào bản nháp trong trường hợp đó, để nhà một tầng không bị cảnh báo thừa.
- Stops kỹ sư khóa nhưng không còn khớp thiết bị của mạch: engine tự xếp lại thay vì dừng, để lượt chạy vẫn ra bản nháp; `LOCK_CONFLICT` cho kỹ sư thấy.
- Test `tests/unit/api/test_main_panel_ui.py` đọc đúng chuỗi điều kiện ẩn feedback; viết điều kiện mới theo cùng dạng thay vì sửa test.

### Kiểm chứng
- `tests/unit/workflow/test_routing_run.py` (10 test): chọn ứng viên đứng đầu và lưu draft rule, chạy lại không tạo version, khóa stops/riser_id/kind được giữ, không có ứng viên → `NO_ROUTE` error, nhà một tầng không cần trục, thiếu tham số, runner.
- `bash scripts/check.sh` đạt (982 unit test); `bash scripts/check-architecture.sh` đạt (0 vi phạm).

### File đã sửa
- Mới: `engines/routing/run.py`, `tests/unit/workflow/test_routing_run.py`
- Sửa: `contracts/routing.py`, `tools/phase3/routing_drafts.py`, `workflow/runtime_routing.py`, `api/app.py`, `api/static/app.js`, `docs/architecture.md`, `docs/mcp-architecture.md`, `feature_list.json`, `sprint-contract.md`, `session-handoff.md`

## M21 — Tab SLD vẽ trên trình duyệt và lớp phân mạch trên mặt bằng → `in_progress` — 2026-12-19

### Đã hoàn thành
- Người dùng duyệt kế hoạch: SLD chỉ xem + nút "Xem trên mặt bằng"; lớp phân mạch vẽ cung nối như ảnh mẫu; thông tin mạch chỉ đọc. Sau lượt đầu (hiển thị file SVG máy chủ), người dùng giữ nội dung SLD nhưng yêu cầu đổi cách hiển thị: vẽ trên trình duyệt, nền tối, cây tủ theo tầng/phòng như ảnh mẫu, SLD từng tủ thanh cái ngang.
- `sld/renderer.py`: `_Svg.open_group()/close_group()` gắn `data-kind`/`data-ref` cho tủ, mạch, nhóm RCD, feeder; `data-page-id`/`data-panel-id` ở gốc. Hình in không đổi. (Tab SLD không còn đọc file này nhưng giữ lại vì đã có test, tiện cho MCP App M09.)
- Tab "Sơ đồ SLD": `api/static/sld_layout.js` (bố cục thuần) + `api/static/sld.js` (vẽ, chọn, thu phóng, công tắc Kết quả Tiết diện). Cây tủ: dải theo tầng, cột theo phòng, cáp trục có màu, lên tầng đi trục đứng lề trái; bấm đúp tủ mở SLD tủ. SLD tủ: thanh cái ngang, mạch dọc, thẻ giá trị, cụm RCD nét đứt.
- Lớp "Phân mạch" trên mặt bằng (`ui.js::circuitSchematic()`, `plan.js::drawCircuit()`), thông tin mạch/RCD/cáp trục, `plan.focus()`, `plan.showEntity()`.
- Bỏ ảnh SLD trong tab Review (danh sách artifact, Tải, Render lại giữ nguyên).

### Còn lại
1. Chưa thử trên Workbench với dữ liệu thật; chỉ chụp Chrome headless một trang thử (dữ liệu mẫu 3 tầng, 4 tủ, 27 mạch, RCCB chung và RCBO, có/không Tiết diện).
2. Integration, e2e chưa chạy (quy tắc việc giao diện). `tests/e2e/test_frontend_smoke.py` đổi marker `id="sld-viewer"` → `id="sld-canvas"`; chưa chạy.
3. Feeder đi xuống tầng dưới (tủ cấp ở tầng trên) vẫn đi thẳng, có thể cắt qua hộp tủ ở tầng giữa; nhà phố thường không có.

### Quyết định khi làm (kèm lý do)
- Vẽ SLD trên trình duyệt từ bản nháp (người dùng chọn): luôn khớp bản nháp đang mở, bấm/hover mượt. Định dạng số giống `sld/renderer.py`; hai nơi phải sửa cùng nhau nếu đổi nội dung.
- Lượt đầu có làm sạch SVG (`cleanSvgTree`, `pickSldVersion`…) để chèn file máy chủ vào DOM; đã gỡ cùng test của chúng khi chuyển sang vẽ trên trình duyệt (không còn chèn markup).
- Màu mạch/cáp trục chỉ để hiển thị, theo thứ tự ổn định; không phải giá trị kỹ thuật.

### Kiểm chứng
- `bash scripts/check.sh` đạt (972 unit test); `bash scripts/check-architecture.sh` đạt.
- Test mới: `tests/unit/sld/test_renderer.py::test_every_entity_has_one_clickable_group_with_its_id`, `::test_entity_ids_are_escaped_and_output_stays_deterministic`, `tests/unit/api/test_circuit_layer_ui.py` (6 test), `tests/unit/api/test_sld_layout_ui.py` (5 test).

### File đã sửa
- `sld/renderer.py`, `api/static/{index.html,app.js,plan.js,ui.js,styles.css}`, mới `api/static/sld.js`, `api/static/sld_layout.js`
- `tests/unit/sld/test_renderer.py`, mới `tests/unit/api/test_circuit_layer_ui.py`, `tests/unit/api/test_sld_layout_ui.py`, `tests/e2e/test_frontend_smoke.py`
- `docs/architecture.md`, `feature_list.json`, `sprint-contract.md`, `session-handoff.md`

## Sửa lỗi CI Linux: thông tầng PHÒNG KHÁCH (M19) — 2026-12-19

### Đã hoàn thành
- CI GitHub (ubuntu) lỗi 3 test: `test_ctr_living_room_void`, `test_no_ceiling_device_floats_in_the_void`, `test_engineer_light_in_the_void_snaps_to_the_real_roof`; Windows đạt.
- Nguyên nhân: tấm sàn mái `2anei3VCfBdhRQfWbGeEzZ` (z 6,48) có mặt trên và mặt dưới chiếu trùng khít. `shapely.union_all` bằng số thực thuần cho 80,46 m² trên Windows nhưng 51,65 m² trên Linux (cùng lưới, cùng shapely 2.2.0 / GEOS 3.14.1) → mất phần che PHÒNG KHÁCH.
- Sửa `CoverMesh` (`ifc_engine/ceiling.py`): ba lần `union_all` dùng `grid_size=GRID_M` (1e-6 m, dung sai hình học). Kết quả 80,457 m² trên cả hai hệ.
- Kiểm chứng: `bash scripts/check.sh` đạt trên Windows (959 passed); `tests/unit` trên WSL Ubuntu 930 passed, 29 skipped (test UI cần `node`, WSL chưa cài); `check-architecture.sh` đạt.

### Còn lại
- `ifc_engine/floor_plan.py` cũng ghép hình bằng `union_all`; chưa rà xem có rủi ro tương tự.

### File đã sửa
- `ifc_engine/ceiling.py`, `session-handoff.md`

## M20 — Tủ điện và phân mạch chạy bằng engine → `in_progress` — 2026-12-18

Người dùng gọi feature này là M19; số đó đã dùng cho thông tầng nên thành M20. M05 thu hẹp còn đọc, giải thích, sửa nhỏ qua MCP.

### Đã hoàn thành
- Tài liệu, contract, engine, runner, API, toolset, skill `design-panels`. Cách hoạt động: `docs/architecture.md` §11.1.
- API: `POST .../stages/panels/main-panel` (đặt/dời tủ tổng, `dry_run` chỉ kiểm tra); `POST .../stages/panels/run` nhận `panel_tree_mode`.
- Migration `20261220000000_panel_tree_params.sql`, **chỉ áp lên project test**: ba ngưỡng chia tủ và chín dòng nhận diện loại phòng.

- Giao diện Workbench theo cách làm người dùng đã duyệt: nút "Đặt tủ tổng"/"Dời tủ tổng" trên mặt bằng, Lắp âm / Lắp nổi, kiểm từng lần bấm bằng `dry_run` (hình tủ xanh/đỏ, số cm thiếu), "Lưu vị trí"; ô "Kiểu tủ" cạnh nút Chạy, Chạy bị khóa khi chưa có tủ tổng; khung lý do chia tủ và báo bản nháp cũ. Stage `panels` bỏ ô feedback cho AI. Test `tests/unit/api/test_main_panel_ui.py`.
- Công suất ổ cắm (người dùng chọn 2026-12-18): `tham_so_thiet_ke` `CONG_SUAT_O_CAM_DON_W` = 144, `CONG_SUAT_O_CAM_DOI_W` = 300 (migration `20261221000000_outlet_power_params.sql`, **chỉ áp lên project test**). Ổ chuyên dụng thiếu công suất lấy `lua_chon_khao_sat.cong_suat_w` của thiết bị qua `thiet_bi_cap_dien.nguon_yeu_cau` (`device_power()`, `tools/phase2/panel_context.py`; nguồn ghi ở `LoadDevice.p_w_source`). `ctr.ifc` giờ ra bản nháp hợp lệ; nguồn 3 pha lệch 1,1% (tủ tổng) và 6,7% (tủ tầng 2).

### Còn lại
1. Chưa thử giao diện trên trình duyệt thật (chỉ unit test logic và kiểm tra nối dây trong trang).
2. Integration và e2e chưa chạy (theo yêu cầu người dùng). Migration hai file M20 chưa áp lên project chính.
3. Engine thiết bị chỉ chép công suất sang ổ chuyên dụng khi khớp yêu cầu bảng hỏi; phân mạch đã tự lấy bù, nhưng bảng thiết bị vẫn để trống.
4. Lần bấm đầu trên IFC lớn mất khoảng 24 giây; chưa có bước đọc trước hình khi bấm nút.

### Quyết định khi làm (kèm lý do)
- Vị trí tủ tổng trước lần chạy đầu là một bản nháp chỉ có tủ tổng đã khóa, để dùng lại phiên bản, khóa, hoàn tác.
- Bản nháp có tủ tổng bị dời sau khi chạy mang lỗi chặn duyệt cho tới khi chạy lại.
- Bổ sung nhận diện phòng WC, phòng thờ, sân thượng…: playbook trước đây chỉ nhận ra hộp kỹ thuật và cầu thang, và tên loại phòng ghi khác dạng với bộ đọc IFC, nên luật tách mạch WC và cấm đặt tủ trong WC không bao giờ khớp. Chuẩn hóa nhãn mới làm ở ngữ cảnh `panels`; quy tắc đi tuyến theo phòng (`space:Nhà vệ sinh`) vẫn lệch nhãn.
- Mạch chưa biết công suất được rải đều ba pha. Thiết kế ban đầu không nói tới; nếu không làm thì mọi mạch ổ cắm dồn vào một pha.
- Kỹ sư sửa một mạch không còn làm các mạch đổi pha theo bị coi là "do kỹ sư sửa", nếu không lần chạy lại sẽ giữ cứng chúng.
- Nội thất áp tường và tủ khác cùng tầng là vật cản, áp dụng cả trong `validate_panel_plan`; thêm kiểm tra tủ chạm trần.

### Test đổi hoặc xóa
- Xóa `tools/phase2/panel_plan_builder.py` và `test_panel_plan_builder.py` (F043: AI chọn cây tủ) theo quyết định mới.
- `test_room_larger_than_limit_is_split_per_device`: 5 + 1 thành 3 + 3, vì quy tắc mới chia đều.
- `test_host_driven_stages_are_refused_from_workbench` (integration) đổi thành `test_panels_refuse_to_run_without_a_main_panel`; **chưa chạy**.

### Kiểm chứng
- `check.sh` (955 unit test) và `check-architecture.sh` đạt. Chưa chạy integration và e2e.
- Thử API thật với kho dữ liệu giả trên `Ifc4_SampleHouse.ifc`: chưa có tủ thì 409, đặt, chạy, dời, duyệt bị chặn, hoàn tác, chạy lại đều đúng. Đối soát sau khi duyệt lại `devices` mới có unit test của hàm gán, chưa thử cả luồng.
- `ctr.ifc` (107 thiết bị, bảng hỏi thử): 22 mạch, 2 tủ; chạy lần hai giống hệt.

### Hiệu năng (`ctr.ifc`)
- Kiểm điểm bấm lần đầu 24 giây (đọc hình cửa), các lần sau 0,5 giây.
- Chạy engine lần đầu khoảng 100 giây, gần hết là đọc hình hai tầng; các lần sau dưới 1 giây nhờ cache.

### File chính
- Mới: `engines/circuits/split.py`, `engines/topology/tree.py`, `engines/panels/*`, migration trên, `tests/unit/engines/{plan_fixture,test_split,test_panel_tree,test_panel_plan,test_attach_devices}.py`, `tests/unit/workflow/test_panels_run.py`.
- Sửa: `api/static/{index.html,app.js,plan.js,ui.js,styles.css}`, `tests/unit/api/test_main_panel_ui.py` (mới), `supabase/migrations/20261221000000_outlet_power_params.sql` (mới), `contracts/panels.py`, `engines/{circuits,location,topology,validation}/*`, `ifc_engine/floor_plan.py`, `tools/phase2/{panel_context,panel_drafts,panel_location}.py`, `workflow/{orchestrator,pipeline,runtime_panels}.py`, `api/routes/stages.py`, skill, tài liệu.

## M19 — Nhận ra thông tầng → `in_progress` — 2026-12-18

### Quyết định (người dùng)
- Vùng thông tầng mặc định để trống kèm cảnh báo. Đèn hắt tường, đèn thả và đi dây tránh thông tầng làm sau.

### Đã hoàn thành
- Đọc IFC chia mỗi phòng thành vùng trần, thông tầng, hở trời; engine đèn, máy gắn trần, điểm chờ gắn trần, form kỹ sư và bộ kiểm tra dùng vùng trần. Cách hoạt động: `docs/architecture.md` §9.3 và §10.5.
- Migration `20261219000000_void_area_param.sql` (lỗ sàn từ 0,5 m² mới là thông tầng; giá trị giả định), **chỉ áp lên project test**. Thiếu tham số thì mọi lỗ sàn đều là thông tầng.

### Kiểm chứng
- `check.sh` và `check-architecture.sh` đạt.
- Integration: 79 đạt, 1 bỏ qua, 3 lỗi có từ trước M12 (`test_questionnaire_api_flow`, `test_assumed_values_are_flagged`, `test_snapshot_reads_migrated_playbook`). Vì vậy không chạy e2e.
- Chưa thử trên trình duyệt.

### Hiệu năng
- Chia vùng trần cho mọi phòng của `ctr.ifc`: khoảng 0,02 giây.
- Cả lượt bốn engine trên `ctr.ifc` mất khoảng 2 phút; bản trước M19 cũng vậy (127 giây). Chưa tối ưu.

### Còn lại / rủi ro
- Đi tuyến vẫn dùng một mặt phẳng mỗi tầng nên dây có thể cắt qua thông tầng: cần feature riêng.
- Bản nháp cũ có đèn trong thông tầng sẽ báo lỗi khi kiểm tra lại; chạy lại engine là hết, trừ đèn kỹ sư đã khóa.
- Đèn thả kỹ sư tự đặt thấp hơn mặt che trong thông tầng cũng bị báo lỗi, vì chưa có loại đèn thả.
- Phòng vẽ bằng một `IfcSpace` cao suốt hai tầng, không có sàn che một phần, thì chưa được nhận là thông tầng.

### File chính
- Mới: `ifc_engine/ceiling.py`, `engines/ceiling.py`, migration trên, ba file test M19.
- Sửa: `contracts/{project,lighting,common}.py`, `ifc_engine/{reader,shapes/pose}.py`, `engines/{lighting/lumen,validation/placements,devices/appliance_plan,terminals/points}.py`, `tools/phase0/ifc_inspect.py`, `tools/phase1/{room_tools,device_form,lighting_tools,placement_drafts}.py`, tài liệu.

## M18 đợt 2 — Hình 3D đèn, hộp nối, cầu dao, tủ điện và CB → `in_progress` — 2026-12-17

### Quyết định (người dùng)
- Người dùng không có Revit, nên bỏ bước chờ thử Revit và làm tiếp đợt 2.
- Cánh tủ âm tường nhô khỏi mặt tường 1 cm, chỉ đổi hình (`front_shift_m()`).
- Thu nhỏ chấm màu: 7 px thay vì 12 px, chỉ hiện khi thiết bị nhỏ hơn 8 px trên màn hình thay vì 16 px.

### Đã hoàn thành
- Hình cho đèn âm trần và ốp trần, hộp nối và điểm chờ (tường, trần), cầu dao cách ly, tủ điện có CB bên trong; giống nhau ở tab 3D và IFC. Cách hoạt động: `docs/architecture.md` §6.5.
- Migration `20261218000000_luminaire_shape.sql`, **chỉ áp lên project test**. Chiều cao đèn (0,05 m âm trần, 0,04 m ốp trần) là giả định thêm, ngoài các đường kính người dùng đã duyệt.

### Kiểm chứng
- `check.sh` và `check-architecture.sh` đạt. Không chạy integration và e2e.
- Đổi test có sẵn: hai test tủ đo hộp bao thay vì đọc `IfcExtrudedAreaSolid`; `test_only_allowed_geometry` soi cả hình bên trong `IfcMappedItem`; hai test hash snapshot cũ bỏ ba trường mới của đèn khi dựng lại bản cũ (trường để trống không vào hash).
- Edge headless, project test, dự án tạm từ `ctr.ifc` (đã dọn). Tủ, CB và cầu dao là **dữ liệu thử**: nạp thẳng bản nháp `panels` và `sizing`, chưa đi qua luồng duyệt thật.
- File ở `out/m18/` (không commit): `ctr-dot2.ifc`, `bien-the-dot2.png`, `web-*.png`.

### Hiệu năng (`ctr.ifc`, 107 thiết bị, 3 tủ, 28 CB)
| | Trước | Sau |
|---|---|---|
| IFC đã gộp, chỉ thiết bị | 56.207 KB | 56.296 KB |
| IFC đã gộp, thêm tủ và CB | — | 56.401 KB |
| Khung hình tab 3D, trung vị hai lần đo | 16,5 và 27,6 ms | 19,3 và 21,1 ms |
| Lệnh vẽ mỗi khung | 293 | 703 |

### Còn lại / rủi ro
- **Chưa kiểm chứng trong Revit**, nhất là màu của hình dùng chung. Danh sách kiểm tra: `tests/acceptance/revit.md`.
- Tủ **âm tường**: thấy cánh, nhưng **không thấy CB qua ô kính**, vì tường trong IFC kiến trúc không bị khoét. Tủ sâu hơn khoảng 12 cm thì cả ô kính cũng nằm sau mặt tường.
- Project chính chưa có cột mới của `den_chieu_sang`: mọi đèn ở đó vẽ thành đèn ốp 0,3 m cho tới khi áp migration.
- Engine chưa đặt cầu dao cách ly; chỉ có khi kỹ sư tự thêm.
- Chấm màu nhỏ: khi nhìn từ trên, bấm 25 chấm trúng 24; hai công tắc sát nhau ở WC phải phóng gần mới bấm đúng.
- Lần thử cuối, mọi lệnh gọi server đều chậm thất thường (tới 17 giây, cả file tĩnh tới 14 giây) khi máy chỉ còn khoảng 0,8 GB RAM. `/device-shapes` mất 1,8–77 giây; trong lúc chờ, tab 3D hiện ký hiệu cũ.

### File chính
- Mới: `ifc_engine/shapes/cabinet.py`, `tools/phase2/panel_shapes.py`, `supabase/migrations/20261218000000_luminaire_shape.sql`, `tests/unit/ifc_engine/test_cabinet.py`.
- Sửa: `ifc_engine/shapes/{catalog,mesh,pose}.py`, `ifc_engine/writers/{devices,panels}.py`, `ifc_engine/layers.py`, `tools/phase1/{device_shapes,placement_apply}.py`, `workflow/runtime.py`, `contracts/playbook.py`, `database/playbook_store.py`, `api/static/viewer3d*.js`, test và tài liệu.

## M18 đợt 1 — Hình 3D ổ cắm, công tắc cho Workbench và IFC → `in_progress`, chờ thử Revit — 2026-12-17

### Quyết định (người dùng)
- Làm hai đợt. Đợt 1: nền tảng, ổ cắm, công tắc; **dừng để người dùng mở thử trong Revit**. Đợt 2: đèn, hộp nối/điểm chờ, cầu dao, tủ điện và CB trong tủ.
- Đợt 2 được thêm migration kiểu lắp và kích thước đèn (giả định: 9 W Ø0,11 m; 12 W Ø0,14 m; đèn ốp Ø0,30 m), chỉ áp lên project test.
- Hình gắn tường luôn áp phẳng tường dù kỹ sư nhập góc lệch; góc nhập vẫn lưu. Cánh tủ đóng, có ô kính mờ.

### Đã hoàn thành
- Thư viện `ifc_engine/shapes/`, ghi IFC, gộp màu, API `device-shapes`, tab 3D. Cách hoạt động: `docs/architecture.md` §6.5.

### Kiểm chứng
- `check.sh` và `check-architecture.sh` đạt. Không chạy integration và e2e.
- Edge headless trên project test, dự án tạm từ `ctr.ifc` (đã dọn): hình cận cảnh, chấm màu khi nhìn xa, bấm chọn, mặt cắt, nhìn từ trên, bật tắt, hoàn tác và làm lại.
- IFC: validator 0 lỗi hệ thống; gộp hai lần giống từng byte; lưới web và IFC trùng nhau trên cả 44 thiết bị.
- File và ảnh ở `out/m18/` (không commit): `ctr-dot1.ifc`, `bien-the-dot1.png`, `web-*.png`.

### Hiệu năng (`ctr.ifc`, 106 thiết bị)
| | Trước | Sau |
|---|---|---|
| Dung lượng IFC đã gộp | 56.204 KB | 56.262 KB |
| Khung hình tab 3D, trung vị | 16,6 ms | 16,6 ms |
| Lệnh vẽ mỗi khung | 289 | 480 |
| `GET /device-shapes`, lần đầu / lần sau | — | 9,6 s / 1,4 s |

### Còn lại / rủi ro
- **Chưa kiểm chứng trong Revit.** Chưa biết Revit có giữ màu khi nhiều thiết bị dùng chung hình không. Nếu mất màu thì ghi hình riêng cho từng thiết bị.
- 4 thiết bị của `ctr.ifc` có `position_m` nằm trong lòng tường 3–70 mm do biên phòng trong IFC; hình được dời ra mặt tường, dữ liệu không đổi.
- Model đã duyệt trước M18 không tự đổi hình. Lượt apply dở dang của code cũ, chạy tiếp bằng code mới, có thể xung đột SHA.
- Đợt 2: thêm trường vào contract `Luminaire` có thể làm snapshot playbook cũ không khớp revision (`database/playbook_store.py`); phải xử lý trước khi áp migration.

### File chính
- Mới: `ifc_engine/shapes/`, `ifc_engine/writers/shapes.py`, `tools/phase1/device_shapes.py`, `tests/unit/ifc_engine/test_shapes.py`.
- Sửa: `ifc_engine/{layers,merger,reader}.py`, `ifc_engine/writers/{common,devices}.py`, `tools/phase1/placement_apply.py`, `workflow/{runtime,orchestrator}.py`, `api/frontend.py`, `api/static/{viewer3d,viewer3d_logic}.js`, hai file test, `docs/architecture.md`, `tests/acceptance/revit.md`, `sprint-contract.md`, `feature_list.json`.

## M17 — Nội thất 2D như bản vẽ kiến trúc, ba chế độ hiển thị → `in_progress` — 2026-12-17

### Quyết định (người dùng)
- Thêm M17 vào hợp đồng sprint. Giữ nền tối ở cả ba chế độ. Chỉ thay đổi hiển thị, không thêm thư viện.

### Đã hoàn thành
- Nét chiếu và ký hiệu vẽ sẵn (`ifc_engine/plan_lines.py`), lớp `sanitary`/`kitchen`/`plant`, ba chế độ, ẩn nét khi thu nhỏ. Cách hoạt động: `docs/architecture.md` §16.2.
- Giường trong `ctr.ifc` có gối và tấm đầu giường trong mẫu 3D, nên cả ba giường xác định được hướng.

### Kiểm chứng
- Unit: `tests/unit/ifc_engine/test_plan_lines.py`, `tests/unit/api/test_plan_ui.py`. Chưa chạy integration và e2e (việc giao diện).
- `read_furniture()` trước và sau giống hệt trên cả hai file IFC mẫu; các trường cũ của mặt bằng không đổi, trừ `layer` của 11 phần tử được tách lớp.
- Edge headless trên project test, dự án tạm (đã dọn): zoom, kéo, bấm chọn, đổi chế độ, bật tắt lớp, thêm ổ cắm, kéo đèn, hoàn tác. Ảnh ở `out/m17/` (không commit).

### Hiệu năng
| | Trước | Sau |
|---|---|---|
| Dựng `ctr.ifc` (cùng phiên đo) | 148,4 s | 160,0 s, trong đó tính nét 10,5 s |
| Dựng `Ifc4_SampleHouse.ifc` | 6,6 s | 7,5 s |
| JSON mặt bằng `ctr.ifc` | 202 KB | 736 KB |
| JSON mặt bằng `Ifc4_SampleHouse.ifc` | 44 KB | 69 KB |

- Gọi API khi đã có cache, `ctr.ifc`: 0,6–0,8 s (gồm truy vấn trạng thái dự án). Zoom: trung vị 33 ms cho hai khung hình.

### Còn lại / rủi ro
- Mỗi dự án phải dựng lại mặt bằng một lần vì `FLOOR_PLAN_VERSION` lên 4. Mở mặt bằng `ctr.ifc` lần đầu **trong lúc stage devices đang chạy** mất hơn 5 phút do tranh CPU. Phần lớn thời gian dựng nằm ngoài phần tính nét, có từ trước M17.
- Mặt bàn bếp của `ctr.ifc` tên "Furniture Systems 5" nên nằm ở lớp "Đồ rời", không phải "Bếp".
- Chỉ thử trên Edge.

### File chính
- Mới: `ifc_engine/plan_lines.py`, `tests/unit/ifc_engine/test_plan_lines.py`.
- Sửa: `ifc_engine/floor_plan.py`, `api/frontend.py`, `api/static/{index.html,plan.js,ui.js,styles.css}`, `tests/unit/api/test_plan_ui.py`, `docs/{architecture,PRODUCT}.md`, `sprint-contract.md`, `feature_list.json`.

## M16 — Trình xem 3D có mặt cắt theo cao độ → `in_progress` — 2026-12-17

### Quyết định (người dùng)
- Tab "3D" riêng trong Workbench, dùng `@thatopen/components` và `components-front`; mặt bằng 2D giữ nguyên. Thay cho PR-63 cũ ("không cần trình xem 3D").
- Hiện kiến trúc và thiết bị, tủ của bản nháp; chỉ xem. Mặt bị cắt tô đặc, viền đậm.

### Đã hoàn thành
- `createViewer3d()` (`api/static/viewer3d.js`), logic thuần `viewer3d_logic.js`, route `GET /projects/{id}/architecture-ifc`. Cách hoạt động: `docs/architecture.md` §16.2 mục 6.
- Thư viện đóng gói sẵn trong `api/static/vendor/thatopen/` (khoảng 11 MB, phải commit cùng). Chạy Workbench không cần Node.
- fragments 3.6 có lỗi: `getCoordinationMatrix()` trả ma trận chưa điền cho lời gọi thứ hai cùng lúc. Code dùng `getCoordinates()`.

### Kiểm chứng
- Unit: `tests/unit/api/test_viewer3d_ui.py`. Chưa chạy integration và e2e (việc giao diện).
- Trình duyệt Edge, project `test5` (ctr.ifc) trên project test, chỉ đọc: thanh trượt, mũi tên, ô số, nút tầng, nhìn từ trên, bấm thiết bị, đổi project khi đang mở, không có request ra ngoài. 134 tường/cửa khớp mặt bằng 2D, lệch 0 m. IFC hỏng thì báo lỗi trong tab.
- `Ifc4_SampleHouse.ifc`: dựng được model; chưa thử với project thật của file này.

### Hiệu năng (ctr.ifc, 56 MB, card AMD tích hợp)
- Mở lần đầu 12–30 s; mở từ cache 2–7 s. Kéo mặt cắt: trung vị 17 ms mỗi khung hình, p95 17–34 ms.

### Còn lại / rủi ro
- Chưa thử tủ điện trong 3D bằng dữ liệu thật: `test5` chưa có tủ.
- Chưa thử trên Firefox, Chrome và máy không có WebGL.

### Đổi test (AGENTS.md §2)
- `test_frontend_ui.py`: thêm `encoding="utf-8"` khi đọc kết quả node. Test lỗi trên Windows nếu không đặt `PYTHONUTF8=1`; assertion giữ nguyên.

### File chính
- Mới: `frontend/viewer3d/`, `api/static/{viewer3d,viewer3d_logic}.js`, `api/static/vendor/thatopen/`, `tests/unit/api/test_viewer3d_ui.py`.
- Sửa: `api/frontend.py`, `api/static/{index.html,app.js,plan.js,styles.css,package.json}`, `.gitignore`, `docs/{PRODUCT,architecture}.md`, `sprint-contract.md`, `feature_list.json`.

## M12–M15 — Bốn engine đặt thiết bị trong một lượt chạy → `in_progress` — 2026-12-16

### Quyết định (người dùng)
- Bỏ engine thiết bị bổ sung (F051) đứng riêng; một lượt chạy: đèn → thiết bị điện → ổ chung → công tắc, lưu một version. AI không đặt thiết bị.
- Ổ của thiết bị tính vào số ổ mục tiêu; engine đặt mọi thiết bị trong bảng hỏi, thiếu mốc thì báo; công tắc WC ngoài cửa; đảo chiều chỉ cầu thang.
- Dàn nóng là thiết bị điện có liên kết với dàn lạnh; bình nóng lạnh có loại công tắc riêng.

### Đã hoàn thành
- Code, playbook, skill, tài liệu theo `docs/architecture.md` §10.14. Migration `20261217000000_one_run_engines.sql` đã áp lên project **test**, **chưa** áp project chính.
- Giả định mới (65 dòng) ở cuối `docs/playbook-assumptions.md`, kỹ sư cần rà.
- Sửa khi chạy ctr.ifc: ổ máy giặt đặt ở mặt tường phía máy (trước đó nằm trong BỂ); dàn nóng khác tầng vẫn vào tủ và mạch của dàn lạnh.

### Kiểm chứng
- `check.sh` đạt (761 unit), `check-architecture.sh` 0 vi phạm, e2e 1 passed.
- Integration `--run-cloud`: 79 passed, 1 skipped, **3 failed**, đều do test chưa cập nhật theo migration trước M12: `test_questionnaire_api_flow` (mã `load.TẢI-001` đã bỏ từ phiếu khảo sát), `test_assumed_values_are_flagged` (bảng `muc_khao_sat` chưa khai trong `CALC_TABLES`), `test_snapshot_reads_migrated_playbook` (mong 42 tham số; đã là 59 trước M12, nay 68). Chưa sửa vì ngoài phạm vi.
- Workbench + project test + ctr.ifc: chạy, sửa, chạy lại đạt. Dự án tạm đã dọn.
- Thời gian một lượt trên ctr.ifc: ~145 s, phần lớn là đọc hình học cửa từ IFC.

### Giao diện (2026-12-17, người dùng duyệt)
- Nhật ký ghi `Hệ thống:` thay cho `Agent:` (`describeEvent()` trong `api/static/ui.js`); ẩn `#feedback-form` ở stage devices (`renderStageBar()` trong `api/static/app.js`).
- Chưa có runner nào đọc `RunContext.feedback`, nên ô feedback cũng vô tác dụng ở các stage khác; xử lý ở M07.

### Đổi test (AGENTS.md §2)
- Test của `devices_get_room_brief`, `placement_upsert_room`, `switch_slots` bị bỏ hoặc viết lại vì chính các hàm đó đã gỡ theo kế hoạch.
- Sửa hai assertion số version ở `test_device_form.py` (một lượt chạy giờ lưu một version thay vì hai).

### Còn lại / rủi ro
- 3 test integration ở trên. Chưa có integration/e2e tự động riêng cho lượt chạy 4 engine; mới thử tay qua Workbench.
- ctr.ifc, cần kỹ sư xử lý: WC tầng 1 phía trong không có chỗ hợp lệ cho ổ cắm; 2 cầu thang không có `IfcSpace` nên chưa có đèn và công tắc đảo chiều; 3 công tắc không xác định được bên tay nắm.
- Chưa so với `1. DIEN_NUOC.dwg`; mặt bằng SVG để so ở `out/m12-m15/`.

### File chính
- Mới: `engines/devices/{supply_plan,outdoor_plan,switch_plan}.py`, `engines/lighting/groups.py`, `tools/phase1/engine_run.py`, migration ở trên, 5 file test.
- Sửa: `tools/phase1/{room_tools,placement_drafts,device_form,lighting_tools}.py`, `tools/phase2/panel_context.py`, `engines/{circuits,validation,terminals,questionnaire}`, `contracts/`, `ifc_engine/{reader,furniture}.py`, `workflow/`, `api/static/plan.js`.
- `.claude/launch.json`: thêm cấu hình `workbench`. Thay đổi `_axis_ends`/`_wall_axis` trong `ifc_engine/reader.py` và `test_wall_axis.py` là của người dùng.

## M00 — Chuyển repo sang hướng MCP → `in_progress` — 2026-12-16

### Quyết định
- Người dùng: không tự xây agent nữa. Dựng MCP server, đóng gói skill, cắm vào Claude và ChatGPT. Bài toán, playbook giữ nguyên.
- Coding Agent đề xuất, **chờ người dùng xác nhận**: duyệt chỉ ở Workbench (D3); một process, hai cổng; làm lát dọc M01–M03 rồi mới quyết đi tiếp; Claude trước, ChatGPT sau (D1). Xem `docs/implementation-plan.md`.

### Đã hoàn thành
- Xóa `llm/`, vòng lặp agent, prompt, trace, trang `/dev`, script đo token, file rác ở gốc repo và test tương ứng. Mọi file đã xóa đều lấy lại được từ commit `fdeb9e8`.
- `agent/` → `workflow/`. Prompt stage → `plugin/skills/` (5 skill; tên tool MCP trong đó là **dự kiến** cho tới M01–M05).
- Tài liệu mới: `docs/mcp-architecture.md`, `docs/implementation-plan.md`. `docs/architecture.md` bỏ phần Agent, giữ số mục vì code trích dẫn.
- Harness viết lại: `AGENTS.md`, `feature_list.json` (M00–M11), `sprint-contract.md`, rubric, checklist, `init.sh`, `check_architecture.py`, CI.

### Đổi quy tắc kiểm chứng (AGENTS.md §2)
- `check_architecture.py`: thêm tầng `workflow`, `mcp_server`; cấm SDK LLM ở mọi nơi; bắt thêm tool đặc quyền khai bằng decorator. Không nới quy tắc nào, baseline vẫn rỗng.
- Quy trình khởi động không còn bắt đọc hết `docs/architecture.md`, chỉ đọc mục liên quan.
- CI chạy `init.sh`, `check.sh`, `check-architecture.sh`, e2e thay cho ruff rút gọn và `pytest`. Chưa chạy thử trên GitHub.
- Xóa 8 file e2e nhiều stage dựa trên LLM giả lập. Trước khi sửa, 9 test e2e đã lỗi sẵn. Viết lại ở M03–M06 bằng client MCP giả lập.

### Kiểm chứng
- `check.sh` đạt, unit 717 passed. `check-architecture.sh` đạt, 0 vi phạm.
- Integration + e2e không cloud: 19 passed, 64 skipped, **1 failed** (test chập chờn có từ trước, xem dưới).
- **Chưa chạy**: `--run-cloud` (gồm `test_orchestrator_cloud.py` vừa sửa), Workbench trên trình duyệt, skill với host thật.

### Còn lại / rủi ro
- **Từ Workbench hiện chỉ chạy được devices (phần engine) và sizing.** Nút Chạy ở panels/routing báo lỗi có giải thích cho tới M05/M06. Pipeline đầy đủ không chạy được ở nhánh này.
- **Test chập chờn có từ trước**: `tests/integration/exports/test_export_build.py::test_export_build_writes_valid_model_and_csv_idempotently` lỗi 5/25 lần trên code gốc (cáp feeder `F1` thiếu `PanelName` trong pset; test lấy phần tử `IfcCableSegment` đầu tiên). Chưa rõ là lỗi test hay lỗi xuất IFC. Xử lý ở M06.
- Feature F034–F047, F051 vẫn thiếu integration/e2e; được phủ ở M03, M05, M07 (ghi trong `notes`).
- Migration `20261216000000_appliance_placement_rules.sql` chưa áp project chính.
- Bảng `agent_*` trên Supabase không còn code dùng; chưa drop.
- Chữ "Agent" còn trong Workbench: M07.

### File không commit (có từ trước, của người dùng)
- `ifc_engine/reader.py`, `tests/unit/phase0/test_wall_axis.py`, dwg, xlsx, `out/`, `.claude/`.
- `api/frontend.py`, `tests/unit/api/test_frontend_ui.py` có sẵn thay đổi no-cache của người dùng, nằm chung chỗ với phần bỏ `/dev` nên được commit kèm.
