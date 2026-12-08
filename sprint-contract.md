# Sprint contract — Sprint 3: Agent Phase 1 — kiểm soát token/tool, tính toán chiếu sáng, điểm chờ

> Hợp đồng phạm vi giữa người dùng và coding Agent cho sprint hiện tại.
> Agent **không được** tự mở rộng phạm vi hoặc thay đổi tiêu chí chấp nhận. Muốn thay đổi thì đề xuất trong báo cáo cuối phiên và chờ người dùng sửa file này.
> Hợp đồng Sprint 1 (F000–F005) và Sprint 2 (F006–F011) xem trong lịch sử git của file này. F012–F036 làm theo yêu cầu trực tiếp của người dùng, không có hợp đồng riêng.

| Mục | Giá trị |
|---|---|
| Sprint | 3 — Agent Phase 1: kiểm soát token/tool, tính toán chiếu sáng, điểm chờ |
| Bắt đầu | 2026-12-08 |
| Tài liệu gốc | `docs/architecture.md` §7, §8, §10, §14, §16; `docs/RELIABILITY.md` §2 |
| Feature trong phạm vi | F037, F038, F039, F040 (`feature_list.json`) |
| Thứ tự | F037 → F038 → F039 → F040 (F037 trước để đo baseline token của Phase 1 hiện tại) |

## 1. Mục tiêu sprint

Phase 1 (stage `devices`): Agent đặt ổ cắm, đèn, công tắc và điểm chờ với **ít token nhất**. Phần tất định (tính toán chiếu sáng theo quy chuẩn/tiêu chuẩn VN, sinh điểm chờ, sinh vị trí ứng viên, kiểm tra) do engine làm; Agent chỉ chọn và suy luận. Dev có công cụ xem lại toàn bộ luồng suy luận, token và tool của mỗi lượt Agent, và giới hạn tool/token theo stage.

## 2. Trong phạm vi

| ID | Phải giao |
|---|---|
| F037 | Trace Agent trên Supabase (`agent_runs`, `agent_steps`: prompt, lịch sử, schema tool, mỗi vòng LLM gồm text/suy luận/tool call/usage token, mỗi tool call gồm tham số/kết quả đầy đủ/kích thước đã gửi LLM); đọc `usage` từ OpenRouter (provider `openai`), Groq, Gemini; chính sách tool theo stage trên Supabase (`agent_stage_policies`: bật/tắt tool, giới hạn số lần gọi, trần vòng/token); API `/dev/agent/*`; trang dev `/dev`. |
| F038 | Tính toán chiếu sáng theo phương pháp quang thông: bảng playbook mới (độ rọi theo loại phòng, hệ số sử dụng theo chỉ số phòng, hệ số suy giảm, catalog đèn, giới hạn mật độ công suất chiếu sáng) bằng migration mới, số liệu giả định `Cần xác minh`; engine `engines/lighting/` (số đèn, lưới bố trí, W/m², kiểm tra LPD); tool Agent đọc kết quả. |
| F039 | Bộ sinh điểm chờ tất định cho **mọi** thiết bị cần cấp điện: thiết bị có sẵn trong IFC kiến trúc (ghép qua `quy_tac_doi_tuong`) và thiết bị Agent đặt (chưa có trong kiến trúc). Kiểm tra: mỗi thiết bị cần cấp điện có đúng một điểm chờ. |
| F040 | Tối ưu tool + prompt Phase 1: `devices_get_room_brief` (gói gọn yêu cầu, chiếu sáng, điểm chờ, slot ứng viên), proposal dạng gọn theo slot, lưu từng phòng (`placement_upsert_room`), thu gọn toolset `devices`, prompt mới + `agent/prompts/common.py`; replay một lượt đã ghi bằng LLM giả lập; so token với baseline F037. |

## 3. Ngoài phạm vi

- Phase 2/3 (chỉ được nối trace/chính sách vào runner của chúng, không đổi hành vi).
- Áp migration lên Supabase **project chính**; gọi LLM thật (trừ khi người dùng cho phép trong phiên).
- Số liệu chiếu sáng đã kiểm chứng (người dùng cung cấp sau; sprint này dùng giả định).

## 3a. Quyết định của người dùng (2026-12-08)

