# MVP — Thiết kế hệ thống điện từ IFC kiến trúc

Backend Python 3.12 (`uv`), FastAPI, ifcopenshell, Supabase, LLM tool-calling cho nhà phố 2–5 tầng.
Kiến trúc đích: [docs/architecture.md](docs/architecture.md). Quy tắc làm việc cho Agent:
[AGENTS.md](AGENTS.md). Bàn giao phiên: [session-handoff.md](session-handoff.md).

## Chạy local

```sh
bash init.sh                      # uv sync, kiểm tra .env
uv run uvicorn api.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
```

Mở **http://127.0.0.1:8000** (frontend tối giản trong `api/static/`, §16.2). Cấu hình
`SUPABASE_URL`, `SUPABASE_KEY` (khóa server `sb_secret_*`/`service_role`), `LLM_PROVIDER`,
`LLM_MODEL` và khóa LLM trong `.env` (mẫu `.env.example`); áp migration trong
`supabase/migrations/` trước khi chạy.

API chuẩn (§16.1): `POST /projects` (upload IFC) → `/projects/{id}/questionnaire/...` →
`/projects/{id}/stages/{stage}/run|draft|draft/operations|approve|reopen|reconcile|revisions` →
`POST /projects/{id}/export`; tiến trình qua WebSocket `/projects/{id}/events`.

## Kiểm chứng

```sh
bash scripts/check.sh                           # lint + format + type check + feature_list + unit
bash scripts/check-architecture.sh              # ranh giới tầng
uv run pytest tests/integration --run-cloud     # Supabase project test riêng (.env.test)
uv run pytest tests/e2e                         # pipeline qua API, fake Supabase + LLM giả lập
```
