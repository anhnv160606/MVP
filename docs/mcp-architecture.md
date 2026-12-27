# Kiến trúc MCP: thiết kế điện từ IFC qua Claude và ChatGPT

> **Trạng thái:** kiến trúc đích của nhánh `MCP_SERVER`, quyết định người dùng 2026-12-16.
> **Luồng mới (người dùng duyệt 2026-12-26):** [agent-flow.md](agent-flow.md) thắng tài liệu này về trạng thái phase, duyệt, tính lại, đề xuất, khóa và lõi agent. Phần nào thuộc feature chưa làm (M32–M48) thì mô tả ở đây vẫn đúng với code.
> **Thứ tự ưu tiên:** tài liệu này thắng `docs/architecture.md` về Agent, tool lộ ra ngoài, giao diện và cách chạy. `docs/architecture.md` vẫn là chuẩn cho miền điện, contract, engine, IFC, Supabase.
> Mục ghi *(Mxx)* là phần chưa có code, thuộc feature đó trong `feature_list.json`.

## 1. Thay đổi cốt lõi

Trước: backend tự chạy vòng lặp LLM (provider, prompt, trace, ngân sách token). Nay vòng lặp chạy ở **host thương mại** (Claude, ChatGPT) **hoặc** ở `agent_core/` trong Workbench *(M44)*; cả hai dùng chung `HostTools` và skill. Các phần chính:

| Phần | Vai trò |
|---|---|
| **MCP server** (`mcp_server/`, M01) | Lộ tool có kiểu dữ liệu, ép quy tắc stage, trả lỗi có mã |
| **Skill** (`plugin/skills/`) | Dạy host quy trình từng stage. Thay cho `agent/prompts/` |
| **Lõi agent** (`agent_core/`, *M44*) | Chat trong Workbench: vòng lặp LLM, provider, ngân sách token. Chỉ nhận `HostTools`, không có quyền duyệt, áp dụng, xuất |
| **Workbench** (`api/`) | Trang web cho kỹ sư: tải IFC, xem mặt bằng và SLD, sửa, **duyệt**, xuất hồ sơ |

Giữ nguyên: `engines/`, `ifc_engine/`, `contracts/`, `database/`, `sld/`, `exports/`, `tools/`, state machine và playbook.

## 2. Thành phần

```mermaid
flowchart LR
    ENG((Kỹ sư))
    subgraph Host["Host AI"]
        C["Claude Desktop / Claude Code"]
        G["ChatGPT"]
        SK["plugin/skills/*"]
    end
    subgraph P["Một process: electrical-mcp"]
        MCP["mcp_server/ · cổng 8001 /mcp"]
        WB["api/ Workbench · cổng 8000"]
        WF["workflow/ · state machine, phiên stage"]
        T["tools/ → engines/, ifc_engine/, sld/, exports/"]
    end
    SB[("Supabase")]
    ENG -->|chat| C & G
    ENG -->|xem, sửa, DUYỆT| WB
    C -->|stdio bridge hoặc HTTP local| MCP
    G -->|HTTPS tunnel, chỉ cổng 8001| MCP
    MCP --> WF
    WB --> WF
    WF --> T --> SB
```

- **Một process, hai cổng.** Chung một `Orchestrator` nên khóa theo project có tác dụng. Tách cổng để tunnel chỉ mở `/mcp`; trang duyệt không bao giờ ra Internet.
  - *Hiện trạng M01 (quyết định người dùng 2026-12-21):* MCP chạy process riêng (`electrical-mcp serve`), Workbench vẫn chạy bằng `uvicorn` như trước. Lý do: theo AGENTS.md §3, `mcp_server/` và `api/` không import được nhau, nên chưa có chỗ nào được phép dựng cả hai cổng. Tool M01 chỉ đọc nên chưa cần khóa chung. Việc gộp một process (cần một module ghép mới) quyết ở M02.
  - *M02:* vẫn hai process. Phiên stage an toàn giữa hai tiến trình nhờ Supabase (§4), nên chưa cần gộp. Nếu muốn gộp thì người dùng quyết ở feature sau (cần một module ghép mới, ngoài bảng tầng của AGENTS.md §3).
- **MCP server không gọi LLM**, không dùng MCP sampling. Chỉ `agent_core/` gọi, qua API kiểu OpenAI cấu hình bằng `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` *(M44, M48)*.

## 3. Giao diện giữa người dùng và hệ thống

| Lớp | Dùng để | Không dùng để |
|---|---|---|
| **1. Chat** (host) | Ra yêu cầu, trả lời bảng hỏi, hỏi "vì sao chọn CB này", yêu cầu sửa bằng lời | Duyệt |
| **2. Workbench** (trình duyệt, `127.0.0.1:8000`) | Tải IFC, nộp bảng hỏi, mặt bằng 2D, SLD, kéo thả, form, hoàn tác, **duyệt cuối, xuất**, quyết định đề xuất, chat với Agent thiết kế *(M46)* | – |
| **3. MCP App** (khung trong chat, M09) | Xem nhanh mặt bằng, SLD, lỗi ngay trong hội thoại | Duyệt (chỉ có nút mở Workbench) |

