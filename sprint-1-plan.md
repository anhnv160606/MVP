# Plan Sprint 1 — Nền tảng (cho coding Agent)

> Lập bởi planning agent ngày 2026-11-30. Không chứa code. Nguồn: `AGENTS.md`, `docs/architecture.md` (§2.4, §3, §4, §7, §8, §17), `docs/PRODUCT.md`, `docs/RELIABILITY.md`, `feature_list.json`, `sprint-contract.md`, `evaluator-rubric.md`, `clean-state-checklist.md`, `session-handoff.md`.
> Plan này **không** thay thế `sprint-contract.md`. Khi plan và contract khác nhau, contract thắng.

## 0. Hiện trạng đã kiểm chứng (2026-11-30)

| Kiểm tra | Kết quả |
|---|---|
| `bash init.sh` | thoát 0; `.env` có đủ SUPABASE_URL, server key, LLM_PROVIDER/MODEL (chỉ kiểm tra có/không) |
| `bash scripts/check.sh` | đạt: ruff, format (89 file), mypy SKIP (chưa có `contracts/`), feature_list hợp lệ (33 feature, 1 pass), unit 3 passed |
| `bash scripts/check-architecture.sh` | đạt, 5 vi phạm baseline, 0 mới |
| Nhánh git | `phase-2-Thiết-kế-hệ-thống-tủ-điện`, working tree sạch |
| Docker / Supabase local | Không dùng (người dùng thiếu RAM) → thay bằng project Supabase cloud riêng cho test, xem T0 |
| Supabase CLI | Không cài global; chạy `npx --yes supabase@latest` (đã thử: bản 3.4.0). `db reset`/`db push` nhận `--remote=<db-url>`; `--remote` **không kèm giá trị = project chính đang link** → cấm dùng trần |
| **Ổ C: đầy (0 GB trống, 2026-12-01)** | npx lỗi `ENOSPC`. Phải đặt `npm_config_cache=$ROOT/.npm-cache`, `TEMP`/`TMP=$ROOT/.tmp` (đã gitignore). Người dùng nên giải phóng C: |
| `tests/fixtures/` | `Ifc4_SampleHouse.ifc` (2,2 MB, IFC4, tầng "Ground Floor"/"Roof", 4 `IfcSpace`, 7 tường, 3 cửa, 3 `IfcCovering`), chưa commit |
| `tests/fakes/scripted_llm.py` | **chưa có** (RELIABILITY §7 yêu cầu) |
| `config/logging.py` | **chưa có** (RELIABILITY §1 yêu cầu) |
| `contracts/` | **chưa có** |

Code cũ liên quan sprint:

- `memory/project.py` (`ProjectMemory`, SQLite `runtime_projects`, `placement_checkpoints`), `memory/session.py` (`SessionMemory`).
- Nơi dùng `ProjectMemory`/`state_db`: `agent/orchestrator.py`, `agent/runtime.py`, `api/app.py`, `api/frontend.py`, `api/routes/project.py`, `api/routes/review.py`, `api/websocket.py`, `electrical_design/export_tools.py`, `config/settings.py:30`.
- `agent/orchestrator.py`: chỉ có `Phase` Phase 0–1, lưu `state["plan"]` trong SQLite.
- `tools/registry.py::ToolRegistry.execute()` trả dict thô, raise exception; `agent/agent.py` tự bọc lỗi thành `{"error": {...}}`.
- Migration đã có: `projects`/`project_files` (uuid), `phase1_questionnaire_revisions`/`phase1_custom_devices` (`project_id text`), `phien_ban_phuong_an_bo_tri`, `panel_design_contexts`/`phien_ban_phuong_an_tu_dien` (+ `panel_contract_v2`).

## 1. Quyết định đã chốt (người dùng, 2026-12-01)

Ghi chính thức trong `sprint-contract.md` §3a (D1–D6) và `AGENTS.md` §4.1.

