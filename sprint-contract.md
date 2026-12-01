# Sprint contract — Sprint 2: Playbook, Phase 0–1 trên mô hình mới, layer `devices`

> Hợp đồng phạm vi giữa người dùng và coding Agent cho sprint hiện tại.
> Agent **không được** tự mở rộng phạm vi hoặc thay đổi tiêu chí chấp nhận. Muốn thay đổi thì đề xuất trong báo cáo cuối phiên và chờ người dùng sửa file này.
> Hợp đồng Sprint 1 (F000–F005, đã `pass`, commit `46e2f46`) xem trong lịch sử git của file này.

| Mục | Giá trị |
|---|---|
| Sprint | 2 — Playbook, Phase 0–1 trên mô hình mới, layer `devices` |
| Bắt đầu | 2026-12-01 |
| Tài liệu gốc | `docs/architecture.md` §6, §8.6, §9, §10, §14, §17.2; plan chi tiết `sprint-2-plan.md` |
| Feature trong phạm vi | F006, F007, F008, F009, F010, F011 (`feature_list.json`) |
| Thứ tự | F006 → F007 → F008 → F009 → F010 → F011 (F008 được làm trước nếu F006 bị chặn) |

## 1. Mục tiêu sprint

Lát cắt dọc Phase 0 → Phase 1 chạy hoàn toàn theo kiến trúc đích: playbook trên Supabase có kiểu số và snapshot có phiên bản, runtime không đọc Excel; Phase 0 (upload IFC4, đọc IFC, bảng hỏi có nguồn cấp) và Phase 1 (`placement_*`, `design_revisions`, khóa trường) dùng tool/contract mới; duyệt `devices` sinh `layer_devices` và working model tất định, hợp lệ; có test e2e đầu tiên.

## 2. Trong phạm vi

| ID | Phải giao |
|---|---|
| F006 | Migration playbook đích (cấu trúc + dữ liệu) theo §14.3–14.6; `docs/playbook-assumptions.md`. |
| F007 | `contracts/playbook.py`; `PlaybookRepository.snapshot()/load()` (`database/playbook_store.py`); tool `playbook_get_parameters`, `playbook_query_catalog`; bỏ `PLAYBOOK_PATH`, đọc Excel và dependency `openpyxl`; orchestrator ghim `playbook_revision` thật. |
| F008 | `contracts/project.py`; `tools/phase0/ifc_upload.py`, `tools/phase0/ifc_inspect.py`. |
| F009 | `contracts/questionnaire.py`; `tools/phase0/questionnaire_*.py` đọc playbook qua repository; câu hỏi nguồn cấp → `supply_profile_id`. |
| F010 | `contracts/placement.py`; `engines/validation/placements.py`, `engines/load/preliminary.py`; `tools/phase1/*` tên `placement_*`; draft trong `design_revisions`; bỏ cầu nối `phien_ban_phuong_an_bo_tri`. |
| F011 | `ifc_engine/ids.py`, `writers/common.py`, `writers/devices.py`, `layers.py`, `merger.py`, `validator.py`; tool system `placement_apply`; `tests/e2e/test_phase1_flow.py`; `tests/acceptance/revit.md`. |

Được xóa code cũ **bị thay trực tiếp** bởi các feature trên (§17.1–17.2, phần Phase 0/1), và sửa hẹp route API cũ để gọi tool mới.

## 3. Ngoài phạm vi

- F012+ (Phase 2/3), reconcile/rollback đầy đủ (F018), đề xuất thay đổi (F019).
- API mới `api/routes/stages.py`, WebSocket (F030), frontend (F031), dọn code cũ toàn bộ (F032).
- Sửa code Phase 2 cũ (`tools/panel_*.py`, `database/panel_store.py`) kể cả khi migration F006 làm nó không chạy với project test — chỉ ghi danh sách vào handoff.
- Áp migration lên Supabase **project chính**; gọi LLM thật.

## 3a. Quyết định của người dùng (2026-12-01)

