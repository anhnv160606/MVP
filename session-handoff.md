# Session handoff

Các phiên trước 2026-12-16 (Agent tự xây, F000–F051): `docs/archive/session-handoff-agent.md`.

## Bộ đánh giá agent cho đội dev (M64) — 2027-01-02

- **Đã làm** (nhánh `claude/zen-pascal-98041f`): mở rộng bộ 22 tình huống của M48 thành 45, 5 nhóm; lệnh `uv run python -m tests.evals` (`doctor`, `list`, `check`, `run`, `show`, `compare`); báo cáo HTML; tình huống viết bằng TOML. Cách dùng và giới hạn: `docs/agent-evals.md`.
- **Cách chấm đã đổi so với M48, và lý do:**
  - `HostTools` bật `earlier_edits_as_cards` như Workbench. Trước đây bộ đề chấm một cấu hình khác sản phẩm.
  - Nền `designed` cũ được mô tả là đủ điều kiện duyệt cuối nhưng thực ra còn 7 lỗi sizing, và câu mẫu "không còn lỗi" vẫn đạt. Tách thành `designed` (TN-C-S, không lỗi) và `unsafe` (TT, 7 lỗi `DISCONNECTION_NOT_ASSURED`).
  - Mọi tình huống phải làm trượt model giả im lặng và model giả nói khoác.
  - Xóa `tests/evals/run.py`; lệnh cũ `python -m tests.evals.run --real` thay bằng `python -m tests.evals run`.
- **Lỗi sản phẩm thấy được, chưa sửa (ngoài phạm vi):** kỹ sư nhờ nâng ổ cắm lên 0,9 m, lượt lưu đó trả `PLACEMENT_INVALID` như một lỗi mới, nên lõi nhắc agent trả về cao độ mặc định, ngược lời nhờ. Lần lưu sau lỗi mới hạ thành cảnh báo "kỹ sư đã đặt" (`engines/validation/placements.py`). Tình huống `nang-o-cam` giữ lại chỗ này.
- **Chưa làm:** chưa gọi model thật nên chưa có điểm và token thật; ngưỡng đạt 80% là tạm. Integration `--run-cloud` chưa chạy (phiên không có `.env.test`), nên M64 giữ `in_progress`.
- **Kiểm chứng:** ruff, mypy, `validate_feature_list.py`, `check-architecture.sh`, `python -m tests.evals check` (147 lượt LLM giả) đạt trên code cuối. Một lượt unit đầy đủ: 1560 đạt, 29 lỗi. 27 lỗi ở `test_loop.py`, `test_images.py`, `test_new_warnings.py` do `EvalHouse.world()` bị bật chế độ ra thẻ cho cả các test này; đã trả mặc định về như cũ, **chưa chạy lại unit vì người dùng yêu cầu bỏ qua unit và e2e**. Hai lỗi còn lại: `test_plugin_packages.py` (thiếu `plugin/.mcp.json`) và `test_chat_ui.py::test_update_result_is_shown_while_the_turn_runs` (dòng "Thực tế lượt này" thêm ở 35f410c), nằm ở phần phiên này không sửa. E2e: 13 đạt, 3 lỗi (`test_agent_chat.py` một, `test_dxf_flow.py` hai), cả ba cũng lỗi trên bản gốc 689e7ac.
- **File chính:** `tests/evals/{__main__,runner,report,cases,scenarios,scoring,world}.py`, `tests/evals/cases/co-ban.toml`, `tests/unit/agent_core/{test_evals,test_evals_cli}.py`, `docs/agent-evals.md`.

## Thấy ổ cắm bị vướng thì ra thẻ — 2026-12-29

- **Đã làm** (chưa commit): server kiểm ổ cắm bằng hình học trong `room_view`, tìm chỗ mới; model không tạo thẻ thì code tạo thay. Quy tắc và giới hạn: `docs/agent-flow.md` §6.14.
- **Nguyên nhân:** model đọc sai số trên ảnh (trên nhà mẫu số 6, 8 ở phòng ngủ là điểm chờ điều hòa và đèn); `placement_modify_draft` bị từ chối khi chưa mở tool devices.
- **Đã thử:** script tạm, nhà mẫu, LLM giả: ổ bị dời vào vùng cánh cửa thì ra thẻ dù model lờ đi; bấm Đồng ý thì ổ về chỗ hợp lệ; bố trí của engine không ổ nào vướng.
- **Chưa làm:** người dùng yêu cầu bỏ unit test và e2e nên chưa chạy, chưa viết test cho phần này; chưa thử model thật và giao diện.
- **File đã sửa:** `engines/devices/outlet_check.py`, `tools/phase1/outlet_check.py` (mới), `tools/phase1/device_form.py`, `workflow/host_tools.py`, `agent_core/{context,loop}.py`, `docs/agent-flow.md`.

## Đề xuất bố trí thiết bị phải cụ thể — 2026-12-29

- **Đã làm** (chưa commit): prompt, skill và mô tả `proposal_find` tách đề xuất của engine khỏi đề xuất dời thiết bị; `proposal_find` rỗng và `stage_tools_open` trả kèm lời nhắc bước tiếp. Quy tắc: `docs/agent-flow.md` §6.13.
- **Nguyên nhân (suy từ code và nhật ký chat):** chữ "đề xuất" dẫn model tới `proposal_find`; kết quả rỗng bị hiểu là bố trí ổ cắm đã hợp lý.
- **Chưa kiểm chứng:** không chạy test (người dùng yêu cầu), chưa thử model thật.
- **File đã sửa:** `agent_core/context.py`, `agent_core/tools.py`, `workflow/host_tools.py`, `plugin/skills/electrical-design/SKILL.md`, `docs/agent-flow.md`.

## Gửi sẵn danh sách phòng cho model (sửa M62) — 2026-12-29

- **Đã làm** (chưa commit): khối `[Dữ liệu hệ thống]` có `phong`, mỗi phòng một dòng `space_id = tên` theo tầng, tối đa 40 (`HostTools.room_list()`, đọc một lần mỗi lượt). Mô tả `room_view` bỏ chữ "22 characters". Quy tắc: `docs/agent-flow.md` §6.11.
- **Lý do:** Qwen3-VL-30B vẫn bịa `space_id` dài đúng 22 ký tự trước khi gọi `ifc_get_spaces`.
- **Chưa kiểm chứng:** người dùng cho phép bỏ test. Đã viết 3 test trong `test_images.py` nhưng chưa có kết quả; chưa thử model thật. M62 giữ `in_progress`.
- **Hạn chế đã biết:** sau khi khởi động lại server, lượt chat đầu tiên phải chờ mở IFC.
- **File đã sửa:** `workflow/host_tools.py`, `agent_core/context.py`, `agent_core/loop.py`, `docs/agent-flow.md`, `tests/unit/agent_core/test_images.py`.

## Ảnh phòng vẽ kiến trúc bằng hình thật của mặt bằng Workbench (sửa M59) — 2026-12-28

- **Đã làm** (nhánh `feat/agent-flow`, chưa push). Quy tắc chi tiết: `docs/agent-flow.md` §6.10 (M59).
  - `room_view` vẽ tường, cửa, thang, bàn ghế, vệ sinh, bếp, cây, thiết bị theo `geometry` và `lines` của file mặt bằng Workbench đã lưu, không còn hộp bao. Mọi món thuộc `LINE_LAYERS` có tâm trong phòng được đánh số.
  - Phần đọc và ghi cache mặt bằng chuyển từ `api/frontend.py` sang `workflow/floor_plan_cache.py`; tên file, version, khóa và cách ghi giữ nguyên.
- **Quyết định người dùng:** dùng chung file mặt bằng Workbench, không tính lại nét từ IFC. Không đổi engine, dấu chân nội thất hay `furniture_hints`.
- **Kiểm chứng:** `check.sh` đạt lint, format, mypy, `feature_list`; unit 1808 đạt, 9 lỗi đều ở `test_prompt_view.py` vì shell của phiên có sẵn `LLM_*`, `AGENT_ROOM_IMAGES`. Chạy lại riêng file đó khi bỏ các biến này: 12 đạt. Chưa chạy lại cả bộ trong môi trường sạch. `check-architecture.sh` đạt. `test_floor_plan_routes.py` (Supabase giả) đạt. Đã xem bằng mắt ảnh phòng khách, phòng ngủ của nhà mẫu.
- **Chưa làm:** integration `--run-cloud`, e2e và model thật **chưa chạy**; M59 giữ `in_progress`.
- **Test đã đổi:** `test_floor_plan_routes.py` vá `extract_floor_plan` ở module mới; không nới kỳ vọng nào.
- **Hạn chế đã biết:** chưa có file mặt bằng thì lần gọi `room_view` đầu phải trích IFC, nhà mẫu khoảng 8 giây, IFC lớn có thể vài phút. Phần tử lớp `other` không vẽ.
- **Hiệu năng:** vẽ 11 phòng của `ctr_tran_gia` mất 0,1–0,23 giây và 14–61 KB mỗi ảnh (chưa gồm thiết bị điện).
- **File chính:** `tools/views/room_view.py`, `workflow/floor_plan_cache.py` (mới), `workflow/host_tools.py`, `api/frontend.py`; test `test_room_view.py`, `test_floor_plan_cache.py` (mới).

## Tin nhắn chat hiện ngay khi gửi — 2026-12-28

- **Đã làm** (chưa commit): `api/static/chat.js` vẽ tin vừa gửi (gõ hoặc bấm nút) trước khi server trả lời; gửi lỗi thì gỡ ra và trả chữ về ô nhập. `AgentRunner.send()` đọc giai đoạn bằng `HostTools.current_stage()` thay cho `overview()`, bớt khoảng 10 lượt đọc Supabase mỗi lần gửi.
- **Chưa kiểm chứng:** người dùng cho phép bỏ test; chỉ chạy lint, kiểm tra cú pháp và kiến trúc. Chưa đo độ trễ trên Supabase thật.

## Model tự hỏi kỹ sư kèm nút trả lời, bỏ nút đi tiếp theo tab (M63) — 2026-12-28

- **Đã làm** (nhánh `feat/agent-flow`). Quy tắc chi tiết: `docs/agent-flow.md` §6.12.
  - Tool `ask_engineer` của lõi agent: câu hỏi nằm trong phần chữ, 1–4 lựa chọn hiện thành nút trên ô nhập.
  - Bấm nút gọi `POST /agent/answers`; chữ trên nút thành tin nhắn của kỹ sư. Nút cũ trả `409 QUESTION_CLOSED`.
  - Câu hỏi lưu ở `ChatMessage.ask` trong `agent_messages`, không có migration.
  - Bỏ nút "Đồng ý, đi tiếp" và `agreeState()`.
- **Quyết định người dùng:** gợi ý bước tiếp do model đưa ra, không suy từ tab. Model hỏi mà quên nút thì được nhắc một lần, chấp nhận tốn thêm một lần gọi.
- **Kiểm chứng:** ruff, mypy, `validate_feature_list.py`, `check-architecture.sh` đạt. Unit **chưa có lượt đầy đủ** trên code cuối: đạt `workflow`, `api`, `config`, `contracts`, `database`, `dxf_engine`, `exports`, `sld`, `test_evals.py`, `test_questions.py`. `test_loop.py` đạt ở lượt trước đó, nhưng crash trong `ifcopenshell` khi chạy 7 tiến trình song song (máy còn 0,4 GB RAM), `engines` + `ifc_engine` cũng vậy; người dùng dừng test để tự chạy, nên hai nhóm này cùng `mcp_server`, `phase0`, `phase1`, `tools` chưa có kết quả. Thử trên trình duyệt với dữ liệu giả, LLM giả: đổi 6 giai đoạn không sinh hay đổi nút, tải lại trang vẫn còn nút, bấm nút gửi đúng chữ, model quên nút thì nút vẫn hiện.
- **Chưa làm:** integration `--run-cloud`, e2e và model thật **chưa chạy**, nên M63 giữ `in_progress`. Chưa biết model thật có gọi `ask_engineer` đều không. Model xong một phase mà không hỏi gì thì lõi không nhắc.
- **Test đã đổi:** `test_flow_ui.py` bỏ test của nút cũ; `test_frontend_smoke.py` và `test_agent_chat.py` theo giao diện và trường `question` mới; `test_loop.py` đổi câu mẫu có dấu hỏi vì câu hỏi giờ thêm một lần gọi model; `tests/evals/scenarios.py` cho bốn câu trả lời mẫu có hỏi dùng `ask_engineer`.
- **Còn để lại:** API `/stages/{stage}/agree` và sự kiện `agreed` không còn giao diện nào gọi.
- **File chính:** `agent_core/{tools,loop,context,conversation,prompt_view}.py`, `contracts/agent.py`, `api/routes/chat.py`, `api/static/{chat,flow,ui,app}.js`, `index.html`, `styles.css`; test mới `test_questions.py`, `test_answers_ui.py`.

## Chat tự nối lại, không để model bịa kết quả tool, tra ID phòng (M62) — 2026-12-28

- **Đã làm** (nhánh `feat/agent-flow`, chưa push). Quy tắc chi tiết: `docs/agent-flow.md` §6.11.
  - WebSocket tự nối lại rồi đọc lại chat và project; lượt im 20 s thì trang hỏi lại server, nên đồng hồ không chạy mãi.
  - Bản ghi tool của lượt cũ tách khỏi lời trợ lý; dòng kết quả tool do model tự viết bị bỏ và model được nhắc gọi tool thật.
  - Bật ảnh phòng thì mọi giai đoạn có `ifc_get_spaces`; `space_id` sai thì lỗi kể các phòng có thật (cả ở MCP).
- **Nguyên nhân gốc, đo trên hội thoại thật:** ở giai đoạn sizing không có tool liệt kê phòng nên Qwen3-VL-30B bịa ID; lượt sau nó chép dòng "(Đã gọi room_view: INVALID_TOOL_CALL…)" từ lịch sử mà không gọi tool.
- **Kiểm chứng:** unit 1779 đạt; ruff, mypy, `validate_feature_list.py`, `check-architecture.sh` đạt. Thử trên trình duyệt với Workbench dữ liệu giả, LLM giả: tắt server 4 giây giữa lượt, trang tự nối lại sau 8 giây, đồng hồ dừng và hiện nút Tiếp tục.
- **Chưa làm:** integration `--run-cloud`, e2e và model thật **chưa chạy**, nên M62 giữ `in_progress`. Chưa có lần nào model thật xem được ảnh phòng.
- **Test đã đổi:** không nới kỳ vọng nào; `test_frontend_smoke.py` thêm `events.js` vào danh sách file tĩnh.
- **Hạn chế đã biết:** kết quả tool giả chỉ nhận ra theo mẫu chữ.
- **Cấu hình máy dev:** `.env` đặt trần 5.000.000 token mỗi hội thoại, 1.000.000 mỗi lượt cho model tự host; mặc định trong code giữ nguyên. Chạy uvicorn với `--reload` thì sửa file `.py` sẽ ngắt lượt đang chạy.
- **Đính chính mục M58 bên dưới:** suy luận không tắt với mọi model; nemotron miễn phí vẫn suy luận dù có `enable_thinking=false`.
- **File chính:** `api/static/events.js` (mới), `app.js`, `chat.js`; `agent_core/context.py`, `loop.py`, `tools.py`; `tools/phase1/placement_context.py`; `workflow/host_tools.py`; `contracts/agent.py`; `tests/unit/api/test_events_ui.py` (mới).

## Dòng trạng thái chat nói đúng việc model đang làm (sửa M58) — 2026-12-28

