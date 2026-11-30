# Sprint contract — Sprint 1: Nền tảng

> Hợp đồng phạm vi giữa người dùng và coding Agent cho sprint hiện tại.
> Agent **không được** tự mở rộng phạm vi hoặc thay đổi tiêu chí chấp nhận. Muốn thay đổi thì đề xuất trong báo cáo cuối phiên và chờ người dùng sửa file này.

| Mục | Giá trị |
|---|---|
| Sprint | 1 — Nền tảng |
| Bắt đầu | 2026-11-30 |
| Tài liệu gốc | `docs/architecture.md` §3, §4, §8; `docs/RELIABILITY.md` |
| Feature trong phạm vi | F000, F001, F002, F003, F004, F005 (`feature_list.json`) |
| Thứ tự | F000 → F003 → F001 → F002 → F004 → F005 |

## 1. Mục tiêu sprint

Có một lõi chạy được: state của project và mọi revision nằm trên Supabase, contract dùng chung đã chốt, registry trả kết quả chuẩn, và orchestrator quản lý đủ 6 stage. Phase 0–1 hiện tại vẫn phải chạy được sau sprint (được phép đổi chỗ lưu trữ, chưa đổi tên tool).

## 2. Trong phạm vi

| ID | Phải giao |
|---|---|
| F000 | Harness: `AGENTS.md`, `init.sh`, `scripts/check.sh`, `scripts/check-architecture.sh` + baseline, `scripts/validate_feature_list.py`, `tests/{unit,integration,e2e}`, `feature_list.json`, file này, `evaluator-rubric.md`, `clean-state-checklist.md`, `docs/PRODUCT.md`, `docs/RELIABILITY.md`. |
| F003 | `contracts/common.py` đúng §8.2–8.4; `canonical_hash()`. |
| F001 | Một migration mới trong `supabase/migrations/` theo §4.2–4.4 (không sửa migration cũ). |
| F002 | `database/project_store.py`, `revision_store.py`, `context_store.py`, `event_store.py`, `artifact_store.py`; xóa `memory/`; bỏ `STATE_DB`. |
| F004 | `ToolRegistry` trả `ToolResult`; `agent/pipeline.py` với `TOOLSETS`. |
| F005 | `agent/pipeline.py` (`Stage`, `StageStatus`, `Phase`, `derive_phase`, transition) và `agent/orchestrator.py` mới. |

## 3. Ngoài phạm vi

- Playbook (F006, F007), đổi tên tool Phase 1 (F010), layer IFC (F011).
- Mọi tool Phase 2/3, SLD, export, frontend.
- Gọi LLM thật hoặc ghi lên Supabase **project chính** (chỉ dùng Supabase **project test riêng** theo `AGENTS.md` §4.1, hoặc fake client).

## 3a. Quyết định của người dùng (2026-12-01)

| # | Quyết định |
|---|---|
| D1 | Không dùng Supabase local (thiếu RAM). Test DB chạy trên một project Supabase cloud riêng cho test; Agent tự reset/push migration và ghi/xóa dữ liệu trên project đó không cần hỏi (`AGENTS.md` §4.1). Người dùng tự tạo project và điền `.env.test`. |
| D2 | Thứ tự giữ nguyên: F003 → F001 → F002 → F004 → F005. Trước F001 làm việc harness T0 (guard test cloud) trong `sprint-1-plan.md`. |
| D3 | IFC mẫu: `tests/fixtures/Ifc4_SampleHouse.ifc` (IFC4, 2 tầng "Ground Floor"/"Roof", 4 `IfcSpace`, 3 `IfcCovering`). |
| D4 | `Stage` chỉ định nghĩa trong `contracts/common.py`; `agent/pipeline.py` import lại. |
| D5 | F002 AC1 hiểu là: `git grep -n "import sqlite3"` không còn kết quả, trừ `scripts/check_architecture.py`. |
| D6 | `config/logging.py` tối thiểu (`configure_logging`, `log_context`, `RedactSecretsFilter`) làm trong F004. |

## 4. Tiêu chí chấp nhận

### F000 — Harness
1. `bash init.sh` thoát 0 trên clone sạch **không có** `.env`.
2. `bash scripts/check.sh` chạy đủ: ruff check, ruff format --check, mypy (package đích nếu có), validate `feature_list.json`, unit test.
3. `bash scripts/check-architecture.sh` thoát 1 khi thêm một import cấm mới (ví dụ `engines/x.py` import `supabase`), thoát 0 với baseline hiện tại.
4. `--write-baseline` từ chối khi có vi phạm mới.

### F003 — Contract dùng chung
1. `uv run mypy contracts` đạt ở chế độ strict.
2. `canonical_hash` cho cùng kết quả khi đảo thứ tự khóa và khi số thực khác nhau sau chữ số thập phân thứ 6.
3. Mọi model từ chối trường lạ (`extra="forbid"`).

### F001 — Schema runtime
1. `bash scripts/test-db.sh reset` (project test cloud) áp dụng toàn bộ migration không lỗi.
2. Test integration (marker `cloud`, chạy với `--run-cloud`): `design_save_revision` cùng `request_id` + cùng hash trả lại bản cũ; khác hash → conflict; sai `expected_version` → conflict.
3. `design_approve_revision` từ chối khi `validation.valid=false` hoặc `validated_payload_hash ≠ payload_hash`.

### F002 — Store trên Supabase
1. `grep -r "sqlite3"` trong mã nguồn (trừ `.venv`) không còn kết quả; dòng `memory/project.py` bị xóa khỏi `scripts/architecture-baseline.txt`.
2. `ProjectStore.save_state()` với `state_revision` sai trả `VERSION_CONFLICT`.
3. Luồng Phase 1 hiện có (questionnaire → đặt thiết bị → duyệt) vẫn chạy trong test integration với LLM giả lập.

### F004 — Registry và toolset
1. Test xác nhận không toolset nào chứa tên khớp `*_approve`, `*_apply`, `export_*`, `stage_reopen`.
2. Exception trong tool → `ToolResult(status="error", issues=[Issue(code="TOOL_FAILED")])`, log có `run_id` và tên tool, không lộ stack trace cho LLM.

### F005 — Orchestrator
1. Mỗi dòng của bảng transition §3.4 có ít nhất một test dương và một test âm.
2. Chạy Agent không lưu draft → stage không chuyển sang `IN_REVIEW`.
3. Giả lập crash sau khi ghi `APPLYING` → gọi lại `approve` cho cùng kết quả, không tạo bản ghi trùng.

## 5. Điều kiện kết thúc sprint

- Mọi feature trong phạm vi có `status: "pass"` với evidence đạt `AGENTS.md` mục 6, **hoặc** `blocked` kèm lý do cụ thể.
- `bash scripts/check.sh` và `bash scripts/check-architecture.sh` đạt.
- Điểm `evaluator-rubric.md` đạt ngưỡng.
- `session-handoff.md` cập nhật.
