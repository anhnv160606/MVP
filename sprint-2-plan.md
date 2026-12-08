# Plan Sprint 2 — Playbook, Phase 0–1 trên mô hình mới và layer IFC `devices`

> Lập ngày 2026-12-01, sau khi Sprint 1 (F000–F005) đạt `pass` (commit `46e2f46`). Không chứa code.
> Nguồn: `AGENTS.md`, `docs/architecture.md` (§6, §9, §10, §14, §17.2–17.3), `feature_list.json`, `session-handoff.md` (mục 2026-12-01), `sprint-1-plan.md`.
> Plan này **không** thay thế `sprint-contract.md`. Người dùng cần thay nội dung `sprint-contract.md` bằng §7 bên dưới (hoặc bản đã sửa) trước khi coding Agent bắt đầu. Khi plan và contract khác nhau, contract thắng.

## 0. Hiện trạng (đã kiểm chứng 2026-12-01)

| Kiểm tra | Kết quả |
|---|---|
| Sprint 1 | F000–F005 `pass`; unit 142, integration cloud 29 đạt; e2e chưa có test |
| `bash init.sh`, `validate_feature_list.py`, `check-architecture.sh` | đạt; baseline còn 4 dòng |
| Baseline còn lại | `database/panel_store.py` (F017), `database/project_store.py → ifc_engine.reader` (F008), `tools/calc_preliminary_load.py` + `tools/phase1/questionnaire_get_template.py` dùng `openpyxl` (F007/F009/F010) |
| Đọc Excel runtime | `agent/runtime.py:296–306`, `api/app.py:178`, `api/routes/questionnaire.py:545–568`, `config/settings.py:31` (`playbook_path`) |
| Workbook playbook | **Không có trong repo**. Dữ liệu playbook chỉ nằm trong migration `20261111000001_playbook_data.sql` |
| `tools/phase0/`, `engines/` | chưa có |
| `ifc_engine/` | `reader.py`, `writer.py`, `merger.py`, `validator.py` cũ; chưa có `ids.py`, `layers.py`, `writers/` |
| IFC mẫu | `tests/fixtures/Ifc4_SampleHouse.ifc`: IFC4, 2 tầng (Ground Floor 0, Roof 2500 mm), 4 `IfcSpace` (3 phòng ở tầng trệt + "Roof"), 3 `IfcCovering CEILING`, không có cầu thang/hộp kỹ thuật |
| Rác cục bộ | `data/runtime.sqlite3` còn sót từ code cũ (không tracked, nằm trong `data/` đã gitignore) — Agent xóa được |

Nợ chuyển từ Sprint 1 (theo `session-handoff.md`): cầu nối Phase 1 → `design_revisions` (`payload.legacy_plan_id`) bỏ ở F010; hằng `UNPINNED_PLAYBOOK` bỏ ở F007/F010; `TOOLSETS[devices]` còn tên tool cũ (F010).

## 1. Mục tiêu sprint

Hoàn tất **lát cắt dọc Phase 0 → Phase 1** theo kiến trúc đích (bước 2–4 của §17.3):

1. Playbook trên Supabase có kiểu số thật, trạng thái kiểm chứng và **snapshot có phiên bản**; runtime không còn đọc Excel.
2. Phase 0 (upload IFC4, đọc IFC, bảng hỏi có nguồn cấp) chạy trên tool/contract mới.
3. Phase 1 (đặt thiết bị) dùng tên tool `placement_*`, `PlacementPayload` v2 lưu trong `design_revisions`, khóa trường khi kỹ sư sửa.
4. Duyệt `devices` sinh `layer_devices` (GlobalId tất định) và working model gộp tất định, hợp lệ theo `ifcopenshell.validate`.
5. Có **test e2e đầu tiên** (`tests/e2e/test_phase1_flow.py`) chạy upload → bảng hỏi → Agent (LLM giả lập) → duyệt → layer qua API.