Workbench là lớp bắt buộc vì nó chạy như nhau với mọi host. MCP App là phần làm thêm: host không hỗ trợ thì tool vẫn trả chữ và link.

### Luồng chuẩn

```mermaid
sequenceDiagram
    actor E as Kỹ sư
    participant H as Claude / ChatGPT
    participant M as MCP server
    participant W as Workbench
    E->>W: Tạo project, tải IFC
    E->>H: "Thiết kế điện cho nhà này"
    H->>M: questionnaire_get_template
    H->>E: Hỏi các mục IFC không tự suy ra được
    H->>M: questionnaire_save_draft
    M-->>H: review_url
    E->>W: Kiểm tra, NỘP bảng hỏi
    loop devices, panels, routing
        Note over E,W: panels: kỹ sư đặt tủ tổng trên mặt bằng trước
        H->>M: stage_start → brief + phản hồi của kỹ sư
        H->>M: tool của stage
        H->>M: stage_submit → review_url
        H->>E: Tóm tắt, cảnh báo, link
        E->>W: Xem, sửa, DUYỆT
        E->>H: "Đã duyệt, làm tiếp"
        H->>M: pipeline_get_status (xác nhận)
    end
    Note over M,W: Duyệt routing tự chạy sizing
    E->>W: Duyệt sizing, XUẤT IFC, SLD, CSV
```

Kỹ sư muốn sửa bằng lời thì nói trong chat; muốn sửa chính xác thì dùng Workbench. Chỗ sửa trong Workbench bị khóa, AI không ghi đè được.

## 4. Phiên stage do host điều khiển (M02)

State machine `workflow/pipeline.py` giữ nguyên. Khác biệt: giữa `RUNNING` và `IN_REVIEW`, người gọi tool là host chứ không phải vòng lặp nội bộ.

| Lệnh | Tác dụng |
|---|---|
| `stage_start(project_id, stage, reconcile=false)` | Kiểm tra transition → ghim playbook → chạy phần engine của stage → `RUNNING` → trả brief (`workflow/briefs.py`), phản hồi của kỹ sư, đề xuất đã chấp nhận |
| tool của stage | Chỉ chạy khi stage đang `RUNNING` và đúng phiên; `*_modify_draft`, `placement_get_draft` và `ifc_get_placement_context` chạy được cả ngoài phiên, miễn stage có bản nháp và không đang chạy (M32) |
| `stage_submit(project_id, stage)` | Có draft mới → `IN_REVIEW` + `review_url`; không có → `NO_DRAFT_SAVED`, stage về trạng thái trước |
| `stage_cancel(project_id, stage)` | Đóng phiên. Draft đã lưu vẫn giữ và dùng được (`in_review`, M32); chưa lưu gì thì về trạng thái trước |

- Phiên lưu ở bảng mới `stage_sessions` (`project_id`, `stage`, `run_id`, `playbook_revision`, `reconcile`, `feedback`, `previous_status`, `baseline_draft_version`, `opened_at`, `closed_at`). Không giữ phiên trong RAM: mất chat hay khởi động lại server vẫn tiếp tục được.
  - `previous_status`, `baseline_draft_version` (quyết định người dùng 2026-12-21): trạng thái và `draft_version` của stage **trước khi engine chạy**, vì engine đã lưu một bản nháp ngay trong `stage_start`. `stage_submit` so `draft_version` với baseline để biết có draft mới; `stage_cancel` và submit không draft trả stage về `previous_status`.
  - Mở và đóng phiên đổi `stage_states` trong cùng transaction: RPC `stage_session_open`, `stage_session_close` (migration `20261222000000_stage_sessions.sql`). Unique index một phiên mở cho mỗi `(project_id, stage)`. `service_role` chỉ đọc bảng.