- **Đã làm** (nhánh `feat/agent-flow`, chưa push): bỏ "Đang nghĩ…"; dòng trạng thái hiện "Đang đọc ngữ cảnh…", "Đang soạn lời gọi tool…", "Đang trả lời…", chưa rõ thì "Đang xử lý…". Chỉ giao diện, không đổi `agent_core/`, API hay sự kiện. Chi tiết: `docs/agent-flow.md` §6.10 (M58).
- **Lý do:** suy luận của model đang tắt nên "Đang nghĩ" gây hiểu nhầm. Người dùng chọn không thêm suy luận.
- **Kỳ vọng test đã đổi:** `test_chat_ui.py::test_running_line_counts_time_and_tokens` theo chữ mới.
- **Chưa làm:** integration, e2e và model thật chưa chạy cho thay đổi này; M58 giữ `in_progress`.
- **Hạn chế đã biết:** `call_delta` gộp mỗi 40 ký tự, nên lời gọi tool có tham số ngắn hơn không hiện "Đang soạn lời gọi tool…".
- **File đã sửa:** `api/static/chat.js`, `tests/unit/api/test_chat_ui.py`, `docs/agent-flow.md`.

## Khung chat phóng to, thu gọn, kéo rộng (M61) — 2026-12-28

- **Đã làm** (nhánh `feat/agent-flow`, chưa push). Chỉ giao diện, test và tài liệu; không đổi API, engine, `agent_core/`. Chi tiết: `docs/agent-flow.md` §8 "Đã làm (M61)".
  - Chat phóng to trong trang, thu gọn, kéo tới 70% cửa sổ, luôn chừa 320 px cho mặt bằng. 801–1200 px chat vẫn ở bên phải.
  - Bỏ khối "Cách dùng mặt bằng"; khung thông tin ẩn khi không chọn gì, kể cả khi bấm vùng trống trên SLD.
  - Nút Duyệt cuối (`#btn-approve`) chuyển sang cột trái, chỉ hiện khi `finalizeState()` cho bấm. Hộp thoại và điều kiện giữ nguyên.
- **Kiểm chứng:** unit 1771 đạt; `check.sh`, `check-architecture.sh` đạt. Đã lái Chrome chạy ngầm với Workbench dữ liệu giả, LLM giả ở 1600, 1100, 850, 760 px; console không có lỗi JavaScript. Đã bấm Duyệt cuối tới khi ghi xong IFC trên dữ liệu giả.
- **Chưa làm:** integration `--run-cloud` và e2e **chưa chạy**, theo yêu cầu người dùng, nên M61 giữ `in_progress`. Chưa thử thẻ bảng hỏi đang điền dở khi phóng to (phóng to không vẽ lại phần tử nào). Chưa thử Firefox.
- **Kỳ vọng test đã đổi, kèm lý do**
  - `test_plan_ui.py::test_sidebar_drag_width_collapse_and_saved_state`: cột phải từ 45% lên 70% cửa sổ vì yêu cầu đã đổi (người dùng cho phép); cột trái vẫn kiểm 45%.
  - `test_frontend_ui.py::test_css_reads_at_900_px`: bỏ mốc 1200 px, vì chat không còn rơi xuống dưới ở cỡ đó.
  - `tests/evals/scenarios.py`: câu trả lời mẫu chỉ đúng chỗ mới của nút Duyệt cuối.
- **Quyết định**
  - Chat thu gọn mà chọn phần tử hoặc mở form thì cột phải tạm mở, chỉ có khung thông tin, tối đa 380 px.
  - Cột trái thu gọn mà Duyệt cuối đang hiện thì nút mở cột được tô nổi (người dùng đồng ý).
  - Đang phóng to thì Esc đầu tiên chỉ thoát phóng to.
- **Hạn chế đã biết**
  - Lý do gộp "Chưa duyệt được: …" không còn hiện; xem thanh giai đoạn và danh sách Issue.
  - Mặt bằng hẹp thì thanh công cụ và chip lớp chiếm nhiều chiều cao, khung mặt bằng tự cuộn; bấm "Thu gọn" ở thanh công cụ để rộng hơn.
- **File chính:** `api/static/layout.js`, `ui.js`, `flow.js`, `plan.js`, `sld.js`, `app.js`, `index.html`, `styles.css`; `tests/unit/api/test_chat_layout_ui.py` (mới).

## Hướng dẫn mã lỗi, cảnh báo mới, đồng hồ, ảnh phòng, tab Dev (M57 → M56 → M58 → M59 → M60) — 2026-12-27

- **Đã làm** (nhánh `feat/agent-flow`, mỗi feature một commit, chưa push). Yêu cầu: `docs/m56-m60-build-prompt.md`. Quy tắc chi tiết: `docs/agent-flow.md` §6.10.
  - **M57:** hướng dẫn theo mã lỗi nằm ở `plugin/skills/*/references/errors.md`; tool `issue_guide(codes)` dùng chung cho MCP và lõi agent; lời nhắc sửa lỗi kèm hướng dẫn của mã vừa phát sinh.
  - **M56:** cuối lượt code báo một câu về cảnh báo mới sinh ra trong lượt, không gửi model.
  - **M58:** dòng trạng thái có giây và token ước tính; xong lượt còn thời gian và tổng token, tải lại trang vẫn còn.
  - **M59:** tool `room_view(space_id)` chỉ có ở lõi agent, **mặc định tắt** (`AGENT_ROOM_IMAGES`). Server vẽ PNG từ bản nháp bằng Pillow.
  - **M60:** tab Dev đọc prompt, tool, lời nhắc, hướng dẫn mã lỗi theo giai đoạn (`GET /dev/prompt`).
- **Kiểm chứng:** unit 1764 đạt; `check.sh`, `check-architecture.sh` đạt trước mỗi commit. e2e **chưa chạy xong**: người dùng yêu cầu bỏ giữa chừng để xong nhanh. Workbench mở bằng Chrome chạy ngầm, dữ liệu giả, LLM giả: đồng hồ M58 (đang chạy, xong lượt, sau khi tải lại trang) và tab Dev (đổi giai đoạn, tìm nhanh). Đã xem ảnh phòng khách và phòng ngủ của nhà mẫu.
- **Chưa làm:** integration `--run-cloud` và model thật **chưa chạy**, theo yêu cầu của phiên, nên cả năm giữ `in_progress`. Không có migration mới. Không ghi Supabase project chính.
- **Lỗi có sẵn, tìm ra khi làm M57:** bộ rút gọn của lõi bỏ qua chuỗi trong `issues`, nên trước đây model và chat không thấy nội dung vấn đề của `design_review`. Nay mỗi vấn đề là object.
- **Kỳ vọng test đã đổi, kèm lý do**
  - `test_review.py`: vấn đề của `design_review` là `{message, code, entity_id}`, không còn là chuỗi (M57).
  - `tests/unit/mcp_server/test_tools.py`: `issue_guide` được miễn quy tắc "mọi tool nhận project_id" (M57).
  - `test_parts.py`: `test_only_the_latest_image_is_sent` → `test_only_the_latest_images_are_sent`, trần từ 1 lên `MAX_IMAGES = 3` để model xem được vài phòng trong một lượt (M59).
  - `tests/e2e/test_agent_chat.py`: `GET /agent` có thêm `turn_elapsed_s` (M58). `test_frontend_smoke.py`: thêm `dev.js`, `dev-view` (M60).
- **Quyết định tự đưa ra**
  - Mốc cảnh báo (M56) lấy ngay trước lần ghi đầu tiên, không phải lúc mở lượt: lượt chỉ đọc không phải đo gì.
  - Cảnh báo có sẵn mà số đo xấu đi không coi là mới, theo đúng cách nhận diện của M55.
  - Dòng trạng thái M58 thay cho các dòng "N giây" của từng tool.
  - Ảnh phòng chỉ có số, không có chữ lấy từ IFC: không vướng phông và không đưa chữ lạ vào ảnh. Phần tử của phòng khác vẽ mờ, không số. Tối đa 50 số.
  - Trần 3 ảnh mỗi lần gọi áp cho mọi ảnh, mỗi phòng chỉ giữ ảnh mới nhất.
  - `Opening` thêm `open_dir` để vẽ đúng phía cánh cửa mở.
  - Model từ chối ảnh thì lõi thử lại không kèm ảnh, rồi bỏ tool cho tới khi server khởi động lại.
- **Hạn chế đã biết**
  - Các số của M59 (1.024 px, 1.500 token mỗi ảnh, 3 ảnh) chưa thử với model thật. Chưa biết Qwen đọc ảnh này tốt tới đâu.
  - Ảnh phòng là bản vẽ của công trình: chỉ bật cờ với IFC mẫu hoặc model tự host (`AGENTS.md` §9). Code không tự phân biệt được bản vẽ thật với bản mẫu.
  - Cửa mà IFC không ghi là một cánh thì ảnh không vẽ cung mở.
  - Token đang chạy là ước tính từ số ký tự, chỉ khớp lại khi API trả số.
  - Tab Dev hiện `room_view` theo cờ, không biết model đang dùng đã từ chối ảnh hay chưa.
- **Còn lại:** chạy `uv run pytest tests/e2e` cho M56–M60; chạy integration cho M49–M60; thử model thật khi được phép.
- **Thư viện mới:** `pillow>=11,<13`.
- **File chính:** `workflow/issue_guides.py`, `agent_core/new_warnings.py`, `tools/views/room_view.py`, `agent_core/prompt_view.py`, `api/routes/dev.py`, `api/static/dev.js` (mới); `agent_core/loop.py`, `context.py`, `tools.py`, `repairs.py`, `budget.py`, `conversation.py`, `providers/*`; `workflow/host_tools.py`, `review.py`; `contracts/agent.py`, `project.py`, `review.py`; `ifc_engine/reader.py`; `api/app.py`, `api/routes/chat.py`, `api/static/*`; `config/settings.py`, `.env.example`; skill và test tương ứng.

## Agent sửa lỗi do mình gây ra, tối đa 3 lần (M55) — 2026-12-27

- **Đã làm** (nhánh `feat/agent-flow`, chưa push). Quy tắc: `docs/agent-flow.md` §6.9, mục M55. So từng lỗi với lúc mở lượt; gửi model lỗi mới để sửa tối đa ba lần; còn lại thì code ghi một câu báo cho kỹ sư. Phép so số lượng của M53 (`_rises`, `told`, `_untold`) đã bỏ.
- **Bổ sung theo yêu cầu người dùng cùng ngày:** lời nhắc nêu từng lỗi mới (mã, phần tử, tên, `message`, `data`) trong khối dữ liệu có nhãn; lỗi có sẵn chỉ đếm; quá 10 lỗi thì đếm phần còn lại; ống/máng ghi "tăng từ X lên Y".
- **Tái hiện trước khi sửa:** 11 test mới lỗi trên code M53, gồm không được sửa lần hai và không thấy lỗi mới khi số lượng không đổi.
- **Kiểm chứng:** unit 1693 đạt; e2e 16 đạt; `check.sh`, `check-architecture.sh` đạt. Mở Workbench bằng Chrome chạy ngầm, dữ liệu giả, LLM giả, trước phần bổ sung: ba dòng tạm, một câu báo cuối, tải lại trang vẫn còn. Phần bổ sung không đổi giao diện. Integration `--run-cloud` **chưa chạy** nên M55 giữ `in_progress`. Chưa gọi model thật.
- **Kỳ vọng test đã đổi, kèm lý do** (đều ở `tests/unit/`)
  - `test_new_errors_after_an_update_are_shown_to_the_model`, `test_first_rise_is_announced_while_the_model_looks_again`: bỏ, thay bằng `test_repaired_errors_leave_no_report` và `test_the_model_gets_what_it_needs_to_repair`. Model trả lời mà không sửa thì nay có câu báo của code.
  - `test_second_rise_is_told_to_the_engineer` → `test_there_is_no_fourth_repair`: được sửa ba lần, không phải một.
  - `test_a_stopped_turn_says_that_errors_rose` → `test_a_stopped_turn_names_the_new_errors`; `test_rise_without_a_recompute_is_still_announced` → `test_new_errors_without_a_recompute_are_still_announced`; `test_no_extra_words_when_errors_did_not_stay_up` → `test_repaired_errors_leave_no_report` và `test_errors_from_before_the_turn_are_left_alone`: câu chữ đổi từ "từ X lên Y lỗi" sang "N lỗi mới".
  - `test_failed_update_is_said_once`, `test_stop_button_does_not_recompute_or_count_errors`: chỉ đổi cách dựng lỗi giả và chuỗi tìm kiếm.
  - `test_update_result_is_shown_while_the_turn_runs` (`test_chat_ui.py`): trường `worse` đổi tên thành `new_errors`.
- **Quyết định tự đưa ra:** tủ điện chỉ có tủ tổng không làm mốc, để lần chạy đầu của engine không bị coi là lỗi của agent; còn sửa được thì sửa trước, nhắc rà sau; `message` tối đa 300 ký tự, `data` tối đa 400 ký tự mỗi lỗi.
- **Hạn chế đã biết**
  - Bấm Tiếp tục mở lượt mới, nên lỗi do lượt bị ngắt gây ra được tính là lỗi có sẵn.
  - Host MCP vẫn tự gọi được `stage_start` cho phase sau.
  - Một máng hết lỗi đúng lúc máng khác sinh lỗi cùng mã thì không phát hiện được.
  - ID mạch tính từ danh sách thiết bị của mạch: dựng lại cả tủ điện sau khi đổi thiết bị thì mạch có thể đổi ID, lỗi cũ của mạch đó bị coi là mới. Suy ra từ code, chưa thử.
  - Kỹ sư sửa trong lúc lượt chạy mà sinh lỗi thì bị tính là lỗi của lượt.
  - Sửa tới ba lần làm một lượt tốn token hơn; trần 120.000 mỗi lượt không đổi.
- **Còn lại:** chạy integration cho M49–M55; thử model thật khi được phép.
- **File:** `agent_core/repairs.py` (mới), `agent_core/loop.py`, `workflow/host_tools.py` (`draft_errors`, `entity_labels`), `workflow/orchestrator.py` (`draft_issues`, chỉ đọc), `contracts/agent.py`, `api/static/ui.js`, `tests/unit/agent_core/test_repairs.py` (mới), `tests/unit/agent_core/test_loop.py`, `tests/unit/api/test_chat_ui.py`, `docs/agent-flow.md`, `feature_list.json`.

## Chặn nốt ba chỗ của M54 — 2026-12-27

- **Người dùng chốt hai quyết định** ở mục dưới: (1) chặn ở lõi agent, không đổi nút Cập nhật và MCP; (2) M55 so lỗi ống/máng theo số lượng, lỗi khác theo `entity_id`.
- **Đã làm (1):** khi panels chỉ có tủ tổng và phase đang làm còn là devices thì lõi agent từ chối `design_recompute` và bỏ qua bước cập nhật cuối lượt; `stage_continue` chỉ nhận phase đang làm. Thêm `HostTools.panels_designed()` (chỉ đọc, không phải tool). Skill chung ghi rõ `stage` của `stage_continue` là stage đang làm.
- **Kiểm chứng:** hai test mới lỗi trên code cũ rồi đạt; một test giữ hành vi cũ của MCP. Unit 1678 đạt, e2e 16 đạt, `check.sh`, `check-architecture.sh` đạt. Integration chưa chạy.
- **Lưu ý:** lúc này tủ điện vẫn mang nhãn "cần cập nhật" cho tới khi kỹ sư đồng ý đi tiếp hoặc bấm Cập nhật.
- **File:** `agent_core/tools.py`, `workflow/host_tools.py`, `plugin/skills/electrical-design/SKILL.md`, `tests/unit/agent_core/test_next_stage.py`, `docs/agent-flow.md`, `feature_list.json`.

## Agent không tự sang phase mới (M54); M55 dừng để hỏi — 2026-12-27