Sau sprint, baseline kiến trúc **còn tối đa 1 dòng** (`database/panel_store.py`, xử lý ở F017).

## 2. Phạm vi

| Trong phạm vi | Ngoài phạm vi |
|---|---|
| F006, F007, F008, F009, F010, F011 | Phase 2 trở đi (F012+), reconcile/rollback đầy đủ (F018), đề xuất thay đổi (F019) |
| Xóa phần code cũ **bị thay trực tiếp** bởi feature trong sprint (theo §17.1–17.2, chỉ phần Phase 0/1) | Dọn code cũ toàn bộ (F032), xóa bảng `phien_ban_phuong_an_tu_dien`/`panel_design_contexts` (F017) |
| Sửa hẹp route API cũ để gọi tool mới | API mới `api/routes/stages.py`, WebSocket (F030), frontend (F031) |
| Nạp dữ liệu playbook vào project **test** | Áp migration lên project **chính**; nhập số liệu kỹ thuật chưa được kỹ sư cung cấp |

## 3. Quyết định của người dùng (2026-12-01)

| # | Vấn đề | Quyết định |
|---|---|---|
| U1 | Số liệu cho bảng playbook mới (§14.4–14.6); kỹ sư chưa trả lời Q1, Q7, Q8 (§18.2). | **Dùng dữ liệu cũ khi đã có.** Ô thiếu số mà engine **cần** thì Agent **được phép giả định** giá trị (giai đoạn MVP). Ràng buộc: (a) giá trị giả định chỉ nằm trong **migration seed** của playbook, **không** nằm trong code Python (AGENTS §3 vẫn giữ); (b) dòng chứa giá trị giả định có `trang_thai_kiem_chung = 'Cần xác minh'` và cột ghi chú/nguồn ghi `'Giả định MVP'` + lý do ngắn, để engine phát `PLAYBOOK_UNVERIFIED` và kỹ sư lọc ra được sau; (c) ô không cần cho engine trong phạm vi hiện tại thì để `NULL`, không bịa; (d) Agent liệt kê mọi giá trị giả định (bảng, khóa, cột, giá trị, lý do) trong `docs/playbook-assumptions.md` và trong evidence F006. Phạm vi giả định: những gì Phase 0–1 cần ngay (`nguon_cap`, `tham_so_thiet_ke`, `quy_tac_phong.cao_do_lap_dat_m`, `lop_phu_tai.he_so_cong_suat`/`so_pha`…); bảng Phase 2/3 được tạo cấu trúc, seed giả định khi feature dùng tới (Sprint 3+), không bắt buộc trong sprint này. |
| U2 | Có cần `scripts/import_playbook.py` (nạp playbook từ workbook Excel, §14.2.6 cũ)? | **Bỏ.** Dữ liệu playbook chỉ đi qua migration. Đã sửa `docs/architecture.md` §2.4, §14.2.1, §14.2.6, §17.3 và mô tả + AC3 của F007 trong `feature_list.json` (AC3 thành: không còn import `openpyxl` trong mã nguồn, `openpyxl` gỡ khỏi `pyproject.toml`). |
| U3 | Migration F006 đổi cấu trúc `thiet_bi_dong_cat`/`tu_phan_phoi`/`danh_muc_day_cap`, xóa `mo_dun_thiet_bi`. | **Chỉ áp lên project test.** Áp lên project chính do người dùng quyết định sau. Nếu code Phase 2 cũ đọc bảng bị đổi, Agent ghi danh sách vào handoff, **không** sửa code Phase 2. |
| U4 | Fixture IFC nhiều tầng có phòng. | Không chặn Sprint 2. Người dùng **thêm trước Sprint 3** (F012, F014 cần ≥ 2 tầng có phòng). |
| U5 | Fixture IFC2X3 và IFC thiếu trần cho F008. | Test **tự sinh** bằng `ifcopenshell` trong `tmp_path` (IFC2X3 tối thiểu; bản sao fixture đã xóa `IfcCovering`). Không commit file lớn mới. |