- `stage_start` khi đã có phiên mở trả **lại brief của phiên đó** (`resumed=true`), không tạo phiên mới và không chạy engine lại. Brief dựng lại từ draft hiện tại và nguồn đã ghim của phiên, không lưu trong bảng (`workflow/stage_briefs.py`).
- Nút **Hủy** của Workbench (`POST /projects/{id}/stages/{stage}/cancel`) là nút **Hủy phiên**: đóng phiên đang mở, như `stage_cancel`. Không có thời hạn tự hủy.
- Engine lỗi trong `stage_start`: phiên đóng như lượt chạy lỗi (có draft mới → `IN_REVIEW`, không → trạng thái trước), `last_error` ghi mã lỗi.
- MCP và Workbench có thể là hai tiến trình: khóa `asyncio` theo project chỉ có tác dụng trong một tiến trình. Chống ghi đè dựa vào Supabase: `expected_status` khi mở phiên, unique index phiên, `expected_version` khi lưu draft, `locked_fields`.
- Khi stage `RUNNING` (phiên mở), Workbench không sửa draft **của stage đó** được (`INVALID_TRANSITION`); stage khác vẫn sửa được (M32). Xung đột thật xảy ra ở `IN_REVIEW`: kỹ sư sửa hoặc khóa trường, lần ghi sau của host bằng version cũ nhận `VERSION_CONFLICT` hoặc `LOCK_CONFLICT` (quyết định người dùng 2026-12-21: giữ state machine).
- `review_url` = `{WORKBENCH_URL}/?project=<project_id>&stage=<stage>&version=<draft_version>` (version thêm ở M07); Workbench đọc tham số này khi mở trang (`deepLink()` trong `api/static/ui.js`), mở đúng project và stage, và dải trên thanh tiến trình nói bản nháp của link (`linkNotice()`; nếu bản nháp đã sửa sau khi nộp thì nói cả version hiện tại).
- Workbench thấy việc của tiến trình MCP (M07, quyết định người dùng 2026-12-22): WebSocket `/projects/{id}/events` đọc lại `Orchestrator.change_marker()` (`stage_states` + phiên mở) mỗi `WORKBENCH_STATE_POLL_S` giây (mặc định 3), dấu đổi thì gửi `state_changed` (không lưu `pipeline_events`); trang tải lại draft, mặt bằng và dải phiên. `GET /projects/{id}` có `sessions` (phiên đang mở); dải phiên có nút **Hủy phiên**.

| Stage | `stage_start` tự làm | Host làm | Hiện trạng code |
|---|---|---|---|
| `devices` | Toàn bộ: đèn, thiết bị điện (kể cả dàn nóng), ổ cắm chung, công tắc (`docs/architecture.md` §10.14) | Giải thích kết quả, sửa mọi thiết bị theo lời kỹ sư (M25), nộp duyệt | `DevicesRunner` chạy 4 engine, lưu một bản nháp |
| `panels` | Toàn bộ: phân mạch, cây tủ, cân pha, nhóm RCD, vị trí tủ tầng (`docs/architecture.md` §11.1). Chưa có tủ tổng thì từ chối với `main_panel_missing`. Khi `reconcile`: đối soát và gán thiết bị mới | Đọc, giải thích, sửa tủ, feeder, mạch, nhóm RCD theo lời kỹ sư, nộp duyệt. Đặt tủ tổng bằng `panel_place_main` trước khi mở phiên (M25) | `PanelsRunner` chạy chuỗi engine, lưu một bản nháp (M20) |
| `routing` | Toàn bộ (M22): chọn trục (ứng viên đứng đầu), đi tuyến feeder và mạch nhánh, gán ống/máng, lưu một bản nháp; giữ trục, thứ tự thiết bị, điểm via, loại ống kỹ sư đã khóa | Đọc, giải thích, sửa: chọn hoặc đặt trục đứng, thứ tự thiết bị, điểm via, loại ống/máng (M25). Kỹ sư vẫn phải xác nhận trục (`RISER_UNCONFIRMED`) | `RoutingRunner` chạy engine khi `stage_start` hoặc Workbench bấm Chạy |
| `sizing` | Toàn bộ phép tính | Đọc, giải thích, chọn catalog cáp/CB/vỏ tủ/ống máng (M25) | `SizingRunner` chạy đủ |

## 5. Tool lộ ra cho host

Nguyên tắc: ít tool, tham số gọn, kết quả có trang. `ToolRegistry` vẫn là nơi khai báo; `mcp_server/` chỉ chuyển đổi.

| Nhóm | Tool | Feature |
|---|---|---|
| Chung | `project_list`, `workbench_open`, `pipeline_get_status` | M01 |
| IFC | `ifc_get_building_summary`, `ifc_get_spaces` | M01 |
| Phiên | `stage_start`, `stage_submit`, `stage_cancel` | M02 |
| Đi tiếp, cập nhật | `stage_continue`, `design_recompute`, `design_changes` (chỉ đọc) | M40 |
| Tự rà | `design_review` (chỉ đọc, ngoài hoặc trong phiên) | M47 |
| Hướng dẫn mã lỗi | `issue_guide(codes)` (chỉ đọc, không cần `project_id`) | M57 |
| Đề xuất | `proposal_find`, `proposal_present` (ngoài phiên; không có tool đồng ý) | M42 |
| Bảng hỏi | `questionnaire_get_template`, `questionnaire_save_draft` | M04 |
| Form sửa | `draft_get_form` (chỉ đọc, mọi stage) | M25 |
| Đặt tủ tổng | `panel_place_main` (ngoài phiên panels) | M25 |
| Xem trong chat | `design_view` (chỉ đọc, gắn MCP App `ui://electrical-design/viewer.html`) | M09 |
| `devices`, `panels`, `routing`, `sizing` | Đúng `TOOLSETS[stage]` trong `workflow/pipeline.py`. | M03, M05, M06, M25 |

