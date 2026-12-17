# Session handoff

Các phiên trước 2026-12-16 (Agent tự xây, F000–F051): `docs/archive/session-handoff-agent.md`.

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