## 4. Quy tắc chung (giữ như Sprint 1)

1. Một phiên = một feature; `status: "in_progress"` khi bắt đầu.
2. Viết test theo `verification` của feature trước, rồi code; chạy mức 1 → 2 (`--run-cloud`, project test) → 3, dừng khi một mức lỗi.
3. Không gọi LLM thật; không chạm project chính; migration chỉ **thêm mới**.
4. **Không hard-code giá trị kỹ thuật điện**: cao độ lắp đặt, công suất, hệ số công suất, khoảng cách… đọc từ snapshot playbook. Thiếu → `PLAYBOOK_MISSING_DATA`, không đoán.
5. Không thêm dòng vào baseline; mỗi feature xóa dòng baseline tương ứng khi đã sửa.
6. Cuối phiên: evidence 5 điểm (AGENTS §6) → `check.sh` → `check-architecture.sh` → `cleanup_test_cloud.py --check` → mục mới đầu `session-handoff.md` → phiếu rubric → commit.

## 5. Thứ tự thực hiện

`F006 → F007 → F008 → F009 → F010 → F011`

- F008 không phụ thuộc playbook: nếu F006 bị chặn (U1/U3), làm F008 trước rồi quay lại.
- F009 cần cả F007 và F008. F010 cần F009. F011 cần F010.

---

## F006 — Migration playbook đích (§14.3–14.6)

**File tạo:**
- `supabase/migrations/20261202000000_playbook_target_schema.sql` (cấu trúc), `20261202000001_playbook_target_data.sql` (chuyển dữ liệu cũ + seed tối thiểu theo U1). Timestamp mới hơn `20261201000000`.
- `tests/integration/playbook/__init__.py`, `tests/integration/playbook/test_playbook_migration.py` (marker `cloud`).

**Nội dung:**
1. Mở rộng domain `trang_thai_kiem_chung` theo §14.2.3 (`alter domain ... drop constraint` / `add constraint`).
2. Bảng mới §14.4–14.5 đúng tên cột, kiểu số thật, đơn vị trong tên cột, khóa chính `text` dạng mã, cột `trang_thai_kiem_chung`, `comment on` tiếng Việt.
3. Cấu trúc lại `thiet_bi_dong_cat` (gộp `mo_dun_thiet_bi`), `tu_phan_phoi`, `danh_muc_day_cap` theo §14.6: thêm cột số mới, chuyển giá trị text số → numeric bằng biểu thức an toàn; giá trị không chuyển được → `NULL` và `trang_thai_kiem_chung = 'Cần xác minh'` (không xóa ngầm). Giữ cột mô tả cũ nếu §14.6 nói giữ.
3a. Giá trị giả định theo U1: chỉ trong `20261202000001_playbook_target_data.sql`, đánh dấu `'Giả định MVP'`, ghi vào `docs/playbook-assumptions.md`. Với khoảng giá trị kiểu "10–16" trong dữ liệu cũ: được lấy một giá trị giả định (ghi rõ chọn biên nào và vì sao), không để rơi im lặng.
4. Thêm cột: `cau_hinh_cong_trinh.ma_nguon_mac_dinh` (FK `nguon_cap`), `lop_phu_tai.he_so_cong_suat`, `lop_phu_tai.so_pha`, `quy_tac_phong.cao_do_lap_dat_m`; thêm dòng `quy_tac_doi_tuong` nhận diện hộp kỹ thuật, cầu thang.
5. Xóa `mo_dun_thiet_bi` **sau** khi đã chuyển dữ liệu.
6. RLS: giữ quy ước playbook (`select` cho `authenticated`, ghi chỉ `service_role`).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Migration áp được từ DB trống | `bash scripts/test-db.sh reset` thoát 0 (ghi số migration đã áp) |
| Mọi cột số có kiểu numeric/int | `test_calc_tables_numeric_columns` — truy vấn `information_schema.columns` cho mọi bảng lớp tính toán; cột có hậu tố đơn vị (`_m`, `_a`, `_w`, `_mm2`, `_pct`, `_ka`, `_v`…) phải là `numeric`/`integer` |
| Dữ liệu cũ chuyển được, thiếu số → `'Cần xác minh'` | `test_legacy_rows_migrated_with_status` — đếm dòng trước/sau cho `thiet_bi_dong_cat`, `tu_phan_phoi`, `danh_muc_day_cap`; mọi dòng có cột số bắt buộc `NULL` đều mang `'Cần xác minh'` |
| `mo_dun_thiet_bi` đã gộp và xóa | `test_module_table_removed_and_merged` |
| Biên: domain từ chối giá trị lạ | `test_status_domain_rejects_unknown_value` |