- **`project_id`** là tham số tường minh ở mọi tool (trước đây được bind). Server kiểm tra project tồn tại ở mọi lần gọi.
- **Danh sách tool cố định.** Gọi sai stage trả `INVALID_TRANSITION` kèm việc cần làm, không ẩn/hiện tool theo stage vì host có thể giữ danh sách cũ.
- **Annotation:** tool đọc có `readOnlyHint=true`; tool ghi có `readOnlyHint=false, destructiveHint=false, openWorldHint=false`. Đây chỉ là gợi ý cho host, không phải lớp bảo vệ.
- **Kết quả:** `structuredContent` = `ToolResult`, kèm `content` dạng chữ ngắn. `review_url` không chứa token.
  - M01: `content` có một dòng tóm tắt (trạng thái, số mục, lỗi đầu tiên) và một khối JSON của `ToolResult`. Đặc tả MCP khuyên gửi kèm JSON cho client chỉ đọc `content`. `isError=true` khi `status="error"`.
- **`project_id` không tồn tại** (hoặc sai dạng UUID): `ToolResult` lỗi `INVALID_TOOL_CALL`, `entity_type="project"`, `entity_id=<project_id>` (quyết định người dùng 2026-12-21: dùng mã sẵn có, không thêm mã mới vào §8.5). Project có dòng nhưng chưa có trạng thái (chưa tải xong IFC) cũng trả lỗi này kèm việc cần làm.
- **`pipeline_propose_change` đã bỏ ở M42**, thay bằng `proposal_find`, `proposal_present`.
- **Cài đặt M40 (quyền sửa theo `basis`; `docs/agent-flow.md` §5.3, §9.1).** Thay phần "Khóa" của M25 và mọi chỗ dưới đây ghi tool đọc "chỉ chạy trong phiên".
  - Bốn tool `*_modify_draft` và `routing_place_riser` nhận `basis` (`own_initiative` mặc định, `engineer_request`) và `request_quote`. Tự ý: chỉ stage đang làm (`PROPOSAL_REQUIRED`), không khóa. Theo yêu cầu: mọi stage có bản nháp, thành khóa của kỹ sư, thiếu câu trích → `INVALID_TOOL_CALL`. `panel_place_main` với `dry_run=false` luôn cần `request_quote`.
  - Server **không kiểm được** câu trích có thật hay không; chỉ ghi vào `design_change_sets.request_quote` và hiện trên Workbench cạnh nút Hoàn tác.
  - `stage_continue(project_id, stage, expected_version)`: `Orchestrator.agree()` rồi cập nhật stage cũ, chạy stage kế. Không phải duyệt.
  - `design_recompute(project_id)`: như nút "Cập nhật". `design_changes(project_id, limit)`: các đợt thay đổi gần nhất, tối đa 40 thay đổi mỗi đợt.
  - `panel_get_draft`, `routing_get_draft`, `sizing_get_draft`, `sizing_explain_entity` chạy trong phiên hoặc khi stage có bản nháp và không đang chạy.
- **Cài đặt M25 (host sửa mọi phần tử như kỹ sư, quyết định người dùng 2026-12-23):** thay các giới hạn cũ của M03, M05, M06 (`NO_AGENT_DEVICES`, `NO_AGENT_PANEL_TREE`, `NO_AGENT_RISER`, sizing chỉ đọc) và M24 (không tool MCP nào đặt trục).
  - **Một đường sửa:** `HostTools._modify()` gọi cùng `DraftEditor.modify(actor="agent")` với Workbench, nên host dùng được thao tác dạng form (`path="form"`, `add` gọn) lẫn thao tác chuẩn, và chịu cùng kiểm tra. Trong phiên gọi thẳng editor; `in_review` đi qua `Orchestrator`.
  - **Khóa** (`contracts/locks.py`): trường host sửa vào cả `meta.locked_fields` (engine giữ khi chạy lại) và `meta.agent_locked_fields`. Khóa của kỹ sư = `locked_fields` trừ `agent_locked_fields`: host sửa, xóa, mở khóa đều nhận `LOCK_CONFLICT`. Kỹ sư sửa trường host đã khóa thì khóa thành của kỹ sư. Host chỉ `unlock` được khóa của mình, không có `lock`.
  - **Thiết bị đã xóa:** `PlacementPayload.agent_removed_ids` là phần của `removed_ids` do host xóa; host chỉ khôi phục được các mục này.
  - **Tool mới:** `sizing_modify_draft`; `routing_place_riser` (`dry_run` mặc định `true`); `panel_place_main` (`dry_run` mặc định `true`, chỉ chạy khi stage `panels` không `running`); `draft_get_form` (form §8.3.1 với lựa chọn hợp lệ).
  - **Vẫn chỉ kỹ sư:** duyệt cuối, xuất, nộp bảng hỏi, xác nhận trục. Cao độ lệch playbook do host đặt vẫn là lỗi, không hạ thành cảnh báo như khi kỹ sư đặt.