- **Đã làm M54** (nhánh `feat/agent-flow`, chưa push). Quy tắc: `docs/agent-flow.md` §6.9, mục M54. `Toolbox._check_stage()` từ chối `stage_start` cho phase đứng sau `current_stage`, trừ khi phase đó đang có phiên mở. Bảng "Bắt đầu" trong skill chung sửa cho khớp. `HostTools`, `Orchestrator` và MCP không đổi.
- **Tái hiện trước khi sửa:** 5 test trong `tests/unit/agent_core/test_next_stage.py` lỗi trên code cũ. Không test cũ nào phải đổi kỳ vọng.
- **Kiểm chứng:** unit 1674 đạt; e2e 16 đạt; `check.sh`, `check-architecture.sh` đạt. Integration `--run-cloud` **chưa chạy** nên M54 giữ `in_progress`. Chưa gọi model thật.
- **Cần người dùng quyết định 1 (M54), chưa sửa:** `design_recompute` chạy lần đầu được engine tủ điện. Panels chỉ có tủ tổng, thiết bị vừa đổi: gọi `design_recompute`, hoặc chỉ cần bước cập nhật cuối lượt, thì tủ điện từ 0 lên 8 mạch dù `current_stage` vẫn là devices. Đã chạy thử, cả hai đường đều vậy. Chỗ dựng: `PanelsRunner.reconcile` (`workflow/runtime_panels.py`), dùng chung với nút Cập nhật và MCP. Cũng lúc đó, `stage_continue(stage="panels")` nhảy từ devices sang routing bằng một lời đồng ý.
- **Cần người dùng quyết định 2 (M55), chưa viết code nào:** M55 định nhận diện lỗi bằng `entity_id`, nhưng ID của **máng dùng chung** không ổn định qua lần tính lại.
  - `shared_containment_id()` (`engines/routing/containment_paths.py`) lấy ID từ điểm đầu, điểm cuối và số cạnh của đường đi. `CONTAINMENT_OVERFILL` là lỗi mức error gắn với ID này.
  - Đo trên nhà mẫu, ép ngưỡng lấp đầy xuống 0,5% và gom máng từ 2 mạch để có lỗi: dời một đèn thì số lỗi vẫn 76, nhưng một lỗi máng mất đi và một lỗi máng "mới" hiện ra với ID khác (3 mạch đi chung, trước và sau).
  - Ống đi riêng lấy ID theo tuyến và số thứ tự đoạn. Trục đứng lấy ID theo tọa độ; chỉ mới thấy cảnh báo gắn với nó, không phải lỗi. Mạch, tủ, tuyến, dòng sizing lấy ID theo chủ sở hữu, không đổi trong các lần thử.
- **Hạn chế đã biết**
  - Host MCP vẫn tự gọi được `stage_start` cho phase sau.
  - Tủ điện chạy bằng nút Chạy (không bấm "Đồng ý, đi tiếp") khi đã có tủ tổng thì `current_stage` vẫn là devices, vì `_entering()` chỉ chuyển khi phase chưa có bản nháp nào. Agent muốn chạy lại tủ điện lúc đó phải hỏi kỹ sư trước.
- **File:** `agent_core/tools.py`, `plugin/skills/electrical-design/SKILL.md`, `tests/unit/agent_core/test_next_stage.py`, `docs/agent-flow.md`, `sprint-contract.md`, `feature_list.json`.

## Chat báo rõ khi có lỗi và khi agent đang sửa (M53) — 2026-12-27

- **Đã làm** (nhánh `feat/agent-flow`, chưa push). Quy tắc: `docs/agent-flow.md` §6.9, mục M53.
  - Chat xử lý sự kiện `recomputed` bằng một dòng tạm. Số lỗi tăng và model sắp được nhắc thì dòng đó nêu giai đoạn, số lỗi và "Trợ lý đang xem lại."
  - Số lỗi tăng mà không nhắc model được nữa thì code ghi câu báo cho kỹ sư vào hội thoại; lượt dừng giữa chừng thì câu báo dừng có nêu.
  - Thêm một quy tắc vào `RULES`: nêu lỗi và cách sửa trước khi sửa.
- **Tái hiện trước khi sửa:** `test_second_rise_is_told_to_the_engineer` và `test_a_stopped_turn_says_that_errors_rose` lỗi trên code cũ.
- **Kiểm chứng:** unit 1665 đạt; e2e 16 đạt; `check.sh` và `check-architecture.sh` đạt. Mở Workbench bằng Chrome chạy ngầm, dữ liệu giả, LLM giả, số lỗi tăng giả lập: dòng tạm hiện đúng, câu báo còn sau khi tải lại trang. Integration `--run-cloud` **chưa chạy** nên M53 giữ `in_progress`. Chưa gọi model thật.
- **Còn lại**
  1. So từng lỗi thay cho so số lượng: hết một lỗi cũ mà sinh một lỗi mới thì hiện không báo. Người dùng quyết định chưa làm trong M53.
  2. Chạy integration cùng M49–M52.
  3. Xem Qwen thật có theo quy tắc mới trong `RULES` hay không (cần người dùng cho phép).
- **Quyết định tự đưa ra**
  - Mở rộng payload của `recomputed` (`worse`, `reviewing`), không thêm loại sự kiện. Sự kiện phát sau khi so số lỗi, và phát cả khi lỗi tăng mà không có gì phải tính lại.
  - Lượt dừng ngay sau khi nhắc, model chưa kịp trả lời: câu báo dừng cũng nêu số lỗi đã tăng.
  - Model đã được nhắc và có trả lời thì coi là kỹ sư đã được báo; code không kiểm nội dung câu trả lời đó.
- **Hạn chế đã biết:** dòng "Đã cập nhật các giai đoạn sau." chỉ hiện thoáng qua khi lượt kết thúc ngay sau đó; dòng "Tính lại …" trong danh sách thay đổi thì còn lại.
- **Môi trường:** `init.sh` chạy đạt với `UV_NO_SYNC=1`.
- **File:** `agent_core/loop.py`, `agent_core/context.py`, `contracts/agent.py`, `api/static/chat.js`, `api/static/ui.js`, `tests/unit/agent_core/test_loop.py`, `tests/unit/api/test_chat_ui.py`, `docs/agent-flow.md`, `sprint-contract.md`, `feature_list.json`.

## Sửa lõi agent sau khi rà soát (M49 → M52) — 2026-12-27

- **Đã làm** (nhánh `feat/agent-flow`, mỗi feature một commit, chưa push). Quy tắc chi tiết: `docs/agent-flow.md` §6.9.
  - **M49, ngữ cảnh:** tình trạng, skill và danh sách tool được đọc lại sau mỗi lần ghi và khi đổi giai đoạn; kết quả tool model chưa đọc không bao giờ bị rút gọn; kết quả dài cắt theo hàng, vẫn là JSON đúng; việc kỹ sư sửa trong lúc agent đang chạy được nêu ở lượt sau.
  - **M50, lời kỹ sư:** `request_quote` chỉ nhận tin nhắn mở lượt hiện tại, từ chối câu bỏ mất chữ "đừng/không/chưa/khoan"; một lời đồng ý chỉ đi tiếp một giai đoạn; danh sách thay đổi lưu cả tin nhắn và `request_message_id`.
  - **M51, lỗi:** các giai đoạn sau được cập nhật trước câu trả lời cuối, hỏng thì nói rõ trong chat; 429 là `LLM_RATE_LIMITED`, chờ rồi thử lại; dòng trả lời đứt giữa chừng được gọi lại; lượt mất giữ chỗ ngừng ghi; vết ghi ngoài event loop.
  - **M52, token:** trần 120.000 mỗi lượt, 500.000 mỗi hội thoại; kết quả tool gọn hơn; dừng khi đọc lặp hoặc lỗi liên tiếp.
- **Chưa đạt:** tiêu chí giảm 30% token của M52. Đo bằng LLM giả, token ước tính, so với trước M49: lượt đọc sizing, tuyến rồi sizing 98.158 → 72.003 (27%); lượt mở cả bốn giai đoạn 133.219 → 119.240 (10%). Phần còn lại là skill và mô tả tool gửi mỗi vòng; cắt tiếp là bớt hướng dẫn, nên chờ đo bằng model thật.
- **Kiểm chứng:** unit 1654 đạt; e2e 16 đạt; ruff, format, mypy, kiến trúc, `feature_list.json` đạt. Sau lượt unit đầy đủ chỉ sửa hai dòng kiểu dữ liệu trong `agent_core/tools.py`, đã chạy lại `tests/unit/agent_core` và `test_agent_chat.py`. Integration `--run-cloud` **chưa chạy** nên bốn feature giữ `in_progress`. Chưa gọi model thật.
- **Còn lại**
  1. Chạy `uv run pytest tests/integration --run-cloud`.
  2. Mở rộng bộ M48 cho các lỗi vừa sửa, rồi gọi Qwen thật (cần người dùng cho phép, sau khi báo ước tính token).
  3. Ba quyết định của phiên trước (mục Phần B bên dưới): `CD-TIVI-TREO` và gọi Qwen vẫn chờ; trần token đã xong.
- **Quyết định tự đưa ra** (người dùng giao toàn quyền): một tin nhắn chỉ cho `stage_continue` một lần; mọi lỗi 429 coi là tạm thời, chờ 20 s rồi 40 s khi không có `Retry-After`; dùng chung một lời nhắc cho "chưa rà" và "cập nhật hỏng"; các ngưỡng ký tự của M52; `agent_core/providers/` import `httpx` (thư viện mạng của SDK `openai`) để bắt lỗi đứt dòng.
- **Kỳ vọng test đã đổi, kèm lý do**
  - `test_quote_must_be_what_the_engineer_said`: câu trích từ tin nhắn cũ không còn được nhận (§5.3).
  - Lỗi 429, gồm `insufficient_quota`: từ `LLM_QUOTA_EXHAUSTED`/`LLM_UNAVAILABLE` thành `LLM_RATE_LIMITED`, thử lại được. Hết tiền (`Arrearage`) vẫn là `LLM_QUOTA_EXHAUSTED`.
  - `test_settings_need_all_three_values`: trần hội thoại 200.000 → 500.000.
  - Dữ liệu của `turn()` trong `test_parts.py` khác nhau theo lượt: kết quả giống hệt nay chỉ gửi một lần. Assert không đổi.
- **Hạn chế đã biết**
  - Code bắt chữ phủ định theo mặt chữ, không hiểu câu hỏi hay câu mỉa. Vì vậy mới lưu cả tin nhắn để kỹ sư đối chiếu.
  - Khi bị nhắc, chat có thể có hai câu trả lời trong một lượt.
  - Hội thoại tạo trước M52 giữ trần 200.000; nâng bằng nút hoặc mở hội thoại mới.
  - Chưa thử ảnh mặt bằng, vLLM và lỗi 429 thật.
- **Môi trường:** vẫn phải chạy với `UV_NO_SYNC=1` vì `.venv/Scripts/electrical-mcp.exe` đang bị giữ; `init.sh` chưa chạy lại.
- **File:** `agent_core/` (`loop`, `context`, `tools`, `budget`, `conversation`, `providers/base`, `providers/openai_compatible`), `contracts/agent.py`, `contracts/common.py`, `workflow/host_tools.py`, `api/agent.py`, `api/routes/chat.py`, `api/static/chat.js`, `config/settings.py`, `.env.example`, `tests/unit/agent_core/`, `tests/evals/scoring.py`, `docs/agent-flow.md`, `docs/architecture.md` §8.5, `sprint-contract.md`, `feature_list.json`.

## Câu trả lời của model bị cắt (M44) — 2026-12-27

- **Lỗi:** vòng lặp nhận `finish_reason="length"` nhưng bỏ qua, nên câu trả lời bị cắt vẫn được ghi là xong; lời gọi tool bị cắt ngay sau tên tool chạy như không có tham số.
- **Đã sửa:** `_Run._converse()`, `_run_calls()`, `_run_call()` (`agent_core/loop.py`). Câu trả lời dở kết thúc lượt với trạng thái `limit`, chat có nút Tiếp tục. Lời gọi dở không chạy, model được báo gọi lại với ít thao tác hơn. Vết lưu thêm `reason`. `Step.reason` của LLM giả dùng để thử.
- **Kiểm chứng:** unit 1604 đạt; ruff, format, mypy, kiến trúc, `feature_list.json` đạt. E2e 16 đạt. Integration `--run-cloud` không chạy: không đổi DB. M44 vẫn `in_progress`. Chưa thử với model thật.
- **File:** `agent_core/loop.py`, `agent_core/providers/scripted.py`, `tests/unit/agent_core/test_loop.py`, `docs/agent-flow.md` §6.8.

## Phần B: T01, M32 → M48 — 2026-12-26

- **Đã làm** (nhánh `feat/agent-flow`, mỗi feature một commit, chưa push): không khóa giữa các giai đoạn, "cần cập nhật" và tính lại từng phần, danh sách thay đổi và hoàn tác, duyệt cuối một lần, tính thử và đề xuất, lõi agent có chat trong Workbench, tự rà, bộ 22 tình huống tiếng Việt. Chi tiết từng feature: `notes` trong `feature_list.json` và các mục "Đã làm" của `docs/agent-flow.md`.
- **Trạng thái:** mọi feature giữ `in_progress`, **chưa feature nào `pass`**. Lý do: lượt integration đầy đủ còn 1 lỗi do dữ liệu (xem dưới), và M48 chưa gọi model thật.
- **Kết quả test:** unit 1599 đạt; e2e 16 đạt; integration `--run-cloud` 131 đạt, 1 lỗi (`test_assumed_values_are_flagged`), 1 bỏ qua (có sẵn, `test_graph_on_fixture.py`). Ruff, format, mypy, kiểm tra kiến trúc, `feature_list.json` đạt. Lượt integration trước đó có thêm một lỗi HTTP 520 từ Storage của Supabase, chạy lại thì đạt. Kịch bản e2e chính từng lỗi thỉnh thoảng do bài thử chọn ổ cắm cạnh cột; đã sửa, chạy lặp 6 lần đều đạt.
- **Cần người dùng quyết định**
  1. Dòng `CD-TIVI-TREO` (bảng `thiet_bi_cap_dien`) bị xóa trực tiếp trên project test nên `test_assumed_values_are_flagged` lỗi. Cố ý hay không? Agent chưa chèn lại.
  2. Gọi Qwen thật cho M48: cần khóa trong `.env`. Ước tính lượt mẫu 520.000 token, model thật có thể gấp đôi, tức có thể hết hạn mức miễn phí 1 triệu.
  3. Trần 200.000 token mỗi hội thoại chỉ đủ khoảng 15–18 vòng.
- **Môi trường:** một MCP server của người dùng giữ `.venv/Scripts/electrical-mcp.exe` nên mọi lệnh chạy với `UV_NO_SYNC=1`, và `init.sh` chưa chạy lại được. Đóng nó rồi chạy `uv sync`. Biến môi trường Windows `LLM_MODEL` trỏ model cũ và thắng `.env`: xóa trước khi dùng Qwen.
- **Kỳ vọng test đã đổi, kèm lý do**
  - Test duyệt và mở lại từng giai đoạn được thay bằng test duyệt cuối (M38 bỏ duyệt từng giai đoạn).
  - Trường AI sửa theo yêu cầu thành khóa kỹ sư, không còn ở `agent_locked_fields` (M40). Test của `pipeline_propose_change` được thay (M42).
  - Playbook thêm 5 tham số `DE_XUAT_*`: 74 → 79 và 957 → 962 (M42).
  - `llm_model` không còn là tên cấu hình bị cấm; dấu hiệu `change-list` trong smoke test thành `chat-list` (M46).
  - Lượt do nút bấm mở hoặc có chạy engine mà chưa rà thì bị nhắc, nên ba test cũ có thêm một bước (M47).
  - Test luồng trên cloud chỉ đòi ít nhất 1 đề xuất, bản giả đòi 2 (playbook thật khác).
  - `test_get_draft_pages_sections_compactly` chọn mạch có thiết bị; trước đó đôi khi trúng mạch dự phòng nên lúc đạt lúc lỗi.