| # | Vấn đề cũ | Quyết định |
|---|---|---|
| B1 | Không chạy được Supabase local | Test DB chạy trên **project Supabase cloud riêng cho test**. Agent tự reset/push migration và ghi/xóa dữ liệu trên project đó **không cần hỏi**. Người dùng tự tạo project và điền `.env.test` (mẫu `.env.test.example`). |
| B2 | Đổi thứ tự sprint | Giữ nguyên thứ tự; thêm T0 trước F001. |
| B3 | Thiếu IFC mẫu | `tests/fixtures/Ifc4_SampleHouse.ifc` (chưa commit; commit cùng T0). Chỉ 1 tầng có phòng: đủ cho Sprint 1, không đủ cho test nhiều tầng sau này. |
| B4 | `Stage` trùng | Chỉ định nghĩa trong `contracts/common.py`; `agent/pipeline.py` import lại. |
| B5 | Grep `sqlite3` | `git grep -n "import sqlite3"` rỗng, trừ `scripts/check_architecture.py`. |
| B6 | Logging | `config/logging.py` tối thiểu làm trong F004. |

**Việc người dùng phải làm trước T0/F001** (Agent không tự tạo tài khoản/project, không nhập mật khẩu DB):

1. Tạo project Supabase mới cho test (ví dụ `mvp-electrical-test`).
2. `cp .env.test.example .env.test`, điền 4 biến (ref, URL, server key `sb_secret_*`, DB URL session pooler có mật khẩu).
3. Giải phóng ổ C: (đang 0 GB trống — npx, temp của công cụ đều lỗi `ENOSPC`).

## 2. Quy tắc chung cho mọi feature

1. Một phiên = một feature. Đặt `status: "in_progress"` khi bắt đầu.
2. Mỗi feature: viết test trước theo `verification` trong `feature_list.json`, rồi code, rồi chạy mức 1 → 2 → 3 (dừng khi một mức lỗi). Mức 2 chạy `uv run pytest tests/integration --run-cloud`.
3. Không gọi LLM thật. Chỉ chạm Supabase **project test** qua guard (T0); không chạm project chính. Test có marker `live` không thuộc DoD.
4. Không hard-code giá trị kỹ thuật điện (sprint này không cần giá trị nào).
5. Không thêm dòng vào `scripts/architecture-baseline.txt`.
6. Cuối phiên: `feature_list.json` (evidence 5 điểm theo AGENTS.md §6) → `bash scripts/check.sh` → `bash scripts/check-architecture.sh` → `uv run python scripts/cleanup_test_cloud.py --check` → mục mới đầu `session-handoff.md` → phiếu `evaluator-rubric.md` → commit (không `--no-verify`, không commit `.env`/`.env.test`).
7. Code mới dùng `log = logging.getLogger(__name__)`; lỗi nghiệp vụ trả mã §8.5, không raise thô ra ngoài tầng tool.

## 3. Thứ tự thực hiện

`F003 → T0 → F001 → F002 → F004 → F005`. F003 không cần cloud nên làm ngay được khi `.env.test` chưa có.

---

## T0 — Harness test trên Supabase cloud (thuộc F000, làm trước F001)

Không phải feature mới: là phần mở rộng harness F000 theo quyết định D1. Ghi vào `session-handoff.md` và `notes` của F000; **không** đổi `status` F000.