- **Cài đặt M09 (MCP App, 2026-12-22, Agent đề xuất, chờ người dùng xác nhận; test đầy đủ để sau theo người dùng):** tool chỉ đọc `design_view(project_id, stage?, storey_id?)` (`HostTools.design_view`, dữ liệu dựng bằng `tools/views/design_view.py::build_design_view`, contract `contracts/views.py::DesignView`). Chạy ở mọi trạng thái, không cần phiên, không thuộc `TOOLSETS`. Trả mặt bằng một tầng (đa giác phòng từ `IfcReader.footprint`, thiết bị kèm mạch, tủ, tuyến XY của routing), SVG cây tủ của artifact SLD (panels/sizing, ≤ 400 KB), tối đa 50 issue và `summary` chữ (adapter đưa `summary` vào `content` cho host không có UI). Tool mang `_meta.ui.resourceUri`; server khai `resources/list`, `resources/read` cho `ui://electrical-design/viewer.html` (mime `text/html;profile=mcp-app`, `mcp_server/apps.py`, `mcp_server/viewer.html`). Trang chỉ gửi `ui/initialize`, `tools/call design_view` (đổi tầng) và `ui/open-link` (mở `review_url`); SLD nhúng bằng `<img>` nên script trong SVG không chạy; không khai `csp` (host dùng mặc định chặt). K3 (link `127.0.0.1` từ khung) chờ người dùng thử.
- **Cài đặt M06 (phần MCP của routing và sizing, 2026-12-22):** `TOOLSETS[routing]` = nhóm chung + `routing_get_draft`, `routing_modify_draft`; `TOOLSETS[sizing]` = nhóm chung + `sizing_get_draft`, `sizing_explain_entity` (`workflow/pipeline.py`; M25 thêm tool sửa). Các tool dựng phương án cũ (`build_feeders`, `route_circuits`…) không lộ qua MCP.
  - `routing_get_draft`/`sizing_get_draft(project_id, section, offset, limit, entity_ids?)` đọc trang của revision mới nhất (`routing_draft_page()`/`sizing_draft_page()` trong `tools/phase3/`), không mở IFC; chỉ chạy trong phiên.
  - `routing_modify_draft(project_id, expected_version, operations)` sửa tuyến, luôn `actor="agent"` (phạm vi sửa: M25). Trong phiên: dựng lại service ghim theo revision (`runtime.routing.base.state_for_revision`, đọc IFC) rồi `modify`; khi `in_review` không có phiên: `Orchestrator.modify_draft(actor="agent")`. Trường khóa → `LOCK_CONFLICT`, version cũ → `VERSION_CONFLICT`.
  - `sizing_explain_entity` giải thích một cáp/CB theo bản nháp sizing.
  - Rủi ro: mỗi lần `routing_modify_draft` trong phiên đọc lại IFC (với `ctr.ifc` mất hàng chục giây).
- **Cài đặt M05 (panels qua MCP, 2026-12-22):** `TOOLSETS[panels]` = nhóm chung + `panel_get_draft`, `panel_modify_draft`; engine M20 dựng cả phương án trong `stage_start` (chưa có tủ tổng → `INVALID_TRANSITION` `reason=main_panel_missing` kèm việc kỹ sư cần làm).
  - `panel_get_draft(project_id, section, offset, limit, entity_ids)` đọc trang của revision mới nhất bằng `panel_draft_page()` (`tools/phase2/panel_drafts.py`, tách từ `PanelDraftService.panel_get_draft`), không mở IFC; chỉ chạy trong phiên. Mặc định gọn (`device_ids` → `device_count`), `summary` có `rationale`, `engine_notes`, `panel_tree_mode`.
  - `panel_modify_draft(project_id, expected_version, operations)` luôn `actor="agent"`. Trong phiên: dựng `PanelDraftService` từ context đã ghim (`PanelBackend.pinned_context()`, `state_for_revision()`, `service()`, đọc IFC) rồi `modify`; khi `in_review` không có phiên: `Orchestrator.modify_draft(actor="agent")`. Trường khóa → `LOCK_CONFLICT`, version cũ → `VERSION_CONFLICT`.
  - Phản hồi kỹ sư: đề xuất đã chấp nhận nhắm `panels` vào `engineer_feedback` và `brief` của lượt `stage_start` sau (đường chung của M02).
