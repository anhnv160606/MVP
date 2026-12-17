# Session handoff

Các phiên trước 2026-12-16 (Agent tự xây, F000–F051): `docs/archive/session-handoff-agent.md`.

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