| File | Nội dung |
|---|---|
| `tests/support/__init__.py`, `tests/support/cloud_guard.py` | `load_test_cloud_config()`: đọc `.env.test` (**không** đọc `.env`). Kiểm tra: đủ 4 biến; `SUPABASE_TEST_URL` = `https://<ref>.supabase.co`; `SUPABASE_TEST_DB_URL` chứa ref; key là `sb_secret_*` hoặc JWT `role=service_role`; ref **khác** `supabase/.temp/project-ref` và **khác** ref trong `SUPABASE_URL` của `.env`. Vi phạm → `CloudGuardError`, thông báo không chứa secret. |
| `tests/conftest.py` | Option `--run-cloud`; marker `cloud`. Không cờ → skip test `cloud`. Có cờ → guard chạy một lần; guard lỗi hoặc thiếu `.env.test` → **fail** (không skip). Fixture `cloud_client` (session), `cloud_run_id`, `cloud_project` (tạo `projects` tên `pytest-<run_id>-<test>`, dọn sau test theo thứ tự FK ngược). Giữ hành vi skip `live`. |
| `pyproject.toml` | Marker `cloud: chạm Supabase project test riêng; chạy với --run-cloud (AGENTS.md §4.1)`. |
| `scripts/test-db.sh` | Lệnh `reset` / `push` / `dry-run`. Lấy DB URL qua guard Python, **không echo**. Đặt `npm_config_cache=$ROOT/.npm-cache`, `TEMP`/`TMP=$ROOT/.tmp`. Luôn gọi `npx --yes supabase@3.4.0 db <cmd> --remote="$SUPABASE_TEST_DB_URL" --yes` (reset thêm `--no-seed`). Từ chối đối số lạ. Không bao giờ gọi `supabase link` hay `--remote` trần. |
| `scripts/cleanup_test_cloud.py` | Qua guard; xóa `projects` tên `pytest-%` cùng dữ liệu con và object Storage dưới `{project_id}/`. `--check` thoát 1 nếu còn sót. |
| `init.sh` | Bước 3: có `.env.test` thì chạy guard chế độ kiểm tra (chỉ báo có/thiếu); thiếu chỉ `WARN`. |
| `tests/unit/test_cloud_guard.py` | Guard từ chối: ref trùng project chính, ref trùng `supabase/.temp/project-ref`, DB URL không chứa ref, key publishable, thiếu biến; thông báo lỗi không chứa key. Dùng `tmp_path`, không mạng. |
| `tests/integration/test_cloud_smoke.py` (marker `cloud`) | Kết nối project test, tạo + xóa một `projects` `pytest-*`, xác nhận không sót. |

**Kiểm chứng T0:** unit guard đạt; `bash scripts/test-db.sh dry-run` thoát 0; `bash scripts/test-db.sh reset` áp 7 migration cũ lên project test trống; `uv run pytest tests/integration --run-cloud -m cloud` đạt; `cleanup_test_cloud.py --check` thoát 0.

**Rủi ro T0:**
- Migration cũ có thể chưa từng chạy từ DB trống (trước đây áp tay lên project chính). Nếu `reset` lỗi ở migration cũ: **không sửa migration cũ**; dừng, ghi vào handoff, báo người dùng.
- `20261111000001_playbook_data.sql` seed playbook qua mạng, chậm; chấp nhận.
- Mạng chập chờn: retry theo `docs/RELIABILITY.md` §4; test cloud có timeout rõ.

---

## F003 — Contract dùng chung

**Mục tiêu:** `contracts/common.py` đúng §8.2–§8.4 và `canonical_hash()`.

**File tạo:**
- `contracts/__init__.py`, `contracts/common.py`
- `tests/unit/contracts/__init__.py`, `tests/unit/contracts/test_common.py`