- **Cài đặt M04 (bảng hỏi qua chat, 2026-12-22, Agent đề xuất, chờ người dùng xác nhận):** hai tool không cần phiên stage, chạy ở mọi trạng thái pipeline (`HostTools`, logic trong `tools/phase0/questionnaire_drafts.py`). Chỉ có phiếu khảo sát (`mode="survey"`); playbook dạng cũ trả `INVALID_TOOL_CALL` kèm lời nhờ kỹ sư điền ở Workbench.
  - `questionnaire_get_template(project_id, offset, limit, include_answered=false)` (chỉ đọc): template đầy đủ dựng như Workbench (điền sẵn từ IFC qua `read_inventory`, cache theo model trong tiến trình), rồi `host_view()` chỉ giữ câu đang hiện theo `show_if` (xét điền sẵn + bản đã nộp + nháp) và **không** điền sẵn chắc chắn (`Prefill.source="ifc"`). Gợi ý `inferred` vẫn hiện kèm `suggested_value`. Câu đã có trong nháp hoặc bản đã nộp bị bỏ, trừ khi `include_answered`. Trả `entries` theo trang (`page`), `questions` (định nghĩa câu của trang), `counts`.
  - `questionnaire_save_draft(project_id, answers)`: 1–200 câu `{question_id, scope_id, value}`, kiểm từng câu bằng `normalize_answer()` của đường nộp (`engines/questionnaire/survey.py`) và phạm vi phòng/công trình. Câu sai → issue `INVALID_TOOL_CALL` (`entity_type="question"`, `data.scope_id`), câu đúng vẫn lưu (`status="partial"`); không câu nào đúng → `error`, không ghi. `status.*`/`note.*` bị từ chối (của kỹ sư). `value=null` xóa câu. Ghép theo `(question_id, scope_id)` rồi ghi cả mảng qua RPC `questionnaire_draft_save` (khóa `runtime_lock`, `expected_version`; xung đột thì đọc lại và ghép một lần). Nháp có `base_revision` khác revision đã nộp (hoặc khác `model_revision`) được bỏ, nháp mới bắt đầu rỗng. Trả `review_url` = `{WORKBENCH_URL}/?project=<id>&stage=questionnaire`.
  - M46: nháp cũng nhận câu kỹ sư tick trong Workbench (`source="engineer"`); AI ghi và kỹ sư ghi đi chung `save_answers()`.
  - Không có tool nộp: chỉ Workbench (`POST /projects/{id}/questionnaire/submit`) tạo `questionnaire_revisions`. Migration `20261223000000_questionnaire_drafts.sql`: `service_role` chỉ đọc bảng, ghi qua RPC.
- **Cài đặt M03:** `HostTools` thêm `placement_get_draft`, `placement_modify_draft`, `ifc_get_placement_context` (đủ `TOOLSETS[devices]`). Ba tool dùng `PlacementService` ghim theo draft mới nhất qua `DevicesEditor.service_for()` (cache chung với brief trong cùng tiến trình).
  - Host luôn sửa với `actor="agent"`, không có tham số để đổi; tham số thừa (ví dụ `actor`) bị từ chối `INVALID_TOOL_CALL`. Phạm vi sửa và khóa: M25.
  - `placement_get_draft(project_id, space_id?, offset, limit, entity_ids?)` trả dòng gọn (id, loại, tên, phòng, `position_m`, cao độ, id điều khiển/liên kết, `locked_fields`, `agent_locked_fields`) và `summary` (số theo loại, `valid`, số issue theo mã, tối đa 20 lỗi/cảnh báo); không trả `properties`, `meta`, toàn bộ `validation`.
  - `placement_modify_draft` trong phiên `devices` sửa thẳng draft (stage giữ `running`, `draft_version` tăng); khi `devices` `in_review` không có phiên thì đi `Orchestrator.modify_draft(actor="agent")` (kiểm tra plan/version hiện tại, stage giữ `in_review`). `placement_get_draft` chạy trong phiên hoặc khi `devices` `in_review` (người dùng yêu cầu 2026-12-23).
  - `ifc_get_placement_context(project_id, space_id, compact=false)` chạy trong phiên hoặc khi `devices` `in_review` (người dùng yêu cầu 2026-12-23: khỏi phải `stage_start` chạy lại engine), không đổi trạng thái stage. `compact=true` chỉ trả `space_id`, `walls`, `openings`, `furniture` (tọa độ mét, làm tròn mm); mặc định trả đủ `PlacementContext`.
