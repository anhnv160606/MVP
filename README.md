# Thiết kế điện từ IFC kiến trúc, qua Claude và ChatGPT

MCP server và bộ skill để Claude hoặc ChatGPT thiết kế hệ thống điện cho nhà phố 2–5 tầng từ file IFC, theo quy chuẩn trong playbook. Engine Python tính toán, AI chọn phương án, **kỹ sư duyệt trong Workbench**.

> Nhánh `MCP_SERVER` đang chuyển đổi: lõi và Workbench chạy được. MCP server mới có các tool chỉ đọc (M01 trong `feature_list.json`).

| Tài liệu | Nội dung |
|---|---|
| [docs/mcp-architecture.md](docs/mcp-architecture.md) | Kiến trúc đích, giao diện người dùng, bảo mật |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Các mốc, điểm quyết định |
| [docs/architecture.md](docs/architecture.md) | Đặc tả miền điện, engine, IFC, Supabase |
| [AGENTS.md](AGENTS.md) | Quy tắc cho coding Agent |
| [session-handoff.md](session-handoff.md) | Bàn giao phiên |

## Chạy Workbench

```sh
bash init.sh
uv run uvicorn api.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
```

Mở http://127.0.0.1:8000. Cần `SUPABASE_URL`, `SUPABASE_KEY` trong `.env` (mẫu `.env.example`) và đã áp `supabase/migrations/`.

## Chạy MCP server

```sh
uv run electrical-mcp serve     # Streamable HTTP ở http://127.0.0.1:8001/mcp (process riêng, cùng .env)
```

- Claude Code: `claude mcp add --transport http electrical-design http://127.0.0.1:8001/mcp`.
- Claude Desktop: thêm server stdio với lệnh `uv`, tham số `--directory <đường dẫn repo> run electrical-mcp stdio`. Đây là cầu nối tới cổng 8001, nên `serve` phải đang chạy.

Tool hiện có: đọc `project_list`, `workbench_open`, `pipeline_get_status`, `ifc_get_building_summary`, `ifc_get_spaces` (M01); phiên stage `stage_start`, `stage_submit`, `stage_cancel`, `pipeline_propose_change` (M02); stage `devices` `placement_get_draft`, `placement_modify_draft`, `ifc_get_placement_context` (M03); bảng hỏi qua chat `questionnaire_get_template`, `questionnaire_save_draft` (M04, chỉ lưu nháp, kỹ sư nộp ở Workbench); phương án tủ `panel_get_draft`, `panel_modify_draft` (M05, chỉ đọc và sửa nhỏ); routing và sizing `routing_get_draft`, `routing_modify_draft`, `sizing_get_draft`, `sizing_explain_entity` (M06). Không có tool duyệt, áp dụng, mở lại hay xuất. Chạy thử với Claude thật: [docs/decision-point-1.md](docs/decision-point-1.md).

## Kiểm chứng

```sh
bash scripts/check.sh                           # lint, format, type check, feature_list, unit
bash scripts/check-architecture.sh              # ranh giới tầng
uv run pytest tests/integration --run-cloud     # Supabase project test (.env.test)
uv run pytest tests/e2e                         # fake store, không mạng
```