| # | Quyết định |
|---|---|
| U1 | Chưa có số liệu chiếu sáng: dùng số liệu giả định trong migration seed (`Cần xác minh` + `Giả định MVP`), liệt kê trong `docs/playbook-assumptions.md`. |
| U2 | Lưu **toàn bộ** prompt, kết quả tool và phần suy luận của model vào Supabase (`agent_runs`/`agent_steps`) để xem lại luồng suy luận. Không ghi các nội dung đó vào file log (RELIABILITY §1.4); secret vẫn bị che trước khi lưu. |
| U3 | Agent lưu draft theo **từng phòng** (backend ghép vào draft chung, mỗi lần lưu vẫn là version mới, kiểm tra toàn bộ); cập nhật §10.3 ở F040. |
| U4 | Chính sách tool/ngân sách token lưu trong bảng Supabase, sửa trên trang dev, có hiệu lực ở lượt chạy kế tiếp. Chính sách chỉ được **thu hẹp** `TOOLSETS`; không thể thêm tool cấm (§7.2). |
| U5 | Provider chính là OpenRouter (`LLM_PROVIDER=openai`). |
| U6 | Mọi thiết bị cần cấp điện, kể cả thiết bị không có trong kiến trúc mà Agent tự đặt, phải có điểm chờ. |

## 4. Tiêu chí chấp nhận

### F037 — Trace và kiểm soát tool/token
1. Mỗi lượt Agent tạo một dòng `agent_runs` (prompt hệ thống, tin nhắn, lịch sử, schema tool, chính sách áp dụng, tổng vòng/tool call/lỗi/token/thời gian, trạng thái cuối) và các dòng `agent_steps` theo thứ tự (`llm`: text, suy luận, tool call, usage; `tool`: tham số, kết quả đầy đủ, số ký tự kết quả và số ký tự đã gửi LLM, mã lỗi, thời gian).
2. Usage token đọc từ phản hồi OpenRouter/OpenAI-compatible (prompt, completion, cached, reasoning, cost nếu có), Groq và Gemini; provider không trả usage → trường `null`, không đoán.
3. Tool bị tắt không có trong schema gửi LLM; gọi vượt `max_calls` trả `TOOL_CALL_LIMIT` (không chạy tool); vượt trần token dừng lượt với `AGENT_BUDGET_EXCEEDED`, draft đã lưu giữ nguyên.
4. Chính sách không nhận tool ngoài `TOOLSETS[stage]` (API trả lỗi), nên không thể bật tool `*_approve/*_apply/export_*`.
5. Ghi trace lỗi không làm hỏng lượt chạy (log `WARNING`); secret (`sb_secret_*`, `sk-*`, JWT) bị che trong dữ liệu trace.
6. Cuối lượt ghi log `INFO` tóm tắt: số vòng, tool call theo tên, số lỗi tool, thời gian, token (RELIABILITY §2).
7. Trang `/dev`: danh sách lượt chạy, chi tiết từng vòng (token, suy luận, tool call/kết quả), phân rã chi phí cố định (prompt, schema từng tool, lịch sử), sửa chính sách tool theo stage.

### F038 — Tính toán chiếu sáng
1. Mọi số liệu (độ rọi, U, MF, quang thông, công suất, LPD) đọc từ playbook; thiếu → `PLAYBOOK_MISSING_DATA`.
2. Tính tất định (cùng đầu vào → cùng hash); kết quả có số đèn, lưới, E trung bình đạt được, W/m², cảnh báo vượt LPD.

### F039 — Điểm chờ
1. Thiết bị có sẵn trong IFC kiến trúc (ghép qua `quy_tac_doi_tuong`) sinh điểm chờ trên tường host gần nhất, cao độ theo `quy_tac_cao_do_lap_dat`.
2. Thiết bị Agent đặt (không có trong kiến trúc) cũng sinh điểm chờ; thiếu điểm chờ → issue error, không duyệt được.

### F040 — Tool/prompt Phase 1 tối ưu
1. Toolset `devices` mới không chứa tool cấm; luồng Phase 1 với LLM giả lập đạt end-to-end.
2. Lưu từng phòng giữ nguyên thiết bị các phòng khác; trường khóa vẫn `LOCK_CONFLICT`.
3. Báo cáo so sánh token/vòng trên cùng kịch bản giữa baseline F037 và bản mới (ghi trong `session-handoff.md`).

### Chung cho sprint
1. Không thêm dòng baseline kiến trúc.
2. Không giá trị kỹ thuật điện/chiếu sáng nào hard-code trong `engines/`, `tools/`, `ifc_engine/`.

## 5. Điều kiện kết thúc sprint

- Mọi feature trong phạm vi có `status: "pass"` với evidence đạt `AGENTS.md` mục 6, **hoặc** `blocked` kèm lý do cụ thể.
- `bash scripts/check.sh` và `bash scripts/check-architecture.sh` đạt; `uv run python scripts/cleanup_test_cloud.py --check` không sót.
- Điểm `evaluator-rubric.md` đạt ngưỡng.
- `session-handoff.md` cập nhật.