**Thêm test:** `test_assumed_values_are_flagged` — mọi dòng có ghi chú `'Giả định MVP'` đều `'Cần xác minh'`, và số dòng khớp `docs/playbook-assumptions.md`.

**Rủi ro:** migration dữ liệu cũ `20261111000001` rất lớn/chậm; chuyển kiểu text→numeric có thể gặp định dạng lạ (dấu phẩy thập phân, khoảng giá trị "10–16"). Xử lý theo mục 3a; liệt kê số dòng `NULL` và số dòng giả định trong evidence.

---

## F007 — `PlaybookRepository`, snapshot và import (§14.2, §14.7)

**File tạo/sửa:**
- `contracts/playbook.py`: `PlaybookSnapshot`, `CatalogItem`, `CircuitRule`, `RcdRule`, `PanelLocationRule`, `PanelEnvelope`, `SupplyProfile`, `DesignParameter`, `LoadClass`, `TerminalClass`, `ObjectRule` (phần Phase 1 ở §10.3 cũng đặt ở đây).
- `database/playbook_store.py` viết lại: `PlaybookRepository.snapshot(project_id)`, `load(playbook_revision)` (LRU trong process), đọc phân trang 500, trộn `project_custom_devices` với tiền tố `CUSTOM-`, upload `playbook-snapshots/{revision}.json` qua `ArtifactStore` (upsert=false + so SHA-256).
- **Không** có script import Excel (U2). Gỡ `openpyxl` khỏi `pyproject.toml`, `requirements-load.txt`, `uv.lock` (`uv remove openpyxl`); bỏ `openpyxl` khỏi danh sách cho phép trong `scripts/check_architecture.py` (siết quy tắc theo U2, ghi vào handoff).
- Bỏ `Settings.playbook_path`, `PLAYBOOK_PATH` trong `.env.example`; thay các chỗ đọc Excel ở `agent/runtime.py`, `api/app.py`, `api/routes/questionnaire.py` bằng repository (sửa hẹp; phần questionnaire viết lại ở F009).
- Thay hằng `UNPINNED_PLAYBOOK`: `Orchestrator.run_stage()` gọi `snapshot()` khi stage bắt đầu và ghim vào `SourceRefs.playbook_revision`.
- Tool agent `playbook_get_parameters`, `playbook_query_catalog` (§8.6) đọc từ snapshot đã ghim.
- `tests/unit/database/test_playbook_snapshot.py`, `tests/integration/playbook/test_repository.py` (marker `cloud`).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Cùng dữ liệu → cùng `playbook_revision` | `test_snapshot_revision_stable_under_row_order` (fake client trả dòng đảo thứ tự), `test_snapshot_twice_same_revision_cloud` |
| Thiết bị tùy chỉnh làm đổi revision | `test_custom_device_changes_revision` |
| Giá trị chưa `'Đã phê duyệt'` → `PLAYBOOK_UNVERIFIED` | `test_get_parameters_unverified_issue` |
| Thiếu tham số → `PLAYBOOK_MISSING_DATA` | `test_get_parameters_missing_key` |
| Không còn `openpyxl` trong mã nguồn, gỡ khỏi `pyproject.toml` | `git grep -n "openpyxl" -- '*.py' 'pyproject.toml' ':!scripts/check_architecture.py'` rỗng; dòng `tools/calc_preliminary_load.py` và `tools/phase1/questionnaire_get_template.py` xóa khỏi baseline (nếu `calc_preliminary_load` chưa chuyển xong ở F007 thì chuyển phần đọc Excel sang repository ngay, phần đổi module để F010) |
| Snapshot upload idempotent | `test_snapshot_upload_existing_same_sha_ok` |