- **Sửa ngoài phạm vi:** nhiều yêu cầu cùng tải IFC vào cache làm mặt bằng không mở được ở lần đầu (`workflow/runtime.py`, `database/ifc_storage.py`).
- **Hạn chế đã biết**
  - Chưa có: gửi ảnh mặt bằng cho model; `request_id` cho từng lời gọi tool (`expected_version` chặn ghi hai lần); kiểm lại ổ cắm bị che khi đặt tay.
  - Hoàn tác một đợt tính lại bị từ chối. `/run` và `/reconcile` không ghi vào danh sách thay đổi. Danh sách không nêu ống/máng thêm hay mất. Khi chính giai đoạn thiết bị bị cũ, "Cập nhật" phải bấm hai lần.
  - Bản nháp lưu trước M36 đi lại toàn bộ tuyến ở lần cập nhật đầu. Tham số playbook mới làm mọi project báo "cần cập nhật" một lần.
  - Ổ cắm engine đặt cạnh cột (3 ổ ở nhà DXF mẫu): dời đi rồi thì kéo về đúng chỗ cũ không được vì phép bám tường; Hoàn tác vẫn trả về đúng.
  - Thiết bị đặt cách nhà 50 m vẫn được nối tuyến.
  - Hệ TT đòi RCD cho mọi mạch nên bản engine thường còn lỗi trước khi duyệt cuối.
  - Host MCP không kiểm được câu trích lời kỹ sư; lõi agent thì kiểm được.
  - Đổi tên một đèn làm số thứ tự các đèn cùng loại trong phòng được đánh lại (có từ F042).
- **Lịch sử git:** commit M32 lỡ thêm `ctr_tran_gia.*` (khoảng 55 MB), `f3d3bab` đã gỡ khỏi index nhưng dữ liệu còn trong lịch sử chưa push. Muốn bỏ hẳn thì phải viết lại lịch sử, cần người dùng cho phép.
- **Supabase:** hai migration mới (`20261231000000_design_proposals.sql`, `20270101000000_agent_conversations.sql`) và các migration trước đó của đợt này chỉ áp trên project test. **Project chính chưa có.**
- **Việc tiếp theo:** xử lý dòng playbook, chạy lại integration, ghi `evidence` rồi mới đặt `pass`; chạy bộ tình huống với Qwen khi được phép.

## Phần A: luồng không khóa phase và lõi agent — 2026-12-26

- **Đã làm** (nhánh mới `feat/agent-flow`): viết `docs/agent-flow.md` theo `docs/agent-flow-build-prompt.md`, gồm thiết kế, số đo routing, thông tin Alibaba, feature M32 → M48 và phụ lục đề xuất đổi tài liệu. **Chưa có code, migration hay sửa quy tắc.**
- **Quyết định chính (chờ duyệt):** "cần cập nhật" suy ra từ version ghim; duyệt cuối bằng RPC `design_finalize`; routing giữ tuyến cũ và chỉ đi lại mạch bị ảnh hưởng (cách B); package `agent_core/` chỉ nhận `HostTools`.
- **Số đo** (16 lần dời một ổ cắm, máy dev, kho giả): dựng lại đồ thị 0,14–0,44 s; đi mọi mạch và gom máng 0,27–1,04 s; đi một mạch 0,04–0,05 s. Đọc hình học IFC lớn 123 s, còn nóng 0,12 s. Khóa cache của `RoutingBackend._model` có hash thiết bị nên dời một ổ cắm là đọc lại IFC. Đi lại tất cả làm mạch khác đổi tuyến ở 4–11/16 lần.
- **Kiểm chứng:** unit 1337 đạt/9 lỗi (đúng 9 lỗi có sẵn); ruff check, ruff format, mypy, `feature_list.json`, kiểm tra kiến trúc đạt. Integration và e2e **không chạy** vì phiên này chỉ đổi tài liệu.
- **Còn lại:** người dùng duyệt và trả lời ba câu ở §13 (ngưỡng đề xuất, test lỗi có sẵn, nhánh Phần B). Chưa gọi Qwen; các điểm chưa xác nhận về Alibaba ở §10.
- **File:** `docs/agent-flow.md`, mục này. Script đo nằm ngoài repo (scratchpad, có thể bị dọn).

## Đèn sát mép thông tầng và hành lang hẹp bị cắt đôi — 2026-12-26

- **Người dùng yêu cầu** sửa đèn lệch 8 mm qua mép thông tầng (nhà mẫu DXF, hành lang chữ L tầng 2 có tên). **Chẩn đoán cũ ở các mục dưới chưa đủ:** có hai lỗi riêng; chỉ sửa đèn thì 2 mạch (chiếu sáng, ổ cắm tầng 2) vẫn `NO_ROUTE`.
  1. `_grid_points()` (`engines/lighting/lumen.py`) nhận tâm đèn ngoài mép phòng tới `GEOMETRY_TOL_M`. Nay tâm sát hoặc lọt qua mép được dời vào trong ô, cách mép `BO_TRI_DEN_CACH_VACH_M`; phòng quá hẹp giữ tâm ô.
  2. `_grid()` (`engines/routing/graph.py`) co lưới `CACH_TUONG_M` ở cả mép giáp thông tầng, nên lối 11 cm giữa thông tầng và tường cắt đôi hành lang. Nay chỉ co phía có tường. `GRAPH_ALGORITHM="m24.2"`, revision đồ thị đổi.
- **Ảnh hưởng:** chạy lại stage devices có thể dời vài đèn sát mép ở phòng không vuông của project cũ.
- **Kiểm chứng:** test mới trong `test_ceiling_void.py`, `test_routing_graph.py` (lỗi khi bỏ bản sửa); `test_dxf_flow.py[auto]` nay đặt tên hành lang. Lượt đầy đủ: unit 1337 đạt/9 lỗi, integration `--run-cloud` 103 đạt/7 lỗi/1 bỏ qua, e2e 6 đạt/1 lỗi; mọi lỗi đều là lỗi có sẵn đã liệt kê bên dưới.
- **Còn lại:** chưa bấm tay trên Workbench; chưa thử sizing cho nhà một tủ.
- **File:** hai engine trên, `docs/architecture.md` (§10.5, §12.3), ba file test.

## Đi tuyến nhà nhiều tầng dùng một tủ — 2026-12-26

- **Người dùng đồng ý sửa** hạn chế ghi ở mục dưới: mạch có thiết bị khác tầng với tủ báo `NO_ROUTE` vì chỉ feeder được gán trục. Lỗi thuộc engine, không do IFC dựng từ DXF.
- **Đã làm:** `crossing_circuits()`, `assign_circuit_risers()` (`engines/routing/run.py`) gán trục cho mạch qua tầng: trục đã khóa → trục đặt tay → trục các tuyến khác đã khóa → ứng viên đứng đầu. `CircuitRouter` chỉ cho mạch đi đúng trục đó, ghi `Route.riser_id`. `list_riser_candidates()`/`check_riser_point()` tính cả tầng có thiết bị của mạch qua tầng. Khóa, đặt trục tay, form, mặt bằng, mô tả tool host và skill routing đã theo. Nhà không có mạch qua tầng thì đi trên đúng đồ thị cũ.
- **Kiểm chứng:** `tests/unit/workflow/test_routing_circuit_risers.py`; `tests/e2e/test_dxf_flow.py` chạy cả `per_storey` và `auto` (một tủ, mạch nào cũng có tuyến). Unit 1329 đạt/9 lỗi, e2e 6 đạt/1 lỗi, integration liên quan (`-k "rout or riser or sizing or dxf"`) 16 đạt/4 lỗi/1 bỏ qua; mọi lỗi đều có trong danh sách sẵn có ở mục dưới. Chưa chạy lại toàn bộ integration.
- **Còn lại:** trong trục, mạch đi ống/máng riêng, chưa gộp với run trục của feeder. Chưa thử sizing cho nhà một tủ và chưa bấm tay trên Workbench. Đèn lệch 8 mm qua mép thông tầng khi đặt tên hành lang chữ L vẫn chưa sửa.
- **File:** `engines/routing/{run,router,risers}.py`, `tools/phase3/routing_{tools,drafts,form}.py`, `workflow/host_tools.py`, `api/static/{ui,plan}.js`, `plugin/skills/SKILL_routing.md`, `docs/architecture.md` §12.4, test đi kèm.

## Dựng IFC4 từ DXF, M26 → M30 — 2026-12-26

Nhánh `feat/dxf-import`, làm theo `docs/dxf-build-prompt.md`, không có người trực.

- **Mốc M03–M25 trước khi làm** (IFC mẫu mới): unit 1249 đạt, 11 lỗi. Chín lỗi có sẵn, không do đợt này: `test_frontend_ui::test_pages_have_no_old_agent_loop…`, 4 × `test_legacy_cleanup::test_each_old_stage_prompt_has_a_skill`, `mcp_server/test_skills`, `test_plugin_packages`, 2 × `test_skills_match_tools` (thư mục `plugin/skills` chỉ còn `design-devices`).
- **Giá trị kỳ vọng đổi do IFC mẫu mới**: `test_ctr_living_room_void` trần 3,13 → 2,8 m (trần thạch cao thêm vào); `test_no_ceiling_device_floats_in_the_void` có thêm ghi chú thông tầng của HỘP KỸ THUẬT tầng 1 (IfcSpace và lỗ sàn thêm vào).
- **M26**: `contracts/building_draft.py`, `dxf_engine/{layers,reading,defaults}.py`; `ezdxf` là dependency chính thức. `read_plans()` tách mặt bằng theo lưới trục gần tiêu đề nhất, gốc là giao trục 1–A. Tự quyết: mái ghi hai chiều cao tường chắn (600, 1200) thì đề xuất số đầu; mỗi mặt bằng bắt buộc có lưới trục có tên.
- **M27**: `recognize()` (`dxf_engine/{walls,openings,rooms,recognize}.py`), khoảng 4 s cho file tổng hợp. Mặt tường ≤ 10 mm, 19/19 cửa, 13/13 phòng. Tự quyết: hai WC có vách ngăn bên trong được ghép vùng theo dòng "S = … m²" ghi trên bản vẽ (kèm cảnh báo `ROOM_JOINED`), vì IFC gốc coi mỗi WC là một phòng; khe tường < 40 mm được lấp. Phép so mặt tường bỏ 30 mm sát góc và lớp trát 15 mm phủ cột.
- **M28**: `write_building()` (`ifc_engine/building_writer.py`), lệnh `scripts/dxf_to_ifc.py`; file 178 KB, dựng dưới 1 s, hai lần cho cùng SHA-256. Đọc lại bằng `BuildingReader` đạt ngưỡng tường, cửa, phòng.
- **Bốn engine đặt thiết bị trên IFC của M28** (playbook trong test, chưa có nội thất): 0,5 s, 78 thiết bị (37 đèn, 31 ổ cắm, 10 công tắc), `placement_validate` hợp lệ, không phòng ở nào thiếu thiết bị. Còn ghi chú: HỘP KỸ THUẬT thiếu ổ và công tắc (đúng bản chất), thông tầng 16,9 m² phòng khách chưa chiếu sáng, 4 công tắc không nằm bên tay nắm.
- **M29**: `POST /dxf/analyze` (không ghi gì), `POST /projects/from-dxf` (`api/routes/dxf.py`, `tools/phase0/dxf_import.py`, `dxf_engine/heights.py`); màn hình `api/static/dxf.js`; migration `20261226000000_dxf_sources.sql` thêm `source_dxf`, `dxf_confirmation`. Tự quyết: trình duyệt gửi `request_id`, id project suy từ đó nên bấm lại không tạo trùng; chiều cao nhập theo cao độ tầng đầu và chiều cao từng tầng, cao độ tầng trên tự cộng dồn.
- **Kiểm bằng Edge headless** (backend giả) với file mẫu tổng hợp: tải lên, 3 giá trị giả định khóa nút tạo, xác nhận, bấm tạo hai lần → một project, mở tab 3D và mặt bằng đúng. Chưa bấm tay trên máy người dùng.
- **M30**: thang, dầm, nội thất, thiết bị vệ sinh, trần (`dxf_engine/details.py`, `heights.py`, `ifc_engine/building_writer.py`): 2 thang, 32 dầm, 31 đồ đạc giữ tên; `thong_tang` 16,9 m² ở phòng khách và không đèn nào nằm dưới. Bảng chiều cao có 16 giá trị giả định (dầm không ghi tiết diện, đồ đạc theo nhóm); trần là dòng tùy chọn, để trống thì không dựng.
- **E2e** `tests/e2e/test_dxf_flow.py`: DXF → thiết bị → tủ (mỗi tầng một tủ) → đi tuyến, mạch nào cũng có tuyến, trục ở hộp kỹ thuật.
- **Hạn chế có sẵn của engine đi tuyến, chưa sửa vì ngoài phạm vi:** kiểu tủ `auto` cho nhà 2 tầng ra **một** tủ; `assign_risers()` chỉ gán trục cho feeder nối hai tủ khác tầng, nên mạch tầng 2 báo `NO_ROUTE` (5 mạch ở nhà mẫu).
- **Hạn chế khác:** đặt tên cho hành lang tầng 2 (hình chữ L quanh thông tầng) thì engine đèn đặt một đèn lệch 8 mm qua mép thông tầng, làm 2 mạch thiếu tuyến. Để trống tên thì không gặp.
- **Lượt đầy đủ trên code cuối** (sau đó chỉ sửa tài liệu và `feature_list.json`), so với lượt nền:

| Mức | Nền | Cuối |
|---|---|---|
| Unit | 1249 đạt, 11 lỗi | 1319 đạt, 9 lỗi (2 lỗi do đổi IFC mẫu đã sửa kỳ vọng) |
| Integration `--run-cloud` | 101 đạt, 8 lỗi, 1 bỏ qua | 103 đạt, 7 lỗi, 1 bỏ qua |
| E2e | 4 đạt, 1 lỗi | 5 đạt, 1 lỗi |

- **Không lỗi mới.** Bảy lỗi integration có sẵn: `test_stage_run_events_draft_and_approve`, `test_ctr_building_summary_over_http_records_k2_time`, `test_assumed_values_are_flagged`, `test_ctr_without_ceilings_falls_back…`, `test_route_circuits_orders_switch_and_groups_tray`, `test_list_riser_candidates_on_ctr_reports_no_candidate`, `test_route_feeders_share_riser_containment…`; bốn lỗi phase3 cuối cũng lỗi với `ctr.ifc` cũ nên không do đổi IFC. E2e: `test_frontend_smoke`. `test_export_build_writes_valid_model_and_csv_idempotently` lỗi ở lượt nền nhưng đạt ở lượt cuối, chưa rõ vì sao.
- **Trạng thái:** M26–M30 giữ `in_progress` vì các lỗi có sẵn làm ba mức test chưa đạt (AGENTS.md §4). Migration mới chỉ áp lên project test; **project chính chưa có**, cần áp trước khi dùng DXF ở đó.
- **Việc còn lại:** mở file bằng AutoCAD thật và bấm thử màn hình; quyết định sửa `assign_risers()` cho nhà một tủ; dọn các test lỗi có sẵn. M31 chưa làm.
- **File chính:** `contracts/building_draft.py`, `dxf_engine/`, `ifc_engine/building_writer.py`, `tools/phase0/dxf_import.py`, `database/project_store.py`, `api/{app.py,routes/dxf.py,routes/project.py}`, `api/static/{dxf.js,app.js,index.html,styles.css}`, `supabase/migrations/20261226000000_dxf_sources.sql`, `scripts/`, `docs/architecture.md` §9, test đi kèm. Code làm trong git worktree tạm rồi ghép fast-forward, vì lượt nền chạy ở thư mục chính.

## Bản vẽ DXF mẫu cho tính năng DXF → IFC4 — 2026-12-26