**Nội dung:**
1. Sao đúng §8.2: kiểu `Identifier`, `GlobalId`, `Sha256`, `PhaseName`, `NonNeg`, `Positive`; lớp `Contract` (`extra="forbid"`); `Point3`, `BBox3`, `Dimensions`, `Stage`, `Severity`, `Issue`, `MissingData`, `Page`, `ToolResult[T]`, `RevisionRef`, `SourceRefs`, `EntityMeta`, `ValidationReport`, `EntityChange`, `RevisionDiff`, `DesignReason`, `ReviewStatus`, `DesignRevision[P]`.
2. §8.3: `DraftOperation`, `ModifyDraftInput`, `ModifyDraftOutput`.
3. §8.4: `SaveDraftOutput`, `GetDraftInput`, `GetDraftOutput`, `ArtifactRef`. (Các contract §8.6 như `PipelineStatusOutput` thuộc tool chung, **không** làm ở sprint này trừ khi F004 cần `StageStateView`.)
4. Hằng `ErrorCode` (StrEnum hoặc tập hằng) cho toàn bộ mã §8.5, để F004/F005 không viết chuỗi rời.
5. `canonical_hash(value) -> Sha256`: chuẩn hóa trước khi băm — sort key dict, số thực làm tròn 6 chữ số thập phân, `-0.0` → `0.0`, từ chối NaN/Inf, model Pydantic đi qua `model_dump(mode="json")`, JSON `separators=(",", ":")`, `ensure_ascii=False`, UTF-8, SHA-256 hex thường. Ghi rõ quy tắc trong docstring.

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| mypy strict | `uv run mypy contracts` (check.sh tự bật khi thư mục tồn tại) |
| Hash ổn định khi đảo khóa | `test_canonical_hash_ignores_key_order` |
| Hash ổn định sau chữ số thứ 6 | `test_canonical_hash_rounds_floats_to_6_decimals` (+ biên: khác ở chữ số thứ 6 → hash khác) |
| NaN bị từ chối | `test_canonical_hash_rejects_nan` |
| Trường lạ bị từ chối | `test_models_forbid_extra_fields` (tham số hóa qua mọi lớp `Contract`) |
| Ràng buộc kiểu | `test_globalid_pattern`, `test_sha256_pattern`, `test_toolresult_generic_roundtrip` |

**Kiểm chứng:** unit; integration/e2e không áp dụng (ghi lý do trong evidence).

---

## F001 — Schema runtime Supabase (cần T0 + `.env.test`)

**Mục tiêu:** một migration mới theo §4.2–§4.4. **Không sửa** migration cũ.

**File tạo:**
- `supabase/migrations/20261201000000_runtime_schema.sql` (timestamp mới hơn mọi file hiện có; nếu lớn, tách thành 2–3 file liên tiếp: bảng, RPC, storage).
- `tests/unit/database/test_revision_rows.py` (kiểm tra hàm dựng row Python ↔ cột SQL; cần một hàm thuần `revision_to_row()` sẽ dùng lại ở F002 — đặt trong `database/revision_rows.py`).
- `tests/integration/database/test_revision_rpc.py` (marker `cloud`, dùng fixture `cloud_client`/`cloud_project` của T0; **không** dùng `.env`).

**Nội dung migration:**
1. Bảng mới: `project_state`, `stage_states`, `design_contexts`, `design_revisions` (đủ `unique` và `check` §4.2), `artifacts`, `change_proposals`, `pipeline_events`, `agent_turns`.
2. Mở rộng `project_files.file_kind` (check constraint theo danh sách §4.2).
3. Đổi tên `phase1_questionnaire_revisions` → `questionnaire_revisions`, `phase1_custom_devices` → `project_custom_devices`; `project_id text` → `uuid` + FK `projects(id)` (chuyển kiểu có `using`, xử lý dòng không phải uuid: fail rõ, không xóa ngầm). Cập nhật RPC questionnaire cũ cho tên mới (tạo hàm mới; giữ hàm cũ nếu code Phase 1 còn gọi — ghi lại).
4. Bỏ cột `projects.phase` **chỉ khi** không còn code đọc nó; nếu còn, để lại và ghi TODO(F032).
5. Bảng cũ `phien_ban_phuong_an_bo_tri`, `panel_design_contexts`, `phien_ban_phuong_an_tu_dien`: **không xóa** trong sprint này (code Phase 1/2 cũ còn dùng; F010/F017 chuyển). Ghi lại.
6. RPC §4.3: `project_state_save`, `design_save_revision`, `design_approve_revision`, `stage_mark_applied`, `stage_reopen`, `context_register`, `artifact_set`. Mỗi RPC chạy trong một transaction, khóa theo project (`pg_advisory_xact_lock` như migration cũ), trả JSON `{status, row}` hoặc `{conflict: {code, ...}}` với mã §8.5.
7. RLS bật mọi bảng mới; `revoke all` từ `anon`, `authenticated`, `public`; `grant` cho `service_role`; RPC `security definer` + `set search_path = ''` + chỉ `service_role` được `execute`.
8. Bucket `artifacts`, `playbook-snapshots` (private), tạo bằng `insert into storage.buckets ... on conflict do nothing`.

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Migration áp dụng được | `bash scripts/test-db.sh reset` thoát 0 trên project test (ghi output vào evidence) + `test_migration_tables_exist` |
| Idempotent theo `request_id` | `test_save_revision_same_request_same_hash_returns_existing` |
| Khác hash → conflict | `test_save_revision_same_request_other_hash_conflicts` |
| Sai `expected_version` | `test_save_revision_wrong_expected_version_conflicts` |
| Supersede draft cũ | `test_save_revision_supersedes_previous_pending` |
| Từ chối duyệt khi invalid / hash lệch | `test_approve_rejects_invalid_validation`, `test_approve_rejects_hash_mismatch`, `test_approve_rejects_non_latest_version` |
| RLS chỉ service_role | `test_anon_cannot_read_runtime_tables` |