---

## F008 — Phase 0: upload IFC4 và tool đọc IFC (§9.2, §9.3)

**File tạo/sửa:**
- `contracts/project.py`: `ProjectCreateInput/Output`, `IfcUploadInput/Output`, `BuildingSummary`, `Storey`, `Space`, `SpaceGeometry` (có `ceiling_z_m`), `Opening`, `Adjacency`, `ElementRef`, các trường `shaft_space_ids`… đúng §9.3.
- `ifc_engine/reader.py` (sửa/viết lại phần cần): trả contract mới, không import `database/`.
- `tools/phase0/__init__.py`, `tools/phase0/ifc_upload.py` (`ifc_upload_architecture`, kind `system`), `tools/phase0/ifc_inspect.py` (`IfcInspection`, chuyển từ `tools/ifc_inspect.py`, kind `agent`, bind theo working model).
- `database/project_store.py`: bỏ import `ifc_engine.reader` (chuyển phần đọc IFC lên tầng tool) → xóa dòng baseline tương ứng.
- Route upload cũ gọi tool mới (sửa hẹp).
- `tests/unit/phase0/test_ifc_inspect_contracts.py`, `tests/integration/phase0/test_upload.py` (marker `cloud`).

**Nội dung:**
1. Kiểm tra schema trước khi làm gì khác: khác `IFC4` → `IFC_SCHEMA_UNSUPPORTED`, không upload, không tạo `project_state`.
2. Không có `IfcBuildingStorey` hoặc `IfcSpace` → `IFC_VALIDATION_FAILED`.
3. Không có `IfcCovering(CEILING)` hoặc không nhận diện được hộp kỹ thuật → `GEOMETRY_MISSING` (warning), vẫn thành công. Nhận diện hộp kỹ thuật/cầu thang dùng `quy_tac_doi_tuong` từ snapshot playbook nếu có (F007), không hard-code tên phòng.
4. `model_revision` tất định từ SHA-256 file; upload lần hai cùng file → cùng `file_id`/revision (idempotent).
5. Tọa độ chuyển sang mét (đơn vị của fixture là mm — test phải bắt được).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| IFC2X3 bị từ chối | `test_upload_rejects_ifc2x3` (file tự sinh, U5) |
| Thiếu trần → `GEOMETRY_MISSING` | `test_upload_without_ceiling_warns` (bản sao đã xóa `IfcCovering`) |
| Fixture mẫu đọc đúng | `test_inspect_sample_house_storeys_spaces` (2 tầng, 4 phòng, `Roof` elevation = 2.5 m) |
| `ceiling_z_m` có giá trị khi có trần | `test_space_geometry_has_ceiling_z` |
| Upload idempotent | `test_upload_same_file_twice_same_revision` |
| Contract | `test_inspect_outputs_validate_against_contracts` |

---

## F009 — Phase 0: bảng hỏi trên playbook Supabase (§9.4)