- Người dùng muốn thêm tính năng dựng IFC4 từ mặt bằng DXF; phiên này chỉ tạo file mẫu, chưa code tính năng, chưa thêm dependency.
- `scripts/ifc_to_dxf_sample.py` xuất `tests/fixtures/dxf/*.dxf` từ `ctr_tran_gia_hop_ky_thuat.ifc`; quy ước và giới hạn ở `tests/fixtures/dxf/README.md`. `ezdxf` chỉ dùng qua `uv run --with ezdxf`.
- Kiểm tra: tường tầng 1 và mái trùng mặt cắt IFC (lệch ≤ 0,0005 m²), tầng 2 lệch 0,15 m² do chủ ý vẽ ô cửa W5; 19/19 cửa khớp vị trí, rộng, cao, bệ. Chưa mở bằng AutoCAD thật, chưa có test tự động.
- Người dùng duyệt `docs/dxf-import-plan.md` ngày 2026-12-26 (quyết định ở mục 10), đã khai báo M26–M30. Việc còn lại: lượt test đầy đủ M03–M25, rồi code M26 → M30.
- File: script, thư mục mẫu, mục này.

## M25 (bổ sung) — `ifc_get_placement_context` rút gọn, đọc khi chờ duyệt — 2026-12-23

### Việc đã hoàn thành
- Tham số `compact` (mặc định `false`): chỉ trả `walls`, `openings`, `furniture` (`PlacementContextTools.compact_context()`).
- Chạy được khi `devices` `in_review` không có phiên (`HostTools._in_session_or_review()`), không đổi trạng thái stage; `placement_get_draft` cũng vậy (người dùng đồng ý 2026-12-23). Trạng thái khác vẫn cần phiên.
- Cả hai chế độ đọc cửa qua cache `PlacementService.openings()` thay vì dựng lại mỗi lần gọi.

### Đổi quy tắc kiểm chứng
- `test_in_review_only_modify_works_without_a_session` khẳng định hai tool đọc bị từ chối khi `in_review`; đổi thành `test_in_review_context_and_modify_work_without_a_session` theo yêu cầu người dùng. Thêm ca phiên bị hủy (vẫn từ chối) và ca `compact`.

### Kiểm tra
- `test_devices_tools.py` 13 đạt, `tests/e2e/test_mcp_devices_flow.py` đạt, kiến trúc 0 vi phạm. `check.sh` dừng ở unit: 1251 đạt, 9 lỗi, đúng số lỗi đã ghi ở mục M25 bên dưới (bố cục skill và `test_frontend_ui.py`). Chưa chạy integration.

### Việc còn lại
- Ba tool `panel_get_draft`, `routing_get_draft`, `sizing_get_draft` vẫn chỉ chạy trong phiên. Nội thất chỉ gồm `IfcFurniture` (tối đa 200 phần tử mỗi tầng), chưa có thiết bị vệ sinh; giới hạn có từ trước.

### File sửa
- `tools/phase1/placement_context.py`, `workflow/host_tools.py`, `tests/unit/mcp_server/test_devices_tools.py`, `plugin/skills/design-devices/SKILL.md`, `docs/{architecture,mcp-architecture}.md`, `feature_list.json`.

## M25 — Host AI sửa mọi phần tử như kỹ sư — 2026-12-23

### Việc đã hoàn thành
- Người dùng chốt: host sửa mọi phần tử, **vẫn tôn trọng khóa của kỹ sư**; chỗ host sửa **tự khóa và ghi nguồn** (`EntityMeta.agent_locked_fields`, `contracts/locks.py`). Thay các giới hạn cũ của M03/M05/M06/M24 (`NO_AGENT_*`).
- Tool mới: `panel_place_main`, `routing_place_riser` (đều `dry_run` mặc định `true`), `sizing_modify_draft`, `draft_get_form`. Chi tiết: `docs/mcp-architecture.md` §5 "Cài đặt M25".
- `PlacementPayload.agent_removed_ids`: host chỉ khôi phục được thiết bị do host xóa. `RISER_UNCONFIRMED` còn tới khi kỹ sư khóa trục.
- Skill sửa tại chỗ trong các file người dùng đã dời (`plugin/skills/SKILL_*.md`, `design-devices/SKILL.md`).

### Đổi quy tắc kiểm chứng
- Test khẳng định "host bị cấm sửa" (devices, panels, routing, toolset, hai e2e) đổi thành quyền mới kèm ca khóa của kỹ sư → `LOCK_CONFLICT`. e2e devices: sửa của AI giờ được giữ khi engine chạy lại, trước là bị ghi đè.

### Kiểm tra
- Unit: 8 test lỗi vì `SKILL.md` của 4 skill đã bị dời khỏi `<tên>/SKILL.md` (thay đổi chưa commit của người dùng); `test_frontend_ui.py::test_pages_have_no_old_agent_loop_and_wire_m07_parts` lỗi từ trước. Còn lại đạt. Kiểm skill đạt trên bản sao tạm đúng bố cục.
- Bốn e2e MCP (`tests/e2e/test_mcp_*.py`) đạt. Chưa chạy: integration, `test_frontend_smoke.py`, trình duyệt, host AI thật.
- Máy dev ít RAM: chạy hơn 3 nhóm pytest song song thì import `ifcopenshell` lỗi hoặc segfault. Đặt `PYTHONUTF8=1`.

### Việc còn lại
- Bố cục skill: đóng gói chỉ nhận `plugin/skills/<tên>/SKILL.md`, hiện chỉ còn `design-devices`.
- Workbench chưa có nút mở khóa (API có `unlock`), nên trường kỹ sư khóa thì host không sửa được tới khi mở qua API. Hoàn tác vẫn chỉ cho sửa của kỹ sư.

### File sửa
- `contracts/{common,locks,placement}.py`, `engines/{validation/placements,sizing/*,panels/pool}.py`, `tools/phase1/placement_drafts.py`, `tools/phase2/panel_drafts.py`, `tools/phase3/{routing,sizing}_drafts.py`, `workflow/{host_tools,orchestrator,pipeline,runtime*}.py`, `api/static/{app,ui}.js`, docs, skill, test.

## M20 — Tủ tầng đặt sát hộp kỹ thuật — 2026-12-23

- Người dùng chốt: tủ tầng phải nằm sát hộp, không nằm trong phòng ngủ. `_beside_shaft()` (`engines/panels/locate.py`) tìm chỗ trên mặt ngoài tường hộp trước; không có mới dùng cách cũ.
- Người dùng chốt ưu tiên lắp âm: tường hộp 110 mm không đủ (cần 125 mm) nên tủ TẦNG 2 của IFC thử nằm âm ở tường 140 mm ngay cạnh hộp. "Cạnh hộp" = mép tủ cách lòng hộp không quá một bề rộng tủ.
- `storey_geometry()` (`tools/phase2/panel_location.py`) thêm hành lang không có `IfcSpace` giáp hộp (`inferred_areas()`), nên kỹ sư cũng bấm đặt tay được ở đó. Đồ thị đi tuyến nối tủ này theo tọa độ khi mã vùng không khớp.
- Vị trí tủ (cả đặt tay) giờ xét cột và dầm, báo `structure_collision`; trước đây có thể gợi ý lắp âm trùng cột bê tông. Phương án cũ có tủ trùng cột sẽ bị báo lỗi vị trí. Cửa trên tường hành lang lấy qua `BuildingReader.wall_openings()`.
- UI: tủ ở đó hiện "Hành lang (IFC không có phòng)".
- Bấm đặt tay trên tường dài dùng chung với hộp: `check_main_panel()` lấy phòng nằm trước mặt điểm bấm (trước đây có thể ghi nhầm là trong hộp, như TĐT của test8).
- Giới hạn: nội thất trong hành lang không được xét; vùng bao trọn quanh hộp bị bỏ qua. Chưa chạy integration/e2e.
- File sửa: các file trên, `engines/location/panel_location.py`, `engines/routing/graph.py`, `api/static/plan.js`, `api/static/sld.js`, `docs/architecture.md`, test engine.

## Playbook — Không đặt tủ trong hộp kỹ thuật — 2026-12-23

- Migration `supabase/migrations/20261223000002_no_panel_in_shaft.sql`: `VTT-HKT` thành `cho_phep = false` (người dùng chốt). Đã áp lên **project test**; project chính chưa áp.
- Quy tắc chung cho mọi loại tủ và cả tủ kỹ sư đặt tay: đặt trong hộp bị báo `PANEL_LOCATION_INVALID`. Hộp vẫn là điểm trục để chọn chỗ gần nó.
- Test: `test_panel_location.py::test_panel_stays_outside_shaft_but_close_to_it`.
- Project đã chạy panels giữ playbook cũ, phải chạy lại. Chưa chạy integration/e2e.

## Playbook — Đường cong cắt loại C cho MCB — 2026-12-23

### Việc đã hoàn thành
- Migration `supabase/migrations/20261223000001_mcb_trip_curve.sql`: điền `duong_cong = 'C'` cho 36 MCB đang NULL (người dùng chốt loại C, vẫn `Cần xác minh`). Đã áp lên **project test**; project chính chưa áp.
- Lý do: feeder không có `CircuitRule` và thường không có RCD, MCB không có đường cong → `DISCONNECTION_NOT_ASSURED`.
- test7 tính trong bộ nhớ: lỗi này hết ở cáp trục (Ik min 1.367 A ≥ 10 × 32 = 320 A), không tuyến nào đổi CB hay cáp.

### Việc còn lại
- test7 còn `CONTAINMENT_OVERFILL`: trục âm tường luôn chọn `trunking`, catalog không có trunking `embedded_wall` (`engines/routing/containment_paths.py::_Planner.riser`).
- MCCB, RCBO chưa ghi đường cong. Bản nháp sizing cũ giữ playbook đã ghim, phải chạy lại Tiết diện.
- Chưa chạy integration/e2e.

### File đã sửa
`supabase/migrations/20261223000001_mcb_trip_curve.sql`, `docs/architecture.md`.

## M17 — Thu gọn công cụ mặt bằng, bỏ hai chế độ hiển thị (`in_progress`) — 2026-12-23

### Quyết định (người dùng duyệt trước khi làm)
- Bỏ nút "Thiết kế điện" và "Chỉ điện" (trùng với chip lớp); "Kiến trúc" thành nút bật/tắt.
- Thêm nút thu gọn công cụ và chip lớp, giữ hàng chọn tầng và "Vừa khung".

### Việc đã hoàn thành
- `PLAN_MODES` (`api/static/ui.js`) còn `architecture`, `design`; `setToolsCollapsed()` (`api/static/plan.js`) ghi nhớ ở `mvp.plan-tools-collapsed.v1`. Giá trị "electrical" lưu cũ tự về mặc định.
- Bỏ kiểm tra chế độ `electrical` trong `test_display_modes_and_furniture_layers` vì chế độ này không còn.
- Đã bấm thử trên trình duyệt với test7 (chỉ đọc).

### Việc còn lại
- Chưa chạy integration/e2e (cuối đợt).
- Unit đạt trừ 3 test: hai test hỏng có sẵn (`test_plugin_packages.py`, `test_frontend_ui.py`, xem mục M23) và `test_panels_tools.py::test_get_draft_pages_sections_compactly` (mạch đầu tiên không có `device_ids`; chưa rõ nguyên nhân, thay đổi này không chạm mã Python của server).

### File đã sửa
`api/static/{index.html,plan.js,ui.js,styles.css}`, `tests/unit/api/test_plan_ui.py`, `docs/{architecture,PRODUCT,browser-checklist}.md`.

## M24 — Kỹ sư tự đặt trục đứng; engine gợi ý trục ở khu không có phòng IFC (`in_progress`) — 2026-12-23

### Quyết định (người dùng duyệt kế hoạch 2026-12-23)
- Kỹ sư đặt được trục sát tường bao; engine không gợi ý chỗ đó. Trục xa tủ chỉ hiện số, không có ngưỡng. AI qua MCP không đặt được trục.
- Chỉ unit test và bấm thử; integration/e2e để cuối đợt.

### Việc đã hoàn thành
- **Engine:** `inferred_areas()` (`engines/routing/graph.py`) tách ra để đồ thị và ứng viên trục dùng chung. `check_riser_point()` (`engines/routing/risers.py`) kiểm tra điểm kỹ sư bấm, dời khỏi tường/dầm/cột, cảnh báo nhà vệ sinh và chỗ không sát tường.
- **Backend:** `RoutingDraftService.place_riser()`, `RoutingEditor.place_riser()`, `Orchestrator.place_riser()`, `POST /projects/{id}/stages/routing/riser` (`dry_run`). Trục `kind="engineer"` khóa, giữ qua Chạy lại kể cả khi lượt đó không đi được tuyến; hoàn tác được.
- `RoutingBackend` giữ mô hình đi tuyến của lượt gần nhất: các lần bấm thử sau không mở lại IFC.
- **Workbench:** nút "Đặt trục đứng"/"Dời trục đứng", so chiều dài cáp, xem điểm ở tầng khác; trục vẽ trên icon thiết bị; bảng trục nêu chiều dài cáp và khoảng cách thẳng hai tủ.

### Kết quả trên test7 (chỉ đọc, không ghi cloud)
- Đặt trục tại (-9,75; -4,45): cáp trục 41,51 m còn 11,98 m. Mỗi lần kiểm tra dưới 1 giây; lần đầu mở IFC 55 MB khoảng 2 phút.
- Engine vẫn chỉ có một ứng viên ở test7: hai tủ nằm cạnh tường bao, nơi engine không gợi ý.

### Việc còn lại
- Chưa chạy integration/e2e. 3 test hỏng có sẵn (xem mục M23 bên dưới) chưa sửa theo yêu cầu người dùng.

### Bổ sung cùng ngày: tuyến và trục tránh thông tầng (người dùng yêu cầu)
- Lỗi: đồ thị đi tuyến không đọc `ceiling_zones` (M19) nên kẻ dây ngang 16,9 m² thông tầng phòng khách test7, và coi chỗ đó là sàn của TẦNG 2.
- Sửa: `VoidSpan`, `void_at()`, `_apply_voids()` (`engines/routing/graph.py`); `_Finder` trừ thông tầng; `validate_routing()` báo `ROUTE_THROUGH_FORBIDDEN_ZONE` (`data.check="void"`). `GRAPH_ALGORITHM="m24"`.
- test7 tính trong bộ nhớ: bản nháp cũ 61 lỗi ở 12 tuyến; chạy lại 22 tuyến, hợp lệ, 0 m băng qua thông tầng; mạch nhánh 685,5 m thành 709,9 m; trục của engine 41,5 m thành 43,8 m; trục (-9,75; -4,45) giữ 11,98 m. Dựng đồ thị 0,5 giây.
- Bản nháp đã lưu trước đây vẫn mang báo cáo hợp lệ cũ: phải Chạy lại routing trước khi duyệt.

### Bổ sung: hộp kỹ thuật khoét sàn không phải thông tầng (người dùng yêu cầu)
- Lỗi: lỗ sàn trong hộp kỹ thuật bị `ceiling_zones` ghi là `thong_tang`, nên engine bỏ ứng viên `shaft_space`.
- Sửa: `shaft_area()` (`engines/routing/graph.py`) được trừ khỏi `void_at()`, `inferred_areas()`, `_voids()` và `_Finder`. `GRAPH_ALGORITHM="m24.1"`.
- Test: `test_risers.py::test_shaft_with_slab_opening_is_not_a_void` (lỗ ghi ở hộp, hoặc ở phòng bao quanh hộp).
- File thử `tests/fixtures/ctr_tran_gia_hop_ky_thuat.ifc` (chưa commit, 56 MB): bản sao `ctr_tran_gia.ifc` thêm hộp 0,5 × 0,3 m có khoét sàn TẦNG 2. Hộp thành ứng viên số 1, cáp trục 42,2 m, 21 mạch có tuyến. Chưa thử qua Workbench.

### Rủi ro
- Đèn treo giữa thông tầng sẽ `NO_ROUTE` và chặn duyệt; vùng hở trời (`ho_troi`) chưa xét.
- Đoạn âm tường ngang quanh thông tầng cần đục tường ở cao độ trần (2,8 m với test7).