| # | Quyết định |
|---|---|
| U1 | Dùng dữ liệu playbook cũ khi đã có. Ô thiếu số mà engine cần thì Agent **được giả định** giá trị (giai đoạn MVP), với điều kiện: giá trị chỉ nằm trong migration seed, không trong code Python; dòng đó có `trang_thai_kiem_chung = 'Cần xác minh'` và ghi chú `'Giả định MVP'` + lý do; liệt kê đủ trong `docs/playbook-assumptions.md`; ô engine không dùng thì để `NULL`. |
| U2 | **Không** có `scripts/import_playbook.py`. Dữ liệu playbook chỉ đi qua migration. Đã sửa `docs/architecture.md` (§2.4, §14.2.1, §14.2.6, §17.3) và F007 trong `feature_list.json` (mô tả + AC3). |
| U3 | Migration chỉ áp lên project test. Áp lên project chính do người dùng quyết định sau. |
| U4 | Fixture IFC4 nhiều tầng có phòng: người dùng thêm trước Sprint 3; không chặn Sprint 2. |
| U5 | Fixture IFC2X3 và IFC thiếu trần do test tự sinh bằng `ifcopenshell` trong `tmp_path`; không commit file lớn mới. |

## 4. Tiêu chí chấp nhận

### F006 — Migration playbook đích
1. `bash scripts/test-db.sh reset` áp toàn bộ migration (gồm migration mới của F006) từ DB trống.
2. Mọi cột số (có hậu tố đơn vị) của bảng lớp tính toán có kiểu `numeric`/`integer`.
3. Dữ liệu cũ chuyển được; dòng thiếu số có trạng thái `'Cần xác minh'`; `mo_dun_thiet_bi` đã gộp vào `thiet_bi_dong_cat` và bị xóa.
4. Mọi dòng có giá trị giả định mang `'Giả định MVP'` + `'Cần xác minh'`, khớp `docs/playbook-assumptions.md`.

### F007 — PlaybookRepository và snapshot
1. Cùng dữ liệu → cùng `playbook_revision` (kể cả khi thứ tự dòng đổi); thiết bị tùy chỉnh làm đổi revision.
2. Giá trị chưa `'Đã phê duyệt'` sinh `PLAYBOOK_UNVERIFIED`; thiếu tham số sinh `PLAYBOOK_MISSING_DATA`.
3. Không còn import `openpyxl` trong mã nguồn; `openpyxl` gỡ khỏi `pyproject.toml`; `Settings` không còn `playbook_path`.
4. Revision mới ghim `playbook_revision` thật (không còn `UNPINNED_PLAYBOOK`).

### F008 — Upload IFC4 và đọc IFC
1. IFC2X3 bị từ chối với `IFC_SCHEMA_UNSUPPORTED`, không tạo `project_state`.
2. Thiếu trần sinh `GEOMETRY_MISSING` (warning), upload vẫn thành công.
3. Đọc fixture mẫu ra 2 tầng, 4 phòng, tọa độ theo mét; upload cùng file hai lần cho cùng revision.

### F009 — Bảng hỏi trên playbook Supabase
1. Submit sai `expected_revision` trả conflict.
2. `requirement_id` ổn định qua revision.
3. Thiếu câu trả lời nguồn cấp → submit bị từ chối.

### F010 — Tool đặt thiết bị mô hình mới
1. Agent sửa trường khóa nhận `LOCK_CONFLICT`.
2. Lưu draft thiếu thiết bị cũ = xóa thiết bị đó, có diff.
3. `TOOLSETS[devices]` dùng tên `placement_*`, không chứa tool cấm; luồng Phase 1 với LLM giả lập vẫn đạt.

### F011 — GlobalId tất định, layer, merger, validator
1. Gộp hai lần cho cùng SHA-256.
2. Mọi GlobalId của base còn nguyên sau gộp.
3. `ifcopenshell.validate` không lỗi ở thực thể do hệ thống sinh (lỗi có sẵn của base chỉ là warning, liệt kê trong evidence).
4. `uv run pytest tests/e2e` chạy `tests/e2e/test_phase1_flow.py` và đạt.

### Chung cho sprint
1. Baseline kiến trúc còn ≤ 1 dòng (`database/panel_store.py`).
2. Không giá trị kỹ thuật điện nào hard-code trong `engines/`, `tools/phase0/`, `tools/phase1/`, `ifc_engine/`.

## 5. Điều kiện kết thúc sprint

- Mọi feature trong phạm vi có `status: "pass"` với evidence đạt `AGENTS.md` mục 6, **hoặc** `blocked` kèm lý do cụ thể.
- `bash scripts/check.sh` và `bash scripts/check-architecture.sh` đạt; `uv run python scripts/cleanup_test_cloud.py --check` không sót.
- Điểm `evaluator-rubric.md` đạt ngưỡng.
- `session-handoff.md` cập nhật.