**File tạo/sửa:**
- `contracts/questionnaire.py` theo §9.4.
- `tools/phase0/questionnaire_get_template.py`, `questionnaire_create_custom_device.py`, `questionnaire_submit.py`, `questionnaire_get_load_context.py` (chuyển từ `tools/phase1/`, đọc playbook qua `PlaybookRepository`, không `openpyxl`).
- Câu hỏi nguồn cấp bắt buộc (1 pha / 3 pha, hệ nối đất nếu biết) → `supply_profile_id` lấy từ `nguon_cap`.
- `requirement_id` ổn định qua revision: dẫn xuất tất định từ khóa nội dung (phòng GlobalId + loại yêu cầu), không dùng UUID ngẫu nhiên.
- Xóa `tools/phase1/questionnaire_*.py`, `tools/phase1/checklist_*.py` (§17.1). Route `api/routes/questionnaire.py` gọi tool mới (sửa hẹp, giữ đường dẫn HTTP).
- `tests/unit/phase0/test_questionnaire.py`, `tests/integration/phase0/test_questionnaire_store.py` (marker `cloud`).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Submit sai `expected_revision` → conflict | `test_submit_wrong_expected_revision_conflicts` (unit fake + cloud) |
| `requirement_id` ổn định qua revision | `test_requirement_ids_stable_across_resubmit` |
| Thiếu câu trả lời nguồn cấp → lỗi | `test_submit_without_supply_answer_rejected` |
| Thiết bị tùy chỉnh đi vào snapshot | `test_custom_device_appears_in_load_context` |
| Nộp lại sau khi `devices` đã duyệt → `devices` `STALE` | giữ test Sprint 1 (`sync_questionnaire`), chạy lại để chứng minh không vỡ |

---

## F010 — Phase 1: chuyển tool đặt thiết bị sang mô hình mới (§10)

**File tạo/sửa (theo §17.2):**
- `contracts/placement.py` (`PlacementPayload` v2, `DevicePlacement` có `EntityMeta`/khóa trường), phần Phase 1 của `contracts/playbook.py`.
- `engines/__init__.py`, `engines/validation/placements.py` (từ `tools/validation.py`), `engines/load/preliminary.py` (từ `tools/calc_preliminary_load.py`). Engine **thuần**: chỉ nhận contract + snapshot, không I/O.
- `tools/phase1/playbook_tools.py`, `placement_context.py` (`ifc_get_placement_context`, `ifc_list_placed_devices`), `placement_drafts.py` (`placement_validate`, `placement_save_draft`, `placement_get_draft`, `placement_modify_draft`), tool `calc_preliminary_load`.
- `placement_save_draft` ghi thẳng `design_revisions` qua `RevisionStore.save()`; **bỏ** cầu nối `phien_ban_phuong_an_bo_tri` / `payload.legacy_plan_id` của Sprint 1.
- `agent/pipeline.py::TOOLSETS[devices]` đổi sang tên mới; prompt `agent/prompts/` cập nhật tên tool.
- Xóa `tools/ifc_read.py`, `tools/ifc_write.py`, `tools/validation.py`, `tools/calc_preliminary_load.py`, `tools/calculation.py`, `tools/playbook.py`, `tools/ifcmcp_read.py` sau khi không còn ai import (kiểm bằng `git grep`).
- `tests/unit/phase1/test_placement_validate.py`, `tests/unit/engines/test_placements.py`, `tests/integration/phase1/test_placement_drafts.py` (marker `cloud`).

**Nội dung:**
1. `DraftOperation` (§8.3) cho `set`/`remove`/`add`; trường kỹ sư sửa qua API được ghi vào `EntityMeta.locked_fields`; Agent sửa trường khóa → `LOCK_CONFLICT`, không ghi.
2. Lưu draft là **thay toàn bộ** payload: thiết bị có trong bản trước mà thiếu trong bản mới = xóa, và `RevisionDiff` ghi `removed`.
3. Cao độ lắp đặt, công suất, hệ số công suất lấy từ `quy_tac_phong`/`lop_phu_tai`/`lop_dau_cuoi` trong snapshot; thiếu → `PLAYBOOK_MISSING_DATA`.
4. `SourceRefs` của revision ghim `model_revision`, `playbook_revision`, `questionnaire_revision` thật (không còn hằng).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Agent sửa trường khóa → `LOCK_CONFLICT` | `test_agent_modify_locked_field_conflicts` |
| Lưu draft thiếu thiết bị cũ = xóa, có diff | `test_save_draft_missing_device_is_removal_with_diff` |
| Sai `expected_version` | `test_modify_draft_stale_version_conflicts` |
| Thiếu dữ liệu playbook | `test_validate_missing_room_rule_reports_playbook_missing_data` |
| Toolset không chứa tool cấm, đủ tên mới | chạy lại `test_toolsets_exclude_privileged_tools` + `test_devices_toolset_uses_placement_names` |
| Luồng Phase 1 với LLM giả lập | cập nhật `tests/integration/agent/test_phase1_flow_fake_llm.py` sang tên tool mới (ghi lý do sửa test vào handoff) |