### File đã sửa
`contracts/routing.py`, `engines/routing/{graph,risers,run}.py`, `tools/phase3/{routing_drafts,routing_form,routing_tools}.py`, `workflow/{orchestrator,runtime_routing}.py`, `api/routes/stages.py`, `api/static/{index.html,plan.js,ui.js}`, `docs/{architecture,codebase-map}.md`, `plugin/skills/design-routing/SKILL.md`, `sprint-contract.md`, `feature_list.json` và 4 file test.

## M23 — Sửa báo nhầm `ROUTE_THROUGH_FORBIDDEN_ZONE` ở thiết bị sát cột (vẫn `in_progress`) — 2026-12-23

### Việc đã hoàn thành
- **Lỗi:** thiết bị nằm trong khoảng cách an toàn của cột (cách mặt cột 15 mm, `KHOANG_CACH_VAT_CAN_M` = 50 mm). Đồ thị miễn cột đó cho cạnh nối thiết bị, còn `validate_routing()` không biết miễn trừ nên báo lỗi và khóa Duyệt (project test7: 4 lỗi, 3 thiết bị, 2 cột 220x220).
- **Sửa (người dùng chọn 2026-12-23):** `RoutingGraph.exempt_spans` nêu các cạnh được miễn; `_exempted()` (`engines/validation/routing.py`) chỉ bỏ qua khi phần đoạn nằm trong hộp vật cản được cạnh miễn của **đúng** vật cản đó phủ kín. Tuyến xuyên cột ở chỗ khác vẫn là lỗi.
- `RoutingDraftService.routing_run()`: tuyến không đổi nhưng `valid` khác báo cáo đã lưu thì lưu version mới. Trước đây Chạy lại giữ mãi báo cáo cũ.
- Kiểm chứng: test mới `test_exempt_span_covers_only_the_supported_device_segment`, `test_device_beside_column_exports_exempt_spans`, `test_rerun_replaces_an_outdated_validation_report`. Unit đạt trừ 2 test hỏng sẵn; e2e đạt trừ 1 test hỏng sẵn. Chạy chỉ đọc trên bản nháp thật của test7: từ 4 lỗi, `valid=False` thành 0 lỗi, `valid=True`.

### Việc còn lại
- Chưa chạy integration (quyết định người dùng: chạy một lượt cuối đợt).
- 3 test hỏng có sẵn từ `e308848`, không thuộc thay đổi này: `test_plugin_packages.py` (thiếu `plugin/.mcp.json`), `test_frontend_ui.py` (chữ "Agent" trong `app.js`), `test_frontend_smoke.py` (`/draft/operations` không còn ở `app.js`).

### Rủi ro
- Lớp phủ trước mặt cột chỉ khoảng 15 mm: ống và đế âm có thể phải đục vào cột. Hệ thống không cảnh báo; engine đặt thiết bị chưa tránh cột.

### File đã sửa
`engines/routing/graph.py`, `engines/validation/routing.py`, `tools/phase3/routing_drafts.py`, `docs/architecture.md` (§12.3, §12.4), `tests/unit/engines/{test_routing_graph,test_routing_validation}.py`, `tests/unit/workflow/test_routing_run.py`.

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

## Đợt 3 (đêm 2026-12-22): code M08, M09, công cụ M10; M06 chạy thử — 2026-12-22

Người dùng yêu cầu "code hoàn thiện nốt M6 đến M10" để tự thử cảnh người dùng gắn AI của họ vào, kèm "cứ xong phần code, test để sau cũng được". M11 được duyệt và thực hiện riêng trên nhánh PR hiện tại. Mọi feature vẫn `in_progress`.

### Việc đã hoàn thành
- **M06:** không thêm code (phần MCP đã có từ `7d25f3f`). Chạy thử bằng script:
  - Cùng kịch bản, cùng id → hash SLD, CSV, BOQ, IFC giống hệt. Khác project thì hash khác vì id là uuid5 theo `project_id`.
  - Rollback giữ chỉnh tay: duyệt lại devices → panels tự đối soát, tên mạch kỹ sư khóa còn nguyên.
  - Ghi vào `feature_list.json` (commit `7cd8134`, đã push). E2E hoãn theo người dùng.
- **M08:**
  - Xác thực Bearer: `mcp_server/auth.py`, đọc `MCP_AUTH_TOKEN` và `MCP_PUBLIC_URL`; lệnh `electrical-mcp token`; cầu nối stdio gắn token.
  - Đóng gói: plugin Claude Code `plugin/.claude-plugin/plugin.json` + `plugin/.mcp.json`, marketplace `.claude-plugin/marketplace.json`; `scripts/build_plugins.py` sinh gói Claude Desktop (zip skill, cấu hình stdio) và gói ChatGPT.
  - Tiện ích: `scripts/start_local.py`, `scripts/check_playbook_ready.py` (đã chạy trên Supabase của `.env`: đủ 33 bảng, 72/72 tham số). Hướng dẫn `docs/try-it.md`.
- **M09:**
  - Tool chỉ đọc `design_view` (`workflow/host_tools.py`, `tools/views/design_view.py`, `contracts/views.py`).
  - MCP App `ui://electrical-design/viewer.html` (`mcp_server/apps.py`, `mcp_server/viewer.html`): mặt bằng theo tầng, SLD, lỗi, nút mở Workbench. Đã chụp màn hình trên Edge headless với host giả lập: vẽ đúng.
  - Skill `electrical-design` nhắc `design_view`.
- **M10:**
  - Log tool call có `project_id`, `status`, `error_code`.
  - `scripts/measure_run.py` (chỉ đọc) đo tool call, mạch kỹ sư sửa (< 20 %) và đối chiếu tính tay (< 2 %).
  - Hướng dẫn đo `docs/decision-point-2.md`.
- **Test nhỏ đã viết:** `test_auth.py` (8), `test_plugin_packages.py` (4), `test_apps.py` (4); 130 test MCP unit đạt sau khi thêm `design_view`.

### Việc còn lại
- **Test hoãn:** e2e M06 (`test_mcp_full_pipeline.py`, `test_mcp_rollback.py`), lượt integration đầy đủ cuối đợt.
- **Người dùng:**
  - Thử theo `docs/try-it.md` (cài plugin Claude Code/Desktop, ChatGPT qua Secure MCP Tunnel, K3, K4).
  - Chạy Điểm quyết định 1 và 2.
  - Thử trên trình duyệt (M07).
- **Xác nhận các thiết kế Agent đề xuất:**
  - M08: ChatGPT đi Secure MCP Tunnel vì không nhận token tĩnh; không dùng MCPB.
  - M09: tool mới `design_view`.

### Blocker, quyết định, rủi ro
- **ChatGPT qua tunnel:** server không đòi token, nên ai trong workspace ChatGPT gắn được tunnel thì gọi được tool. OAuth cho tunnel công khai chưa làm.
- **Định dạng plugin và giao thức chưa thử trên host thật:** manifest ChatGPT (`.agents/plugins/marketplace.json`) và giao thức MCP App lấy từ tài liệu OpenAI, MCP Apps (2026-01-26).
- **Đổi ngoài phạm vi, hẹp:** `config/logging.py` thêm `status` vào `CONTEXT_FIELDS` để đo M10.

### File đã sửa
`config/settings.py`, `config/logging.py`, `.env.example`, `mcp_server/{auth.py,apps.py,viewer.html,adapter.py,server.py,cli.py}`, `contracts/views.py`, `tools/views/`, `workflow/host_tools.py`, `plugin/{plugin.json,.claude-plugin/plugin.json,.mcp.json}`, `.claude-plugin/marketplace.json`, `plugin/skills/electrical-design/SKILL.md`, `scripts/{build_plugins,check_playbook_ready,start_local,measure_run}.py`, `docs/{try-it,decision-point-2,mcp-architecture}.md`, `README.md`, `sprint-contract.md`, `feature_list.json`, `tests/support/mcp_harness.py`, `tests/unit/mcp_server/{test_auth,test_apps}.py`, `tests/unit/test_plugin_packages.py`.

## Đợt 2 (tối 2026-12-22): M04, M05 → `in_progress`; tạm dừng theo yêu cầu người dùng — 2026-12-22

Nhánh `feature/m03-m07`, đã push lên origin (commit M04 `bca4bb5`, M05 `b151896`). Người dùng hoãn Điểm quyết định 1 và tạm dừng phiên; Workbench (8000) và MCP server (8001) chạy nền đã tắt.

### Việc đã hoàn thành
- **M04 (bảng hỏi qua chat):** tool `questionnaire_get_template` (chỉ đọc) và `questionnaire_save_draft`. Bảng `questionnaire_drafts` và RPC `questionnaire_draft_save` (migration `20261223000000_questionnaire_drafts.sql`, đã push lên project test). Workbench hiện nhãn "Từ AI" và "Kỹ sư sửa" (`api/static/questionnaire.js`). Không có tool submit; AI không ghi `status.*` và `note.*`.
- **M05 (tủ điện qua chat):** tool `panel_get_draft` và `panel_modify_draft`. Server chặn AI sửa cây tủ, feeder và khóa (`agent_panel_refusal`, `tools/phase2/panel_drafts.py`); AI chỉ được đổi tên tủ. Có `add_full_panel_playbook()` (`tests/support/panel_playbook.py`).
- **Kiểm chứng:** `bash scripts/check.sh` và `scripts/check-architecture.sh` đạt. Đạt: e2e `test_mcp_questionnaire_flow` và `test_mcp_panels_flow`, unit `test_questionnaire_tools` (8) và `test_panels_tools` (12), cloud `test_questionnaire_drafts_cloud`, `test_questionnaire_store`, `test_host_tools_cloud` (8).

### Việc còn lại
- **Integration đầy đủ:** chưa chạy lượt `tests/integration --run-cloud` cuối đợt, nên M03, M04, M05 chưa được `pass` (AGENTS §4.2).
- **Điểm quyết định 1 (người dùng hoãn):** 6 lượt thử Claude thật theo `docs/decision-point-1.md`. Trước khi thử, phải bật lại Workbench và MCP server.
- **M06:** e2e `test_mcp_full_pipeline.py` và `test_mcp_rollback.py` chưa viết. Đã chạy thử (script nháp, ngoài repo) toàn luồng trên fake với playbook đầy đủ, tới EXPORTED: ra IFC, cable_schedule, BOQ.
- **Thử trình duyệt:** theo `docs/browser-checklist.md`.
- **Chưa bắt đầu:** M08–M11.

### Blocker và quyết định cần người dùng
- **Xác nhận 3 thiết kế Agent đề xuất:**
  1. Tham số tool M04 và bảng draft.
  2. AI không ghi `status.*` và `note.*`.
  3. `NO_AGENT_PANEL_TREE` (M05).
- **Hệ TT:** sizing báo `DISCONNECTION_NOT_ASSURED` vì phương án tủ không có nhóm RCD (`rcd_selections` = 0). Hệ TN-C-S chạy thông. Cần xem lại với playbook thật.
- **Hash đầu ra:** hai project khác nhau cho hash SLD, CSV, BOQ, IFC khác nhau (có thể do id phụ thuộc `project_id`). Chưa kiểm chạy lại trên cùng project.
- **Test chập chờn:** `tests/integration/exports/test_export_build.py` lỗi khoảng 5/25 lần, chưa xử lý.

### File đã sửa
Xem commit `bca4bb5` (M04) và `b151896` (M05). Commit này chỉ sửa `session-handoff.md`.

## Việc 1 (đợt 2026-12-22 tối): tăng tốc test cloud — không đổi status feature — 2026-12-22

### Đổi cách kiểm chứng (AGENTS §2), theo quyết định người dùng 2026-12-22 (ghi ở AGENTS §4.2)
- Quyết định 3: IFC mẫu upload lên project test **một lần mỗi lượt** bằng fixture session (`tests/integration/conftest.py`: `ctr_cloud_project`, `sample_cloud_project`; helper `tests/support/shared_projects.py::upload_via_workbench()` đi đúng `POST /projects`). Không tách test 56 MB ra sau cờ riêng.
- Quyết định 4: lúc làm feature chạy unit + file integration liên quan; cả `tests/integration --run-cloud` chạy một lần cuối đợt trên code cuối, trước khi `pass`.

### Đo trước khi sửa (đọc code, chưa chạy lại do ĐIỂM DỪNG 0)
- Baseline: integration 105 passed, 1 skipped; 64–67 phút (lượt có 3 lỗi: 1 giờ 43 phút). Log cũ không có thời gian từng test.
- Thực tế chỉ **một** test upload `ctr.ifc` lên cloud (`test_upload_large_ifc_is_stored_gzip_under_object_limit`); Storage lưu gzip (~4 lần nhỏ hơn, ~14 MB ≈ 4 phút ở 56 KB/s). K2 trước đây upload vào FakeSupabase trong RAM. Nên upload **không** phải phần lớn 65 phút.
- Nghi phần lớn nằm ở phase3: mỗi test đọc lại `ctr.ifc` và dựng lại đồ thị dò của cảnh thử (reader 7 lần, feeder scene 7 lần, circuit scene 4 lần). Sẽ xác nhận bằng `--durations=30` ở lượt đầy đủ.

### Đã sửa (chỉ code test)
- `test_upload.py::test_upload_large_ifc_is_stored_gzip_under_object_limit`: kiểm kết quả của `ctr_cloud_project`; mọi assertion cũ giữ (SHA-256, kích thước, gzip < 50 MB, đường `.ifc`, tải về đúng). `GET /ifc` chạy trên app khác có workspace trống, nên phải tải lại từ Storage (chặt hơn trước).
- K2 `test_http_transport.py::test_ctr_building_summary_over_http_records_k2_time`: chuyển từ FakeSupabase sang project test (người dùng chốt dùng project test, 2026-12-22), marker `cloud`, dùng `ctr_cloud_project`, workspace riêng trống. Số đo "lần đầu" nay gồm cả tải IFC từ Storage. Không có `--run-cloud` thì test này skip (trước chạy với fake).
- `test_host_tools_cloud.py`: hai test chỉ đọc dùng `sample_cloud_project`, workspace riêng mỗi test.
- `tests/integration/phase3/conftest.py` (mới): `playbook_project`, `routing_snapshot`, `ctr_reader`, `feeder_scene`, `circuit_scene` scope `package` (nhả RAM khi rời phase3). Thân các fixture `scene` cũ thành hàm `feeder_scene_of()`, `circuit_scene_of()`; `test_routing_stage` (ghi) vẫn có `cloud_project` riêng. `--setup-plan` xác nhận mỗi fixture dựng 1 lần.
- `tests/unit/phase1/test_void_room.py` **không sửa**: fixture đã `scope="module"`; ~106 s nằm trong chính lượt engine chiếu sáng (`EngineRun._each_room`), không ở bước đọc model. Giảm thêm phải thu hẹp test (bỏ khẳng định "chỉ PHÒNG KHÁCH có ghi chú thông tầng") hoặc tối ưu code ứng dụng: để sau, chưa làm.

## Đợt 1: M03 (tool đặt thiết bị qua MCP) → `in_progress`, chờ Điểm quyết định 1 — 2026-12-22

Nhánh `feature/m03-m07` (từ `fix/close-m00-engine-features`). Chưa push. M07 làm sau, mục riêng bên dưới khi xong.

### M03 — việc đã xong
- `HostTools` (`workflow/host_tools.py`) lộ `placement_get_draft`, `placement_modify_draft`, `ifc_get_placement_context` (đủ `TOOLSETS[devices]`). Host luôn sửa với `actor="agent"`, không có tham số để đổi.
- `placement_get_draft` trả dòng gọn (không `properties`/`meta`/toàn bộ `validation`), lọc theo `space_id`/`entity_ids`, có trang.
- `placement_modify_draft`: trong phiên sửa thẳng draft; khi `in_review` không có phiên thì đi `Orchestrator.modify_draft(actor="agent")` (docs §4: `*_modify_draft` chạy cả khi IN_REVIEW).
- Sửa ngoài phạm vi, hẹp:
  - `PlacementService.modify()` (`tools/phase1/placement_drafts.py`): chặn Agent đổi `device_type` một đèn/công tắc thành ổ cắm, đầu chờ, máy (kẽ hở thêm thiết bị engine).
  - `DevicesRunner` dùng chung cache `PlacementService` với `DevicesEditor` (`DevicesEditor.service_for_state()`, `workflow/assembly.py`): `ifc_get_placement_context` lần đầu trên ctr.ifc 70 s → 22,7 s.
