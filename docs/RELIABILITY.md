# RELIABILITY — Logging, observability, idempotency, clean state

> Yêu cầu bắt buộc cho mọi code mới. Đánh giá bằng tiêu chí R7 trong `evaluator-rubric.md`.

## 1. Logging

### 1.1 Cấu hình

- Dùng module `logging` chuẩn, cấu hình **một lần** trong `config/logging.py::configure_logging(settings)`, gọi khi khởi động API hoặc CLI. Module khác chỉ dùng `log = logging.getLogger(__name__)`.
- Đầu ra:
  - stderr: dạng đọc được cho người (`%(asctime)s %(levelname)s %(name)s %(message)s` + ngữ cảnh).
  - `data/logs/app.jsonl`: **JSON Lines**, xoay vòng theo kích thước (10 MB × 5 file).
- Mức log lấy từ `LOG_LEVEL` (mặc định `info`).

### 1.2 Trường bắt buộc trong bản ghi JSON

| Trường | Ghi chú |
|---|---|
| `ts` | UTC ISO-8601 |
| `level`, `logger`, `msg` | |
| `project_id` | Khi có |
| `run_id` | Một lượt `run_stage`/`approve`/`reconcile`/`export` |
| `stage` | |
| `tool` | Khi log trong tool |
| `duration_ms` | Với thao tác đo thời gian |
| `error_code` | Mã §8.5 của `docs/architecture.md` khi có lỗi |

Ngữ cảnh `project_id`, `run_id`, `stage`, `tool` được gắn bằng `contextvars` (`config/logging.py::log_context(...)`), không truyền tay qua từng hàm.

### 1.3 Mức log

| Mức | Dùng khi |
|---|---|
| `DEBUG` | Chi tiết thuật toán (số nút đồ thị, vòng lặp sizing). Tắt mặc định. |
| `INFO` | Bắt đầu/kết thúc lượt chạy, chuyển trạng thái stage, lưu revision, apply, export (kèm `duration_ms`). |
| `WARNING` | Dữ liệu thiếu/chưa kiểm chứng, phương án dự phòng (`GEOMETRY_MISSING`), retry. |
| `ERROR` | Lỗi làm thất bại một thao tác; **luôn** kèm `error_code` và `exc_info` ở log (không trả stack trace cho LLM hay API). |

### 1.4 Không được log

- Giá trị trong `.env`: `SUPABASE_KEY`, API key LLM, `API_TOKEN`. Bộ lọc `RedactSecretsFilter` thay mọi chuỗi khớp `sb_secret_*`, `sk-*`, JWT (`eyJ...`) bằng `***`.
- Toàn bộ payload revision, prompt, hay nội dung IFC. Chỉ log kích thước, hash, số lượng thực thể.
- Dữ liệu cá nhân trong tên project (log `project_id`, không log tên).

## 2. Observability

| Nguồn | Nội dung | Người đọc |
|---|---|---|
| `pipeline_events` (Supabase) + WebSocket | Sự kiện theo `run_id`, `seq` tăng dần: phase, tool_start/result (tóm tắt), draft_saved, artifact, issue, proposal, error, done | Frontend, kỹ sư |
| `data/logs/app.jsonl` | Log kỹ thuật | Dev, coding Agent |
| `design_revisions.validation` | Issue theo thực thể | Kỹ sư |
| `agent_runs` / `agent_steps` (Supabase) + trang `/dev` | Trace đầy đủ mỗi lượt Agent: prompt, lịch sử, schema tool, phản hồi LLM (text, suy luận, usage token), tham số/kết quả tool (đã che secret). Quyết định người dùng 2026-12-08; nội dung này **không** ghi vào file log (§1.4) | Dev |
| `GET /health` | Process sống | — |
| `GET /readiness` | Đọc được bảng runtime, playbook, bucket; key là server key (không in giá trị) | Dev, `init.sh` |

Chỉ số tối thiểu (ghi vào log `INFO` cuối lượt chạy):

- Agent: số vòng, số tool call theo tên, số lỗi tool, tổng thời gian, token nếu provider trả về.
- Routing: số nút/cạnh đồ thị, thời gian dựng đồ thị, số route, số `NO_ROUTE`.
- Sizing: số vòng lặp, số tuyến phải tăng tiết diện, số `unresolved`.
- Export: kích thước file, số phần tử IFC theo loại, kết quả validate.

## 3. Xử lý lỗi