---

## F011 — IFC: GlobalId tất định, `layer_devices`, merger, validator (§6)

**File tạo/sửa:**
- `ifc_engine/ids.py`: `deterministic_global_id(namespace, *parts)` — UUIDv5 từ `(project_id, stage, entity_id, role)` → nén 22 ký tự IFC.
- `ifc_engine/writers/__init__.py`, `writers/common.py` (khung không gian sao chép từ base cùng GlobalId, đơn vị, `IfcGeometricRepresentationContext`; header ReferenceView), `writers/devices.py` (từ `ifc_engine/writer.py`): `IfcOutlet`, `IfcLightFixture`, `IfcSwitchingDevice`, `IfcJunctionBox`, `IfcElectricAppliance` + `IfcDistributionPort`, `Pset_MVP_Link` (`HostGlobalId`, `SpaceGlobalId`), chỉ `IfcExtrudedAreaSolid`.
- `ifc_engine/layers.py`: `build_layer(stage, approved_revision, base_path) -> Path` tất định.
- `ifc_engine/merger.py` viết lại theo §6.4: `merge_layers(base_path, layer_paths, output_path) -> MergeReport`.
- `ifc_engine/validator.py`: bọc `ifcopenshell.validate` + kiểm tra §6.3 (mỗi phần tử đúng một storey, có `Body`).
- Tool system `placement_apply` (`tools/phase1/placement_apply.py`): sinh `layer_devices`, upload artifact (tất định, idempotent), sinh working model; nối vào `DevicesApplier` của orchestrator (thay adapter Sprint 1).
- Xóa `ifc_engine/writer.py` cũ khi không còn import.
- `tests/unit/ifc_engine/test_ids.py`, `tests/unit/ifc_engine/test_layers_devices.py`, `tests/integration/ifc_engine/test_layers_merge.py`, `tests/e2e/test_phase1_flow.py`, `tests/acceptance/revit.md` (checklist thủ công §6.3.7).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Gộp hai lần cùng SHA-256 | `test_merge_twice_same_sha256` |
| Mọi GlobalId của base còn nguyên | `test_merge_preserves_base_global_ids` |
| `ifcopenshell.validate` không lỗi | `test_merged_model_validates` |
| GlobalId tất định, không trùng | `test_global_id_deterministic`, `test_global_id_unique_across_entities` |
| Thiết bị ở đúng storey, quan hệ `IfcSpace` dựng lại | `test_merge_rebuilds_spatial_relations_from_pset_link` |
| Apply chạy lại idempotent (crash giữa `APPLYING`) | `test_placement_apply_rerun_same_artifacts` |
| **E2E** | `tests/e2e/test_phase1_flow.py`: qua API cũ (sửa hẹp) — tạo project → upload fixture → nộp bảng hỏi → `run_stage(devices)` với `scripted_llm` → duyệt → artifact `layer_devices` + working model tồn tại, `stage_states(devices)=approved`. Dùng project test cloud (marker `cloud`) hoặc fake store; ghi rõ chọn cái nào trong evidence |

Kiểm tra thủ công mở bằng Revit (§6.3.7) **không** thuộc DoD tự động; ghi checklist vào `tests/acceptance/revit.md` để người dùng tự mở.

---

## 6. Rủi ro chung