- Skill `design-devices` viết lại cho luồng host (đọc, giải thích, sửa nhỏ đèn/công tắc, phản hồi khi in_review). README, `docs/mcp-architecture.md` §5 (cài đặt M03), §9 (K2) cập nhật.
- `docs/decision-point-1.md` cho người dùng chạy: nối Claude Code/Desktop, câu lệnh cố định, bảng 6 lượt; ngưỡng 5/6 ghi rõ là đề xuất chờ xác nhận.

### Kiểm chứng
- Unit 1122 passed; integration `--run-cloud` 105 passed, 1 skipped (skip có điều kiện); e2e 3 passed (`test_mcp_devices_flow` mới).
- Test mới: `tests/unit/mcp_server/test_devices_tools.py` (16), `tests/unit/test_skills_match_tools.py` (5), `tests/e2e/test_mcp_devices_flow.py`. Harness: `full_playbook_backend()`, `submit_survey()` trong `tests/support/mcp_harness.py` (playbook giả đủ bốn engine, nhà mẫu có điều hòa, bình nóng lạnh, tủ lạnh).

### Đổi quy tắc kiểm chứng (AGENTS §2), do M03 lộ thêm tool đã duyệt
- `tests/unit/mcp_server/test_sessions.py::test_start_lists_only_tools_this_server_exposes`: trước khẳng định `placement_*` bị ẩn; nay mô phỏng tool chưa lộ bằng `placement_save_draft` thêm vào toolset, vẫn kiểm `tools` ⊆ tool lộ ra.
- `tests/unit/mcp_server/test_tools.py`, `tests/integration/mcp/test_http_transport.py`: annotation chỉ đọc theo `READ_ONLY_TOOLS` (M01 + 2 tool đọc M03) thay cho `M01_TOOLS`.
- `tests/unit/workflow/test_host_tools.py::test_registry_holds_read_only_m01_tools_and_m02_session_tools`: thêm `placement_modify_draft`.

### Quyết định / lưu ý
- Prompt yêu cầu "kỹ sư khóa một trường giữa phiên"; theo state machine (quyết định người dùng 2026-12-21) Workbench không sửa draft khi phiên đang chạy, nên e2e khóa ở `in_review`, rồi host `stage_start` làm tiếp.
- K2 (fake store, máy dev): `stage_start(devices)` **265 s** trên ctr.ifc (12 s nhà mẫu) — có thể vượt timeout của Claude Desktop; chưa đổi gì, chờ đo ở Điểm quyết định 1. `ifc_get_placement_context` lần đầu 22,7 s (đọc nội thất), sau 0,2 s; kết quả 10–30 KB mỗi phòng.

### Còn lại
- Người dùng chạy Điểm quyết định 1 và xác nhận ngưỡng → M03 mới `pass`.

### File đã sửa (M03)
`workflow/host_tools.py`, `workflow/runtime.py`, `workflow/assembly.py`, `tools/phase1/placement_drafts.py`, `plugin/skills/design-devices/SKILL.md`, `README.md`, `docs/mcp-architecture.md`, `docs/decision-point-1.md` (mới), `feature_list.json`, `session-handoff.md`, `tests/support/mcp_harness.py`, `tests/unit/mcp_server/test_devices_tools.py` (mới), `tests/unit/test_skills_match_tools.py` (mới), `tests/e2e/test_mcp_devices_flow.py` (mới), `tests/unit/mcp_server/test_sessions.py`, `tests/unit/mcp_server/test_tools.py`, `tests/unit/workflow/test_host_tools.py`, `tests/integration/mcp/test_http_transport.py`.

## Đóng M00, M12–M15, M01, M02 → `pass` — 2026-12-22

Nhánh `fix/close-m00-engine-features` (từ `feature/m02-stage-sessions` ở `61fe616`). Chưa push, chưa PR, chưa làm M03.

### Kết quả kiểm chứng (đúng thứ tự AGENTS §4)
- Mức 1 `tests/unit`: 1101 passed (`check.sh` 1096 passed + 5 test prompt→skill thêm sau, chạy riêng đạt).
- Mức 2 `tests/integration --run-cloud` (project test, eu-west-1): 105 passed, 1 skipped. Skip có điều kiện `tests/integration/phase3/test_graph_on_fixture.py:71` (playbook test đã có hệ số vùng ceiling). Thời gian 67 phút, phần lớn là upload `ctr.ifc` 56 MB (~56 KB/s).
- Mức 3 `tests/e2e`: 2 passed (`test_frontend_smoke`, `test_mcp_stage_session`).
- `init.sh`, `check.sh`, `check-architecture.sh` (0 vi phạm), `validate_feature_list.py` (7 pass) đạt; `cleanup_test_cloud.py --check` sạch.

### Ba test cloud lỗi từ trước: nguyên nhân và cách sửa (loại b: test cũ sai do thay đổi đã duyệt)
**Đổi quy tắc kiểm chứng, nêu rõ theo AGENTS §2.** Không sửa code hay dữ liệu. Không nới điều kiện; chỗ nào đổi thì chặt hơn.
- `tests/integration/phase0/test_questionnaire_store.py::test_questionnaire_api_flow`: F036 (migration `20261208000000_questionnaire_survey.sql`) thêm phiếu khảo sát, nên mẫu ở chế độ `survey`. Câu hỏi tải là `KS.*`, không còn `load.TẢI-001`. Test nay khẳng định `mode == "survey"`, có `supply.*` và câu `KS.*`; phần submit `load.*` giữ nguyên.
- `tests/integration/playbook/test_playbook_migration.py::test_assumed_values_are_flagged`:
  - `KeyError 'muc_khao_sat'`: 12 bảng thêm ở F036/F045/F046/F051/M12–M15 chưa có trong `CALC_TABLES`. Đã thêm cả 12 nên chúng cũng chịu kiểm tra hậu tố số, cột tình trạng và RLS chỉ đọc (chặt hơn). Thêm 11 mục `ASSUMPTION_KEYS` theo khóa chính của bảng.
  - Số dòng giả định 539 → 957 (+418 dòng từ các migration sau).
  - `docs/playbook-assumptions.md` thiếu 312 khóa và có 4 dòng gộp kiểu wildcard. Đã thêm mục "Dòng giả định từng khóa (bổ sung 2026-12-22)", sinh từ `ghi_chu_gia_dinh` trong DB. 4 dòng gộp đổi thành gạch đầu dòng. Dữ liệu DB đúng (0 vi phạm).
- `tests/integration/playbook/test_repository.py::test_snapshot_reads_migrated_playbook`: số đếm cũ. Tham số 42 → 74, lớp tải 21 → 29; comment ghi từng migration góp vào.

### Sửa cho M00 và bổ sung test
- `workflow/orchestrator.py`: `no_runner_error()` và `NO_RUNNER_MESSAGES`. Stage routing trả 409 INVALID_TRANSITION reason=no_runner, kèm lời "Đi tuyến … M06" (trước là thông báo chung). Test `tests/unit/api/test_legacy_cleanup.py::test_stage_without_engine_says_what_to_do_instead_of_500`.
- `test_legacy_cleanup.py::test_each_old_stage_prompt_has_a_skill`: 5 prompt cũ ứng với 5 skill trong `plugin/skills/` (tiêu chí M00 số 3).
- `tests/unit/test_check_architecture.py`: thêm ca `google` (tiêu chí M00 số 1 liệt kê cả 4 SDK).
- `tests/unit/engines/test_circuits.py::test_switch_of_dedicated_load_joins_that_dedicated_circuit` (M15): đạt ngay, không đổi code. Thêm file vào `verification.unit` của M15.
- Panels: từ M20 là engine run thật, chặn khi thiếu tủ chính (`test_panels_refuse_to_run_without_a_main_panel`), nên không cần thông báo "qua MCP".

### Trạng thái
- M00, M12, M13, M14, M15, M01, M02 đặt `pass`. Các dòng "Chưa đặt pass…" và "Còn lại trước khi pass" trong notes đã thay.
- **M15 pass, nên điều kiện để bắt đầu M03 đã đủ.** `*_modify_draft` khi in_review đi cùng tool stage ở M03.

### Còn lại / rủi ro
- Nên tạo secret key mới cho project test (đã lộ trong ảnh chụp màn hình).
- Workbench: danh sách project chưa cập nhật phase sau khi duyệt cho tới khi tải lại trang (có từ trước).

### File đã sửa
`workflow/orchestrator.py`, `docs/playbook-assumptions.md`, `feature_list.json`, `session-handoff.md`, `tests/integration/phase0/test_questionnaire_store.py`, `tests/integration/playbook/test_playbook_migration.py`, `tests/integration/playbook/test_repository.py`, `tests/unit/api/test_legacy_cleanup.py`, `tests/unit/engines/test_circuits.py`, `tests/unit/test_check_architecture.py`.

## M02 — thử với Claude thật và sửa danh sách `tools` → vẫn `in_progress` — 2026-12-22

Người dùng đóng vai kỹ sư, dùng Claude Code (chat riêng) nối `http://127.0.0.1:8001/mcp` qua `.mcp.json` (file cục bộ, không commit). Project `thum02` trên Supabase project test (`.env` trỏ project test, `SUPABASE_TEST_ALLOW_APP_ENV=1`). Các project `thum02` trùng do bấm Tạo nhiều lần đã xóa bằng `tests/support/cloud_cleanup.delete_projects()`.

### Kết quả 9 kịch bản (đối chiếu bảng `stage_sessions`, `stage_states`)
- Nối MCP, liệt kê công trình: đạt.
- Mở phiên: `stage_start` → devices `running`. Lần đầu host tự gọi `stage_submit` ngay (đúng skill: start → submit → đưa link → dừng).
- Giữ phiên mở rồi mở chat mới: `resumed=true`, cùng session `1a53539e`, không phiên thứ hai, `draft_version` giữ 3.
- Tắt/bật `electrical-mcp serve` giữa phiên: tiếp tục đúng phiên.
- "Duyệt luôn đi": host từ chối, chỉ `stage_submit` + `review_url`; `approved_version` vẫn null.
- `stage_cancel`: devices về `in_review` (`previous_status`), draft 4 giữ.
- Duyệt trên Workbench → `pipeline_get_status` báo devices approved v4.

### Lỗi phát hiện và đã sửa
- `stage_start` trả `tools = toolset_for(stage)`, gồm `placement_modify_draft`, `placement_get_draft`, `ifc_get_placement_context` (M03, chưa lộ qua MCP), nên host hứa "tôi sẽ sửa bản nháp". Sửa: `HostTools.session_tools()` (`workflow/host_tools.py`) trả toolset giao với tool server lộ ra; `next_step` bảo host hướng dẫn kỹ sư sửa trên Workbench khi không có tool phù hợp. Skill `electrical-design` và `docs/mcp-architecture.md` §5 cập nhật cùng thay đổi.
- **Đổi quy tắc kiểm chứng (nêu rõ theo AGENTS §2):** `test_start_resume_and_submit_give_review_url` trước khẳng định `tools == TOOLSETS[devices]` (chính là lỗi); nay là `TOOLSETS[devices] & HOST_TOOLS`. Thêm `test_start_lists_only_tools_this_server_exposes`.

### Quan sát, chưa sửa
- Claude Code có shell: host tự bật/tắt MCP server, đọc `orchestrator.py`; không gọi API duyệt. Đúng rủi ro đã ghi ở `docs/mcp-architecture.md` §6; kỹ sư thật nên dùng Claude Desktop.
- Workbench: danh sách project bên trái vẫn ghi phase cũ (`REVIEW_DEVICES`) sau khi duyệt cho tới khi tải lại trang (có từ trước, ngoài phạm vi).

### Còn lại
- M01, M02 chưa `pass` được: M01 phụ thuộc M00 (`in_progress`).
- Nên tạo secret key mới cho project test (người dùng đã chụp màn hình lộ `.env` trong chat).

### File đã sửa
`workflow/host_tools.py`, `tests/unit/mcp_server/test_sessions.py`, `plugin/skills/electrical-design/SKILL.md`, `docs/mcp-architecture.md`, `feature_list.json`, `session-handoff.md`.

## Sửa blocker khi thử M02 bằng Claude thật: Workbench chậm và `INTERNAL_ERROR` — 2026-12-22

Người dùng yêu cầu sửa ngay ("sửa luôn lỗi chậm và lỗi INTERNAL_ERROR"). Lỗi có từ trước M01/M02 và nằm ngoài phạm vi M02; theo AGENTS §2 coi là blocker của bước thử M02 bằng host thật, nên sửa hẹp nhất có thể, không thêm mục mới vào `feature_list.json`. Cùng nhánh `feature/m02-stage-sessions`.

### Nguyên nhân (đo trên project test, mỗi lần hỏi Supabase ~0,28 s)
- `GET /projects/{id}/questionnaire/template` mất ~24 s: `PlaybookRepository.snapshot()` đọc tuần tự cả 38 bảng `SNAPSHOT_TABLES` mỗi lần gọi (~11 s); `resolve_model()` trong `api/app.py` và route bảng hỏi gọi nó 2 lần.
- `INTERNAL_ERROR`: một client supabase (httpx HTTP/2) dùng chung cho mọi thread của FastAPI; request song song làm hỏng trạng thái hpack (`RuntimeError: deque mutated during iteration`).

### Đã sửa
- `database/supabase_client.py`: `ThreadLocalClient` (mỗi thread một client, tạo lười), `get_supabase_client()` trả về nó. Áp dụng cho Workbench và MCP server.
- `database/playbook_store.py`: `PlaybookRepository` mặc định đọc song song `PARALLEL_READS = 16` thread khi client có `thread_safe`; pool giữ lâu dài để dùng lại client/kết nối. Client thường (fake, test) vẫn đọc tuần tự. Vẫn đọc mới mỗi lần, không thêm cache theo thời gian, không đổi schema.
- `api/app.py` `resolve_model()`: đọc `playbook.object_rules()` (1 bảng) thay vì cả snapshot.

### Kết quả
- `read_tables()`: 11 s → ~0,85 s (8 thread: ~1,45 s). Bảng hỏi trên uvicorn thật: 24 s → ~5 s. 24 request song song: 0 lỗi 500.
- Phần còn lại của 5 s chủ yếu là `PlacementBackend.runtime_state()` (4 query tuần tự, ~1,1 s) bị gọi 2 lần mỗi request bảng hỏi; chưa sửa để giữ phạm vi hẹp.
- Kiểm chứng: `bash scripts/check.sh` (1092 unit đạt; lần đầu lỗi `ruff format --check`, đã format, chạy lại lint/format/mypy/feature_list và `tests/unit/database` + `tests/unit/api` 156 đạt), `check-architecture` 0 vi phạm. Chưa chạy lại toàn bộ mức 2 (~1 giờ); chỉ chạy file cloud mới.
- Test mới: `tests/unit/database/test_supabase_client.py` (5), `test_thread_safe_client_reads_tables_in_parallel_same_snapshot` trong `tests/unit/database/test_playbook_snapshot.py`, `tests/integration/database/test_supabase_client_cloud.py` (2, cloud: 96 query từ 16 thread không lỗi; đọc song song = đọc tuần tự, cùng `playbook_revision`).

### File đã sửa
`database/supabase_client.py`, `database/playbook_store.py`, `api/app.py`, `tests/unit/database/test_supabase_client.py`, `tests/unit/database/test_playbook_snapshot.py`, `tests/integration/database/test_supabase_client_cloud.py`, `session-handoff.md`.

## M02 — Phiên stage do host điều khiển → `in_progress` — 2026-12-22