- **Cài đặt M02:** `HostTools` (`workflow/host_tools.py`) thêm `stage_start`, `stage_submit`, `stage_cancel`, gọi `Orchestrator.open_session()`/`submit_session()`/`cancel_session()` trên một event loop riêng. Tool của stage đi qua `HostTools._session_for()`: tìm phiên mở của `project_id`, tool phải thuộc `toolset_for(stage, reconcile)`; không có phiên → `INVALID_TRANSITION` (`reason=no_open_session`), tool không thuộc phiên → `reason=tool_not_in_stage`, kèm việc cần làm trong `message`. Workbench và MCP dựng Orchestrator chung bằng `workflow/assembly.py::build_runtime()`. `stage_start` trả `tools` = `toolset_for(stage, reconcile)` giao với tool server đang lộ (`HostTools.session_tools()`): tool chưa lộ (như `placement_*` trước M03) không được báo cho host. Tool sửa draft khi `IN_REVIEW` (`*_modify_draft`) đi cùng tool của stage ở M03.
- **Cài đặt M01:** `workflow/host_tools.py` dựng một `ToolRegistry` cố định. `mcp_server/adapter.py` lấy nguyên schema của registry làm `inputSchema` qua low-level `mcp.server.Server`; `MCPServer` không dùng được vì nó sinh schema từ chữ ký hàm. Tool IFC đọc quy tắc đối tượng bằng `PlaybookRepository.object_rules()` (không ghim, không ghi Storage). Các lần gọi tool chạy tuần tự, vì client Supabase dùng chung không an toàn khi nhiều thread gọi cùng lúc; một lần đọc IFC lâu sẽ làm các lần gọi khác chờ.
- **IFC không đi qua tool.** File tới 250 MB tải bằng Workbench.

## 6. Quyền duyệt và bảo mật

**Bất biến: không có tool nào của MCP hay `agent_core/` duyệt (kể cả duyệt cuối), áp dụng, mở lại stage hay xuất.** `ToolRegistry.add()` từ chối tên đặc quyền và `scripts/check_architecture.py` quét mã nguồn.