**Không** chạy migration lên project chính (chỉ project test qua `scripts/test-db.sh`). Áp dụng lên project chính là việc người dùng quyết định sau sprint; lưu ý migration đổi tên bảng `phase1_*` sẽ làm vỡ code của nhánh khác đang dùng project chính.

---

## F002 — Bỏ SQLite, store trên Supabase (cần F001)

**File tạo (`database/`):** `project_store.py` (mở rộng: `ProjectStore` với `get_state`, `create_state`, `save_state(expected_revision, patch)`), `revision_store.py` (`RevisionStore`: `save`, `get`, `latest`, `approve`, `mark_applied`, `reopen`, `stage_states`), `context_store.py` (`ContextStore`), `event_store.py` (`EventStore`: `append(run_id, seq, type, payload)`, `AgentTurnStore` hoặc phương thức `turns(project_id, stage, limit=20)`), `artifact_store.py` (`ArtifactStore`: upload tất định `upsert=false` + so SHA-256).

**Fake client:** `tests/fakes/fake_supabase.py` mô phỏng `table().select/insert/update` và `rpc()` cho các RPC F001 (logic conflict/idempotent viết lại trong Python, giữ giống SQL). Unit test dùng fake; integration dùng project test cloud (marker `cloud`).

**Chuyển đổi:**
1. Thay mọi chỗ dùng `ProjectMemory`/`SessionMemory` (danh sách ở §0) bằng store mới. Trạng thái `plan` lưu trong `SQLite` chuyển thành `stage_states(devices).draft_*` + `design_revisions`.
2. Lỗi `StateConflict` cũ → `VersionConflict` mang mã `VERSION_CONFLICT`; API hiện có map sang 409 (sửa hẹp trong `api/app.py`, không viết lại route — F030 làm sau).
3. Xóa `memory/`; bỏ `state_db` khỏi `config/settings.py` (để `playbook_path` lại cho F007); `electrical_design/export_tools.py` sửa hẹp hoặc ghi TODO(F032) nếu không chạy được nữa.
4. Xóa dòng `memory/project.py | forbidden-lib:sqlite3 | sqlite3` khỏi baseline.
5. Lịch sử hội thoại: đọc/ghi `agent_turns` theo `(project_id, stage)`, nạp tối đa 20 lượt cùng stage (§7.1).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Không còn import `sqlite3`, baseline giảm | `git grep -n "import sqlite3"` (theo cách hiểu B5) + `bash scripts/check-architecture.sh` với baseline 4 dòng |
| `save_state` sai revision → `VERSION_CONFLICT` | `tests/unit/database/test_stores_fake_client.py::test_save_state_conflict`, `tests/integration/database/test_project_state.py::test_save_state_conflict_cloud` |
| `agent_turns` theo stage | `test_agent_turns_filtered_by_stage_and_limited_to_20` |
| Upload tất định idempotent | `test_artifact_upload_same_sha_is_success`, `test_artifact_upload_other_sha_conflicts` |
| Luồng Phase 1 vẫn chạy | `tests/integration/agent/test_phase1_flow_fake_llm.py` dùng `tests/fixtures/Ifc4_SampleHouse.ifc` + `tests/fakes/scripted_llm.py` + fake store hoặc project test cloud |
| Restart giữa `RUNNING` | `test_restart_running_resets_with_interrupted` (RELIABILITY §6.2) |