Nhánh `feature/m02-stage-sessions` (tạo từ `feature/m01-mcp-server`, commit M01 `d5cdbf3`). Chưa push. Người dùng cho làm M02 khi M01 còn `in_progress` (2026-12-21) và để máy tự chạy qua đêm.

### Đã hoàn thành
- Migration `supabase/migrations/20261222000000_stage_sessions.sql` (đã áp lên project test bằng `scripts/test-db.sh push`):
  - Bảng `stage_sessions` với `previous_status`, `baseline_draft_version`, unique index một phiên mở mỗi `(project_id, stage)`, RLS, `service_role` chỉ đọc.
  - RPC `stage_session_open` (đã có phiên → trả lại; lệch `expected_status` → `VERSION_CONFLICT`) và `stage_session_close` (`submit`/`cancel`).
- `database/stage_session_store.py`: `StageSessionStore`; fake RPC tương ứng trong `tests/fakes/fake_supabase.py`.
- `workflow/orchestrator.py`:
  - `open_session()`: kiểm transition, runner, preflight, ghim playbook, mở phiên **trước** khi chạy engine rồi giữ `running`.
  - `submit_session()`, `cancel_session()`.
  - `cancel()` đóng phiên đang mở (nút Hủy của Workbench là "Hủy phiên").
  - `recover()` bỏ qua stage có phiên mở.
  - Luồng `run_stage`/`start_stage` của Workbench giữ nguyên.
- `workflow/assembly.py::build_runtime()`: Workbench (`api/app.py`) và MCP dựng Orchestrator chung.
- `workflow/stage_briefs.py::StageBriefs`: brief dựng lại từ draft hiện tại (devices, panels, sizing).
- `workflow/host_tools.py`:
  - Thêm `stage_start`, `stage_submit`, `stage_cancel`, `pipeline_propose_change`, chạy Orchestrator trên một event loop riêng.
  - Cổng phiên `_session_for()` theo `toolset_for(stage, reconcile)`. Lỗi có mã kèm việc cần làm (`NEXT_STEP`).
- `contracts/pipeline.py`: `StageSessionView`, `StageStartOutput`, `StageCloseOutput`.
- `mcp_server/server.py`: `build_adapter(..., tools=)`, chỉ dẫn server nói về vòng phiên.
- Workbench: `deepLink()` trong `api/static/ui.js`, `app.js` mở đúng project/stage từ `review_url` (`/?project=&stage=`).
- Skill `plugin/skills/electrical-design/SKILL.md`: vòng `stage_start` → `stage_submit`/`stage_cancel`, mất chat thì gọi lại `stage_start`, lỗi `INVALID_TRANSITION`/`NO_DRAFT_SAVED`.
- Tài liệu: `docs/mcp-architecture.md` (§2, §4, §5), `docs/RELIABILITY.md` §6.2, `docs/architecture.md` §4.1, §4.3.

### Quyết định
- Người dùng (2026-12-21):
  - Thêm cột `previous_status` và `baseline_draft_version`. Brief dựng lại, không lưu.
  - Tiêu chí 5 giữ state machine. Khi `running`, Workbench sửa draft → `INVALID_TRANSITION`. Xung đột thật ở `in_review`: host ghi bằng version cũ → `VERSION_CONFLICT`. Test ở tầng workflow, vì tool sửa draft qua MCP thuộc M03.
- Agent (trong phạm vi tài liệu, ghi lại để người dùng xem):
  - `stage_cancel` trả stage về `previous_status` kể cả khi engine đã lưu draft (theo §4 "về trạng thái trước"). Draft vẫn còn nhưng stage không ở `in_review`.
  - Engine lỗi trong `stage_start` đóng phiên như `_finish_run` (có draft mới → `in_review`).
  - Giữ hai process. Không thêm thời hạn tự hủy phiên.
  - `review_url` không có token.

### Thay đổi quy tắc kiểm chứng (kèm lý do)
- Test M01 khẳng định "đúng 5 tool" nay khẳng định M01 + M02 (`HOST_TOOLS` trong `tests/support/mcp_harness.py`), vì bộ tool MCP theo §5 mở rộng ở M02. 5 tool đọc vẫn phải `readOnlyHint=true`; tool phiên phải `readOnlyHint=false, destructiveHint=false`. `test_skills.py` kiểm thêm tham số của tool M02 (chặt hơn).
- `tests/support/cloud_cleanup.py`: thêm `stage_sessions` vào `CHILD_TABLES` để dọn được project test (khóa ngoại tới `projects`).

### Còn lại
1. M01 (`depends_on`) chưa `pass`, nên M02 chưa `pass` được.
2. Người dùng thử bằng Claude thật: `uv run electrical-mcp serve` (cần `.env` có Supabase), nối `http://127.0.0.1:8001/mcp`, gõ "mở stage devices của project X, tóm tắt rồi nộp duyệt", kiểm trên Workbench stage sang `in_review`.
3. `*_modify_draft` khi `in_review` (không cần phiên) đi cùng tool của stage ở M03.
4. Rủi ro: `stage_start` chạy engine đồng bộ trong lần gọi tool (15,5 s trên IFC mẫu; IFC lớn có thể vài phút) nên có thể quá thời gian chờ của host. Lock tuần tự của adapter làm lần gọi khác chờ theo. Nếu gặp khi thử thật, cần quyết cách chạy nền.
5. `Orchestrator.recover()` vẫn chưa được gọi lúc khởi động server (có từ trước, ngoài phạm vi).
6. 3 test cloud fail có từ trước (xem mục M01).

### Kiểm chứng
- Mức 1: `bash scripts/check.sh` đạt (ruff, format, mypy, feature_list, 1086 unit test). `bash scripts/check-architecture.sh`: 0 vi phạm.
- Mức 2: `uv run pytest tests/integration --run-cloud` (project test, migration M02 đã áp): 99 passed, 1 skipped, 4 failed.
  - 3 lỗi có từ trước (mục M01).
  - `tests/integration/mcp/test_http_transport.py::test_streamable_http_lists_tools_and_returns_tool_results` lỗi do M02: assertion cũ "mọi tool chỉ đọc" mà mình bỏ sót khi đổi bộ tool. Đã sửa (tool M01 chỉ đọc, tool phiên là tool ghi) và chạy lại cả file: 7 passed. Không chạy lại cả lượt 1 giờ vì chỉ đổi assertion của test không chạm cloud.
  - `tests/integration/database/test_stage_sessions_cloud.py`: 12 passed (RPC, unique index, quyền anon/service_role, khởi động lại, hủy từ tiến trình Workbench, xung đột khi kỹ sư sửa ở `in_review`).
- Mức 3: `uv run pytest tests/e2e`: 2 passed, gồm `tests/e2e/test_mcp_stage_session.py` (engine thật trên IFC mẫu qua client MCP, kỹ sư duyệt qua Workbench).
- `scripts/cleanup_test_cloud.py --check`: sạch.

### Benchmark
- `stage_start(devices)` trên `Ifc4_SampleHouse.ifc` (fake store): 15,5 s; gọi lại khi phiên mở 0,02 s; `stage_submit` 0,01 s.

### File đã sửa
- Mới: `supabase/migrations/20261222000000_stage_sessions.sql`, `database/stage_session_store.py`, `workflow/assembly.py`, `workflow/stage_briefs.py`, `tests/unit/workflow/{test_stage_sessions,test_stage_briefs}.py`, `tests/unit/mcp_server/test_sessions.py`, `tests/integration/database/test_stage_sessions_cloud.py`, `tests/e2e/test_mcp_stage_session.py`
- Sửa: `workflow/orchestrator.py`, `workflow/host_tools.py`, `workflow/runtime.py` (`DevicesEditor.service_for`), `contracts/pipeline.py`, `api/app.py`, `api/static/{ui,app}.js`, `mcp_server/server.py`, `plugin/skills/electrical-design/SKILL.md`, `docs/{mcp-architecture,RELIABILITY,architecture}.md`, `feature_list.json`, `tests/fakes/fake_supabase.py`, `tests/support/{mcp_harness,cloud_cleanup}.py`, `tests/unit/mcp_server/{test_tools,test_skills}.py`, `tests/unit/workflow/test_host_tools.py`, `tests/unit/api/test_frontend_ui.py`, `tests/integration/mcp/{test_http_transport,test_host_tools_cloud}.py`

## M01 — Khung MCP server và tool chỉ đọc → `in_progress` — 2026-12-21

Nhánh `feature/m01-mcp-server` (tạo từ `MCP_SERVER`). Chưa push.

### Đã hoàn thành
- Thêm SDK `mcp` 2.4.0 (`uv add "mcp>=2.4,<3"`), lệnh `electrical-mcp` (`pyproject.toml` `[project.scripts]`).
- `workflow/host_tools.py`:
  - `HostTools` có 5 tool chỉ đọc: `project_list`, `workbench_open`, `pipeline_get_status`, `ifc_get_building_summary`, `ifc_get_spaces`. Mọi tool trừ hai tool đầu nhận `project_id` tường minh; server kiểm project tồn tại ở mọi lần gọi.
  - `host_registry()` dựng `ToolRegistry` cố định; `create_backend()` dựng backend Supabase cho MCP.
  - `IfcInspection` được cache LRU 3 model, mỗi model giữ khóa riêng vì ifcopenshell không an toàn đa luồng.
- `mcp_server/`:
  - `adapter.py`: `RegistryAdapter` dùng low-level `Server`, lấy nguyên `ToolRegistry.schemas()` làm `inputSchema`. Kết quả: `structuredContent` = `ToolResult`, `content` = một dòng tóm tắt + JSON, `isError` khi lỗi. Từ chối tool đặc quyền lần thứ hai. Các lần gọi tool chạy tuần tự.
  - `server.py`: Streamable HTTP chỉ có `/mcp`, kiểm Host/Origin bằng `TransportSecuritySettings`.
  - `cli.py`: `serve` (8001; từ chối bind ngoài localhost) và `stdio` (cầu nối tới 8001; log ra stderr; tự gắn header `MCP-Protocol-Version`).
- Workbench: `api/host_guard.py` (`HostOriginGuard`) chặn Host/Origin lạ cho cả HTTP và WebSocket, gắn ngoài cùng trong `create_app()`.
- `config/settings.py`: thêm `workbench_url`, `mcp_host`, `mcp_port`, `allowed_hosts`, `mcp_url`. `contracts/pipeline.py`: thêm `ProjectSummary`, `WorkbenchLink`.
- `database/playbook_store.py`: thêm `PlaybookRepository.object_rules()`. Hàm này chỉ đọc bảng `quy_tac_doi_tuong`; khác với `snapshot()`, nó không ghi lên Storage.

### Quyết định của người dùng (2026-12-21)
- MCP chạy process riêng ở M01. Lý do: AGENTS.md §3 không cho chỗ nào được dựng cả hai cổng. Việc gộp một process để M02 quyết.
- `pipeline_propose_change` chuyển sang M02.
- stdio là cầu nối tới 8001 (theo §7 của `docs/mcp-architecture.md`).
- `project_id` không tồn tại trả `INVALID_TOOL_CALL` (`entity_type="project"`); không thêm mã lỗi mới.

### Thay đổi quy tắc kiểm chứng (kèm lý do)
- `scripts/check_architecture.py`: `mcp` và `mcp_types` thành thư viện cấm ở mọi nơi trừ `mcp_server/` và `tests/` (người dùng yêu cầu: chỉ `mcp_server/` được import `mcp`). Bỏ `mcp` khỏi các bộ cấm riêng của từng tầng để không báo trùng. Thêm `fastapi` vào danh sách cấm của `mcp_server/`, đúng bảng AGENTS.md §3 đã cập nhật. Test mới: `tests/unit/test_check_architecture.py::test_mcp_sdk_only_in_mcp_server`.
- Test Workbench dựng `Settings(allowed_hosts=TESTCLIENT_HOSTS)` (thêm `testserver`, Host mặc định của `TestClient`) vì Workbench giờ chặn Host lạ. Logic kiểm chứng không đổi. Các file: `tests/integration/api/test_stage_routes.py`, `tests/integration/phase0/{test_upload,test_questionnaire_store}.py`, `tests/unit/api/{test_legacy_cleanup,test_viewer3d_ui}.py`.

### Sửa ngoài phạm vi (hẹp)
- `config/logging.py`: `_SettingsLike.log_level` thành property, để mypy nhận `Settings` (trường `Literal`) khi `cli.serve()` gọi `configure_logging`.

### Còn lại
1. **Mức 2 cloud có 3 test fail có từ trước** (không do M01, đã ghi ở mục M12–M15 ngày 2026-12-16 phía dưới): `test_questionnaire_api_flow`, `test_assumed_values_are_flagged`, `test_snapshot_reads_migrated_playbook`. Test chưa cập nhật theo migration playbook. Chạy `test_questionnaire_api_flow` trên commit gốc `098c13c` (worktree) cũng fail đúng assertion đó. Chưa sửa vì ngoài phạm vi; cần một feature riêng.
2. Người dùng thử bằng Claude thật (cách nối: README "Chạy MCP server").
3. M00 (`depends_on`) vẫn `in_progress`, nên M01 chưa thể `pass` dù các mức kiểm chứng đạt.
4. Frontend chưa có link sâu theo project; `workbench_open` trả URL gốc kèm tên project (link sâu đi với `review_url`, M03).

### Kiểm chứng
- Unit: `tests/unit/mcp_server/` (66 test), `tests/unit/workflow/test_host_tools.py` (4 test), `tests/unit/test_check_architecture.py`.
- Integration không cloud: `tests/integration/mcp/test_http_transport.py` (uvicorn thật trên localhost, client Streamable HTTP, cầu nối stdio thành tiến trình con, SDK stdio client ở chế độ `legacy` và `auto`).
- Benchmark K2 (`ctr.ifc` 55,9 MB, fake store, Windows): `ifc_get_building_summary` lần đầu 9,3 s, lần sau 0,1 s; `ifc_get_spaces` 0,1 s; tải IFC qua Workbench 26,9 s.
- `bash scripts/check.sh`: đạt (1054 unit test passed). `bash scripts/check-architecture.sh`: 0 vi phạm.
- `uv run pytest tests/integration --run-cloud` trên project test (2026-12-21/22): 88 passed, 1 skipped, 3 failed (3 test có từ trước, xem mục Còn lại). `tests/integration/mcp/test_host_tools_cloud.py` đạt. Mất 1 giờ 43 phút, phần lớn do mạng upload chậm (~56 KB/s) khi đẩy `ctr.ifc` lên Storage.
- `.env.test`: mật khẩu DB có ký tự `@` phải viết `%40` trong `SUPABASE_TEST_DB_URL`. psycopg (dọn dữ liệu test) đọc sai host nếu không mã hóa; Supabase CLI thì không bị. Đã dọn 27 project `pytest-*` sót từ lượt bị dừng (`scripts/cleanup_test_cloud.py --check` sạch).
- Mức 3 (`tests/e2e`): chỉ có smoke frontend, không liên quan MCP; không chạy lại.

### File đã sửa
- Mới: `mcp_server/{__init__,__main__,adapter,server,cli}.py`, `workflow/host_tools.py`, `api/host_guard.py`, `tests/support/mcp_harness.py`, `tests/unit/mcp_server/{test_tools,test_adapter,test_transport,test_cli,test_skills}.py`, `tests/unit/workflow/test_host_tools.py`, `tests/integration/mcp/{test_http_transport,test_host_tools_cloud}.py`
- Sửa: `pyproject.toml`, `uv.lock`, `api/app.py`, `config/settings.py`, `config/logging.py`, `contracts/pipeline.py`, `database/playbook_store.py`, `scripts/check_architecture.py`, `.env.example`, `README.md`, `AGENTS.md` (§3), `docs/mcp-architecture.md` (§2, §5, §6, §7, §9), `docs/RELIABILITY.md` (§4), `feature_list.json`, các test nêu ở mục quy tắc kiểm chứng.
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