- **Dữ liệu playbook chưa được kỹ sư xác minh** (Q1, Q7, Q8): pipeline chạy với `PLAYBOOK_UNVERIFIED` khắp nơi. Đây là trạng thái đúng thiết kế. Giá trị giả định (U1) phải truy được qua `docs/playbook-assumptions.md`; trước khi dùng kết quả thật, kỹ sư rà danh sách này.
- **Lệch project chính ngày càng lớn:** sau Sprint 2 sẽ có 3 migration (runtime, playbook schema, playbook data) chưa áp lên project chính; code nhánh khác dùng tên bảng cũ. Người dùng nên lên lịch áp và hợp nhất nhánh trước Sprint 3.
- Fixture chỉ có 1 tầng có phòng → test Phase 1 không phủ trường hợp nhiều tầng (U4).
- Test cloud chậm (~4 phút ở Sprint 1, sẽ tăng). Nên gom test cloud theo module, dùng fixture `session` khi an toàn.
- `ifcopenshell.validate` có thể báo lỗi ở **base** (file kiến trúc mẫu). Quy tắc: chỉ fail khi lỗi nằm ở thực thể do hệ thống sinh; lỗi của base ghi `warning` và liệt kê trong evidence.

## 7. Bản nháp `sprint-contract.md` cho Sprint 2 (người dùng duyệt rồi thay vào)

| Mục | Giá trị |
|---|---|
| Sprint | 2 — Playbook, Phase 0–1 trên mô hình mới, layer `devices` |
| Bắt đầu | (ngày người dùng duyệt) |
| Tài liệu gốc | `docs/architecture.md` §6, §8.6, §9, §10, §14, §17.2 |
| Feature trong phạm vi | F006, F007, F008, F009, F010, F011 |
| Thứ tự | F006 → F007 → F008 → F009 → F010 → F011 (F008 được làm trước nếu F006 bị chặn) |

**Ngoài phạm vi:** F012+ (Phase 2/3), API mới/WebSocket (F030), frontend (F031), dọn code cũ ngoài phần bị thay trực tiếp (F032), áp migration lên project chính, gọi LLM thật.

**Tiêu chí chấp nhận:** như cột AC của `feature_list.json` cho F006–F011, cộng thêm:
1. `bash scripts/test-db.sh reset` áp toàn bộ migration (cả 2 file mới của F006) từ DB trống.
2. Không còn `openpyxl` trong mã nguồn và dependency; `Settings` không còn `playbook_path`; không có `scripts/import_playbook.py`.
3. Baseline kiến trúc còn ≤ 1 dòng (`database/panel_store.py`).
4. `uv run pytest tests/e2e` chạy **ít nhất** `tests/e2e/test_phase1_flow.py` và đạt.
5. Không giá trị kỹ thuật điện nào hard-code trong `engines/`, `tools/phase0/`, `tools/phase1/`, `ifc_engine/` (rubric R8).

**Quyết định:** U1–U5 ở §3.

**Điều kiện kết thúc:** như Sprint 1 — mọi feature `pass` (evidence AGENTS §6) hoặc `blocked` kèm lý do; `check.sh`, `check-architecture.sh` đạt; rubric đạt ngưỡng; `session-handoff.md` cập nhật.

## 8. Nhìn trước Sprint 3 (để người dùng chuẩn bị)

Đề xuất Sprint 3 = **Phase 2**: F012 → F013 → F014 → F015 → F016 → F017 (+ F030 nếu cần API stage cho e2e). Điều kiện tiên quyết:
- Fixture IFC4 nhiều tầng (U4).
- Kỹ sư trả lời ít nhất Q2, Q3, Q4, Q5 (§18.2) để `quy_tac_phan_mach`, `quy_tac_bao_ve_dong_ro`, hệ số đồng thời có giá trị `'Đã phê duyệt'` — nếu không, Phase 2 chỉ chạy được ở trạng thái `PLAYBOOK_UNVERIFIED`.