---

## F004 — ToolRegistry chuẩn hóa và toolset theo stage (cần F003)

**File sửa/tạo:** `tools/registry.py`, `agent/pipeline.py` (chỉ phần `TOOLSETS`, `AGENT_FORBIDDEN_PATTERNS`, import `Stage` từ `contracts.common`), `config/logging.py` (tối thiểu, xem B6), `agent/agent.py` (sửa hẹp: bỏ tự bọc lỗi, dùng `ToolResult` từ registry), `tests/unit/tools/test_registry.py`, `tests/unit/agent/test_toolsets.py`, `tests/unit/config/test_logging.py`.

**Nội dung:**
1. `ToolRegistry.add(..., kind="agent"|"system")`; giữ `bound=`, `extra="forbid"`, `strict=True`, mô tả ≥ 40 ký tự.
2. `ToolRegistry.execute()` luôn trả `ToolResult` dạng dict: kết quả hợp lệ → `status` của tool; `ValidationError`/`ValueError`/`TypeError`/`KeyError` → `INVALID_TOOL_CALL`; exception khác → `TOOL_FAILED`, log `ERROR` có `exc_info`, `run_id`, `tool`, **không** đưa stack trace vào kết quả. Tool cũ trả dict thô: bọc thành `ToolResult(status="ok", data=...)` qua adapter để Phase 1 không vỡ (F010 mới đổi tên/contract tool).
3. `registry.subset(names)` hoặc `schemas(toolset=...)` để Agent chỉ thấy toolset của stage.
4. `TOOLSETS: dict[Stage, frozenset[str]]` theo §7.2; tool chưa tồn tại vẫn có tên trong TOOLSETS nhưng registry bỏ qua khi chưa đăng ký (ghi rõ trong docstring). Hàm `assert_toolset_safe()` từ chối tên khớp `*_approve`, `*_apply`, `export_*`, `stage_reopen`, gọi khi import module và khi dựng registry.
5. `config/logging.py`: `configure_logging(settings)`, `log_context(**fields)` dùng `contextvars`, JSON Lines `data/logs/app.jsonl` xoay vòng 10 MB × 5, `RedactSecretsFilter` (`sb_secret_*`, `sk-*`, JWT `eyJ...`).

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Không toolset nào chứa tool cấm | `test_toolsets_exclude_privileged_tools` (duyệt mọi stage), `test_assert_toolset_safe_rejects_approve` |
| Exception → `TOOL_FAILED`, log có `run_id` + tool, không lộ stack | `test_execute_wraps_exception_as_tool_failed`, `test_tool_failed_log_has_run_id_and_tool` (caplog), `test_tool_failed_result_has_no_traceback` |
| Sai schema → `INVALID_TOOL_CALL` | `test_execute_invalid_arguments` |
| Redaction | `test_redact_secrets_filter` |
| Không phá test cũ | `tests/unit/test_harness_smoke.py` vẫn đạt (nếu test smoke kỳ vọng `ValidationError` raise, **không** sửa ngầm: ghi lý do vào handoff nếu buộc phải đổi) |

---

## F005 — Orchestrator state machine toàn pipeline (cần F002, F004)

**File sửa/tạo:** `agent/pipeline.py` (`STAGE_ORDER`, `StageStatus`, `Phase`, `derive_phase(stage_states)`, bảng transition dạng dữ liệu + `check_transition(action, stage, states) -> None | raise TransitionError`), `agent/orchestrator.py` (viết mới), `tests/fakes/scripted_llm.py` (nếu F002 chưa tạo), `tests/unit/agent/test_pipeline_transitions.py`, `tests/integration/agent/test_orchestrator_fake_llm.py`.