Không dựa vào `_meta.ui.visibility=["app"]` để giấu nút duyệt: đặc tả có quy định, nhưng [Cursor đã xác nhận vẫn lộ tool đó cho model](https://forum.cursor.com/t/mcp-apps-tools-with-meta-ui-visibility-app-still-exposed-to-the-agent/177395). Elicitation cũng không thay cho duyệt: kỹ sư phải nhìn thấy mặt bằng và SLD.

| Rủi ro | Xử lý |
|---|---|
| Tunnel lộ trang duyệt | Hai cổng; tunnel chỉ trỏ 8001; Workbench chỉ bind `127.0.0.1` (M01) |
| Người lạ gọi `/mcp` qua tunnel | Bắt buộc xác thực khi không phải localhost; từ chối khởi động nếu thiếu (M08: `mcp_server/auth.py`, xem §7) |
| Trang web khác gọi vào localhost | Kiểm tra `Host` và `Origin` ở cả hai cổng (M01): Workbench dùng `api/host_guard.py` (HTTP và WebSocket; 421/403, WebSocket đóng mã 1008), MCP dùng `TransportSecuritySettings` của SDK. Tên host được phép: `ALLOWED_HOSTS` (mặc định `127.0.0.1`, `localhost`, `[::1]`, mọi cổng). `electrical-mcp serve` chỉ bind ngoài localhost khi có `MCP_AUTH_TOKEN` (M08) |
| Host khai sai là "kỹ sư yêu cầu" *(M40)* | Server MCP không thấy hội thoại nên không kiểm được: ghi lại câu trích, hoàn tác được, duyệt cuối vẫn của kỹ sư |
| Chữ trong IFC chứa lệnh cho AI | Skill ghi rõ là dữ liệu; kỹ sư vẫn phải duyệt |
| **Host có shell (Claude Code) tự gọi API duyệt** | **Không chặn tuyệt đối được** khi cùng máy, cùng tài khoản. Giảm thiểu: skill cấm, ghi log mọi lần duyệt, khuyên dùng Claude Desktop khi thiết kế thật |

## 7. Kết nối host

| Host | Cách nối | Skill |
|---|---|---|
| Claude Code | HTTP `http://127.0.0.1:8001/mcp` (chạy `electrical-mcp serve` trước) | Plugin |
| Claude Desktop | `electrical-mcp stdio` (cầu nối mỏng tới cổng 8001, cần `serve` đang chạy; tự gắn header `MCP-Protocol-Version` sau `initialize`) | Plugin hoặc tải skill lên |
| ChatGPT | [Cần HTTPS công khai hoặc Secure MCP Tunnel](https://developers.openai.com/plugins/deploy/connect-chatgpt) | [Plugin có thư mục `skills/`](https://developers.openai.com/plugins/build/skills) |

Cùng một `SKILL.md` dùng cho cả hai. Phần khác nhau (manifest, kết nối) sinh ở M08.

**Cài đặt M08 (2026-12-22, Agent đề xuất, chờ người dùng xác nhận; chưa có test tự động theo yêu cầu người dùng "test để sau"):**

- Xác thực (`mcp_server/auth.py`): `MCP_AUTH_TOKEN` (≥ 32 ký tự, tạo bằng `electrical-mcp token`) bật `BearerAuthMiddleware` trên `/mcp`: thiếu hoặc sai `Authorization: Bearer` → 401 kèm `WWW-Authenticate: Bearer`, so sánh hằng thời gian. Đường dẫn khác `/mcp` không có route nên trả 404 (Workbench không ra tunnel). `auth_problem()`: server "ra ngoài" khi `MCP_HOST` không phải loopback hoặc `MCP_PUBLIC_URL` trỏ host không phải loopback; khi đó thiếu token thì `electrical-mcp serve` trả mã 2, không bind. Host của `MCP_PUBLIC_URL` được thêm vào danh sách Host/Origin hợp lệ. Cầu nối `stdio` gắn token từ `.env` nếu có.
- Gói (`scripts/build_plugins.py`, nguồn duy nhất `plugin/skills/`):
  - Claude Code: `plugin/` là plugin (`plugin/.claude-plugin/plugin.json`, `plugin/.mcp.json` khai server HTTP `${ELECTRICAL_MCP_URL:-http://127.0.0.1:8001/mcp}` với header `Bearer ${MCP_AUTH_TOKEN:-}`); repo là marketplace `mvp-electrical` (`.claude-plugin/marketplace.json`).
  - Claude Desktop: `dist/plugins/claude-desktop/` có zip từng skill để tải lên và đoạn `claude_desktop_config.json` chạy `uv run --directory <repo> electrical-mcp stdio`; `--install-claude-desktop` ghép vào cấu hình (sao lưu file cũ). Không dùng MCPB: bundle không có cách chạy `uv` của máy đã được tài liệu hóa.
  - ChatGPT: `plugin/plugin.json` (bố cục portable) → `dist/plugins/chatgpt/plugins/electrical-design/` + `.agents/plugins/marketplace.json`. ChatGPT chỉ nhận auth `none`/`oauth`/`mixed`, không nhận token tĩnh, nên đường đề xuất là **Secure MCP Tunnel**: `tunnel-client` chạy trên máy, nối ra OpenAI và tới `http://127.0.0.1:8001/mcp`; server vẫn chỉ nghe localhost. Rủi ro: ai trong workspace ChatGPT gắn được tunnel đó thì gọi được tool. OAuth cho tunnel công khai chưa làm. `--chatgpt-app-id` ghi `.app.json` và `.codex-plugin/plugin.json` khi đã có ID app của server.
- Tiện ích: `scripts/start_local.py` bật Workbench và MCP cùng lúc; `scripts/check_playbook_ready.py` kiểm (chỉ đọc) playbook có đủ bảng, tham số cho cả luồng. Hướng dẫn thử: `docs/try-it.md`. Quyền thêm MCP tùy chỉnh trong ChatGPT phụ thuộc gói và chính sách workspace; phải thử trên tài khoản thật.

SDK: gói Python `mcp` bản 2.x (`MCPServer`; [tên `FastMCP` cũ không còn](https://py.sdk.modelcontextprotocol.io/v2/migration/)), đã có sẵn extension [MCP Apps](https://py.sdk.modelcontextprotocol.io/v2/advanced/apps/).

## 8. Cấu trúc repo

```
mcp_server/        # M01: server.py (MCPServer), adapter.py (ToolRegistry → MCP), cli.py
plugin/           # plugin Claude Code (.claude-plugin/, .mcp.json) + OpenAI (plugin.json); skills/ là nguồn duy nhất (M08)
workflow/          # orchestrator, pipeline, briefs, runtime_* (trước là agent/)
api/               # Workbench: REST + WebSocket + static
tools/ engines/ ifc_engine/ contracts/ database/ sld/ exports/ config/
supabase/migrations/
```

## 9. Điểm chưa chắc

| # | Câu hỏi | Trả lời ở |
|---|---|---|
| K1 | Model của host có theo đúng quy trình nhiều bước, hay bỏ phòng và quên `stage_submit`? | M03, điểm quyết định đi tiếp |
| K2 | Tool chạy lâu (đọc cửa IFC lớn ~130–170 s lần đầu) có bị host hết giờ? | M01 đo; nếu có thì tính trước sau khi tải IFC. Đo 2026-12-21 trên `ctr.ifc` (55,9 MB, máy dev Windows, fake store): `ifc_get_building_summary` lần đầu 9,3 s, lần sau 0,1 s; `ifc_get_spaces` 0,1 s. Hai tool này không dựng hình cửa. M03 (2026-12-22, fake store, playbook giả đủ bốn engine): `stage_start(devices)` 265 s trên `ctr.ifc`, 12 s trên nhà mẫu; `ifc_get_placement_context` lần đầu 22,7 s trên `ctr.ifc` (trước khi runner dùng chung cache với editor: 70 s), sau đó 0,2 s. Còn phải đo trên host thật (`docs/decision-point-1.md`) |
| K3 | MCP App trong Claude và ChatGPT có mở được link tới `127.0.0.1`? | M09 (khung dùng `ui/open-link`; người dùng thử) |
| K4 | Gói ChatGPT của người dùng có cho thêm MCP có quyền ghi? | M08 (người dùng thử Secure MCP Tunnel, `docs/try-it.md`) |