1. Lỗi nghiệp vụ dự kiến → trả `ToolResult`/HTTP với **mã chuẩn** (§8.5); không raise exception thô ra ngoài tầng tool/API.
2. `except Exception` chỉ được dùng **ở biên** (vòng lặp Agent, handler API, bước apply/export), phải log `ERROR` kèm `exc_info` và chuyển thành mã `TOOL_FAILED`/`500`.
3. Không nuốt lỗi im lặng (`except: pass`).
4. Thiếu dữ liệu → `status="partial"`/`"blocked"` + `missing_data`; **không** điền giá trị mặc định ngầm.
5. Thông báo cho kỹ sư bằng tiếng Việt; log kỹ thuật bằng tiếng Anh hoặc tiếng Việt đều được, nhưng phải có `error_code`.

## 4. Timeout và retry

| Thao tác | Timeout | Retry |
|---|---|---|
| Gọi LLM (một lần `generate`) | `LLM_TIMEOUT_S` (mặc định 120 s) | Tối đa 2 lần với lỗi mạng/429/5xx, backoff 2 s → 8 s |
| Đọc Supabase (select, download) | 30 s | Tối đa 3 lần, backoff 1 s → 4 s |
| Ghi Supabase (RPC, upload) | 60 s | **Chỉ** retry khi thao tác idempotent (có `request_id` hoặc object path tất định + SHA-256) |
| Dựng đồ thị routing / sizing | Không timeout cứng; log cảnh báo nếu > 60 s | Không |
| Lượt Agent | `MAX_AGENT_ROUNDS` vòng | Không tự chạy lại; kỹ sư bấm chạy lại |

## 5. Idempotency và toàn vẹn dữ liệu

- Mọi lệnh ghi revision mang `request_id`; cùng `request_id` + cùng `payload_hash` → trả bản đã có; khác hash → `VERSION_CONFLICT`.
- `project_state` dùng optimistic concurrency (`state_revision`).
- Ghi trạng thái `APPLYING` **trước** tác dụng phụ; apply/export chạy lại sau crash phải cho cùng kết quả (GlobalId tất định, object path tất định, upload `upsert=false` + so SHA-256).
- Duyệt yêu cầu `validated_payload_hash == payload_hash` và `SourceRefs` còn khớp.
- Engine, writer IFC, SLD, CSV **tất định**: không phụ thuộc thời gian hệ thống, thứ tự dict không sắp xếp, hay số ngẫu nhiên (nếu cần ngẫu nhiên thì seed cố định trong tham số).

## 6. Clean state

Định nghĩa: repository ở **clean state** khi phiên mới có thể clone → `bash init.sh` → làm việc, mà không cần biết gì ngoài các file trong repo.

1. Không có trạng thái chỉ nằm trong bộ nhớ process hoặc cache cục bộ. `data/` xóa đi không mất gì (tải lại từ Supabase).
2. Khởi động lại backend giữa lúc `RUNNING`: stage trở về trạng thái hợp lệ (`IN_REVIEW` nếu có draft, ngược lại trạng thái trước đó) với `last_error = "INTERRUPTED"`.
3. Khởi động lại giữa lúc `APPLYING`: orchestrator phát hiện và cho phép chạy lại `approve` (idempotent).
4. Test không để lại dữ liệu: dùng fake store hoặc Supabase project test riêng (`AGENTS.md` §4.1) và dọn bằng fixture; thư mục tạm dùng `tmp_path`.
   Vì `service_role` không có quyền `DELETE` trên bảng lịch sử, fixture dọn dữ liệu bằng kết nối Postgres của **project test** (`SUPABASE_TEST_DB_URL`, qua guard) trong `tests/support/cloud_cleanup.py`; không nới quyền để chữa test.
5. Không có process nền sau khi phiên kết thúc.

## 7. Kiểm thử độ tin cậy (bắt buộc cho feature có ghi dữ liệu)

| Loại test | Ví dụ |
|---|---|
| Idempotent | Gọi `design_save_revision` hai lần cùng `request_id` → một bản ghi |
| Xung đột | Hai lần lưu cùng `expected_version` → lần hai `VERSION_CONFLICT` |
| Crash giữa chừng | Fake storage ném lỗi sau khi upload → gọi lại apply thành công, không trùng |
| Redaction | Log một chuỗi chứa `sb_secret_x` → file log chỉ có `***` |
| Tất định | Chạy engine hai lần → cùng hash output |
| LLM giả lập | Agent chạy theo kịch bản tool call cố định (`tests/fakes/scripted_llm.py`), không gọi mạng |