**Thiết kế:**
1. `Orchestrator(project_store, revision_store, event_store, stage_runners: dict[Stage, StageRunner], appliers: dict[Stage, StageApplier])`. Runner/applier là giao diện (Protocol) để Phase 2/3 cắm vào sau; sprint này chỉ có runner `devices` (bọc Agent Phase 1) và fake cho stage khác trong test.
2. Hành động: `run_stage`, `modify_draft`, `approve`, `reopen`, `reconcile` (chỉ kiểm tra transition + gọi runner, logic đối soát thuộc F018), `accept_proposal` (chỉ kiểm transition, F019 làm đủ), `export` (kiểm transition, F029 làm đủ), `cancel`.
3. Một `asyncio.Lock` mỗi project; mọi ghi `project_state` qua `save_state(expected_revision)`.
4. `run_stage`: kiểm transition → `RUNNING` → runner → chỉ sang `IN_REVIEW` khi `stage_states.draft_version` tăng (đọc từ DB, không tin text LLM) → ngược lại về trạng thái cũ + `last_error`.
5. `approve`: kiểm draft mới nhất, `validation.valid`, hash, `SourceRefs` → RPC `design_approve_revision` (ghi `APPLYING` trước) → applier (idempotent) → `stage_mark_applied` → `APPROVED`; nếu `routing` thì gọi `run_stage(sizing)`.
6. Restart giữa `APPLYING`: `approve` gọi lại cho cùng kết quả (applier nhận cùng plan_id/version, path tất định).
7. `TransitionError` mang mã (`VERSION_CONFLICT` / mã transition riêng) để API map sang 409; **không** thêm endpoint mới (F030).
8. `Phase` lưu vào `project_state.phase` = `derive_phase(...)` sau mỗi chuyển trạng thái.

**Test (ánh xạ AC):**

| AC | Test |
|---|---|
| Mỗi dòng §3.4 có test dương + âm | `test_pipeline_transitions.py` tham số hóa: `run_stage` (stage trước chưa duyệt → lỗi), `modify_draft` (sai version), `approve` (invalid/hash lệch/không phải bản mới nhất), `reopen` (chưa từng duyệt → lỗi; downstream có duyệt → STALE, chưa duyệt → giữ NOT_STARTED), `reconcile` (không STALE → lỗi), `accept_proposal` (không pending → lỗi), `export` (sizing chưa APPROVED → lỗi) |
| Không lưu draft → không `IN_REVIEW` | `test_run_without_draft_does_not_enter_review` (scripted LLM không gọi `*_save_draft`) |
| Duyệt routing kích hoạt sizing | `test_approve_routing_triggers_sizing_run` (fake runner) |
| Crash ở `APPLYING` → chạy lại cùng kết quả | `test_approve_after_crash_in_applying_is_idempotent` (fake applier ném lỗi lần 1) — đếm số revision/artifact không tăng |
| Cancel giữ draft | `test_cancel_keeps_saved_draft_and_returns_to_review` |
| `derive_phase` | `test_derive_phase_examples` |

E2E: không áp dụng trong sprint (API mới thuộc F030) — ghi lý do trong evidence; nếu F002 giữ được route cũ, chạy thêm luồng Phase 1 qua API cũ như bằng chứng bổ sung.

---

## 4. Rủi ro chung

- Async test trên Windows sandbox từng bị treo socket asyncio (`session-handoff.md`); chạy async/API test với quyền phù hợp, không coi treo sandbox là lỗi orchestrator.
- `.env` trỏ Supabase **project chính**: test cloud chỉ đọc `.env.test` qua guard T0; guard từ chối khi ref trùng project chính.
- Sprint chỉ chuyển chỗ lưu trữ, chưa đổi tên tool Phase 1 (F010); không mở rộng phạm vi.
- `docs/` cũ (§17.1) và `electrical_design/` chưa xóa — thuộc F032, không đụng.

## 5. Điều kiện kết thúc sprint

Theo `sprint-contract.md` §5: mọi feature `pass` với evidence đạt AGENTS.md §6 hoặc `blocked` kèm lý do; `check.sh` + `check-architecture.sh` đạt; phiếu rubric đạt ngưỡng; `session-handoff.md` cập nhật.
