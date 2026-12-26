# AGENTS.md — Quy tắc cho coding Agent

Dự án: **MCP server và skill thiết kế hệ thống điện từ IFC kiến trúc (nhà phố 2–5 tầng)**, cắm vào Claude và ChatGPT.
Python 3.12 (`uv`), FastAPI, ifcopenshell, Supabase, MCP.

Tài liệu chuẩn, theo thứ tự ưu tiên: `docs/agent-flow.md` (luồng không khóa phase, duyệt cuối, tính lại, đề xuất, lõi agent), `docs/mcp-architecture.md` (MCP, phiên stage, giao diện, bảo mật), `docs/architecture.md` (miền điện, contract, engine, IFC, Supabase). Mâu thuẫn giữa các file thì **file đứng trước thắng**; code khác tài liệu thì **tài liệu thắng**. Phần của `docs/agent-flow.md` thuộc feature chưa làm thì hai file sau vẫn mô tả đúng code hiện tại.

"Coding Agent" là bạn, người sửa repo này. "Host AI" là Claude/ChatGPT chạy thiết kế qua MCP. "Agent thiết kế" là lõi trong `agent_core/`, chạy trong Workbench. Đừng lẫn các vai. Quy tắc quyền cho Host AI áp dụng cho cả Agent thiết kế.

Các từ **PHẢI / KHÔNG ĐƯỢC** là ràng buộc bắt buộc. Các từ **NÊN** là khuyến nghị.

---

## 1. Quy tắc khởi động (Startup Rules)

Trước khi viết bất kỳ dòng code nào, làm **đúng thứ tự** sau:

1. Đọc hết file này.
2. Đọc mục trên cùng của `session-handoff.md`.
3. Đọc `sprint-contract.md` và feature đang làm trong `feature_list.json`.
4. Đọc `docs/agent-flow.md` (mục của feature đang làm) và `docs/mcp-architecture.md`. Với `docs/architecture.md` (rất dài), chỉ đọc các mục nêu trong `arch_refs` của feature.
5. Chạy `bash init.sh`. Nếu lỗi thì sửa môi trường trước, không bắt đầu feature.
6. Đọc khi cần: `docs/PRODUCT.md` (yêu cầu), `docs/RELIABILITY.md` (khi có ghi dữ liệu, log, timeout), `docs/implementation-plan.md` (mốc, điểm quyết định).
7. Trước khi đặt `pass` hoặc kết thúc phiên: `evaluator-rubric.md`, `clean-state-checklist.md`.

Nếu một file trong danh sách trên chưa tồn tại, ghi rõ điều đó trong báo cáo cuối phiên. **Không** tự bịa nội dung để thay thế.

---

## 2. Quy tắc làm việc (Working Rules)

- Mỗi lần chỉ làm **một feature** (một mục trong `feature_list.json`).
- **Không** đánh dấu feature hoàn thành chỉ vì đã thêm code.
- **Không** âm thầm thay đổi quy tắc kiểm chứng (test, ngưỡng, rubric, script kiểm tra) trong lúc implement. Muốn đổi thì nêu rõ lý do trong báo cáo và `session-handoff.md`.
- Giữ thay đổi trong phạm vi feature đã chọn. Chỉ được sửa ngoài phạm vi khi có blocker, và chỉ sửa hẹp nhất có thể. Ghi lại chỗ sửa đó.
- **Không** xóa hoặc vô hiệu hóa test để làm pipeline xanh.
- Gặp mâu thuẫn giữa code và tài liệu thì làm theo tài liệu. Nếu chính tài liệu sai hoặc thiếu, dừng lại và ghi vào báo cáo; không tự quyết thiết kế mới.
- Vòng lặp LLM và provider **chỉ** nằm trong `agent_core/`. Hướng dẫn nghiệp vụ **chỉ** nằm ở `plugin/skills/`, dùng chung cho MCP và lõi agent; không chép thành bản thứ hai.
- Đổi tên, tham số hoặc kết quả của một tool thì **PHẢI** sửa skill nhắc tới tool đó trong cùng thay đổi.
- Chạy test với -q --tb=short, chỉ lấy vài dòng cuối; khi lỗi, chạy lại đúng test lỗi để xem chi tiết.
---

## 3. Ranh giới kiến trúc (bắt buộc)

Script `scripts/check-architecture.sh` kiểm tra tự động các quy tắc này. Vi phạm là lỗi, không phải cảnh báo. Vi phạm đã biết nằm trong `scripts/architecture-baseline.txt`; chỉ được **xóa** dòng khỏi baseline khi đã sửa, không được thêm dòng.

| Tầng | Được import | KHÔNG ĐƯỢC |
|---|---|---|
| `contracts/` | `pydantic`, thư viện chuẩn | Mọi package khác của dự án |
| `engines/` | `contracts/`, thư viện tính toán (`networkx`, `shapely`, `math`) | `database/`, `tools/`, `workflow/`, `mcp_server/`, `api/`, `supabase`; mọi I/O mạng hoặc file |
| `ifc_engine/` | `contracts/`, `ifcopenshell` | `database/`, `tools/`, `workflow/`, `mcp_server/`, `api/` |
| `dxf_engine/` | `contracts/`, `ezdxf`, `shapely` | Mọi package khác của dự án; `ifcopenshell`, `supabase`; mọi I/O mạng |
| `sld/`, `exports/` | `contracts/` | như `ifc_engine/` |
| `tools/` | `contracts/`, `engines/`, `ifc_engine/`, `dxf_engine/`, `database/`, `sld/`, `exports/` | `workflow/`, `mcp_server/`, `api/`, `fastapi`, `mcp` |
| `database/` | `contracts/`, `supabase`, `config/` | `engines/`, `ifc_engine/`, `tools/`, `sld/`, `exports/`, `workflow/`, `mcp_server/`, `api/` |
| `workflow/` | mọi tầng trừ `mcp_server/`, `api/` | `mcp_server/`, `api/`, `fastapi`, `mcp` |
| `mcp_server/` | `workflow/`, `tools/`, `contracts/`, `config/`, SDK `mcp` | `engines/`, `ifc_engine/`, `sld/`, `exports/`, `database/`, `api/`, `fastapi`, `supabase`, `ifcopenshell` |
| `agent_core/` | `contracts/`, `config/`, `workflow.host_tools`, SDK `openai` | Module khác của `workflow/` (nhất là `workflow.orchestrator`), `tools/`, `engines/`, `ifc_engine/`, `dxf_engine/`, `sld/`, `exports/`, `database/`, `api/`, `mcp_server/`, `supabase`, `fastapi`, `ifcopenshell` |
| `api/` (Workbench) | `workflow/`, `agent_core/`, `contracts/`, `database/` (chỉ đọc) | `mcp_server/`; gọi `engines/` trực tiếp cho thao tác ghi |
| mọi nơi | | `groq`, `google`, `anthropic`, `sqlite3`, `openpyxl`; SDK `openai` ngoài `agent_core/`; SDK `mcp`/`mcp_types` ngoài `mcp_server/` và `tests/`; `agent_core/` ngoài `api/` và `tests/` |

Các bất biến khác:

- **Supabase là nguồn dữ liệu duy nhất.** Không thêm SQLite, file JSON trạng thái, hay đọc Excel lúc runtime. Cache trong `workspace_dir` phải xóa được và tái tạo được.
- **LLM không bao giờ tự duyệt, tự áp dụng (apply) hoặc tự export.** Các tool `*_approve`, `*_apply`, `*_finalize`, `export_*`, `stage_reopen` không được có trong MCP server hay `agent_core/`. Lời "đồng ý" trong chat không phải duyệt cuối; duyệt cuối chỉ là nút của kỹ sư trên Workbench. Không dựa vào annotation hay `visibility` của MCP để bảo vệ.
- **Workbench không được ra Internet.** Tunnel hoặc HTTPS công khai chỉ trỏ vào cổng MCP, và phải có xác thực.
- **Trạng thái phiên stage, hội thoại và lượt chạy của agent nằm ở Supabase**, không nằm trong RAM hay trong phiên MCP.
- **Không hard-code giá trị kỹ thuật điện** (sụt áp, hệ số, dự phòng, Iz, kích thước…). Mọi giá trị lấy từ playbook (`tham_so_thiet_ke` và các bảng catalog) qua `PlaybookRepository`.
- **Contract nằm duy nhất trong `contracts/`.** Không định nghĩa lại model Pydantic trùng ở nơi khác.
- **Đơn vị SI và hậu tố đơn vị** trong tên trường (`_m`, `_a`, `_w`, `_pct`…). Tọa độ là mét trong hệ tọa độ thế giới của model.
- **Định danh:** dùng IFC GlobalId cho phần tử kiến trúc; dùng UUID ổn định cho thực thể thiết kế. GlobalId của phần tử do hệ thống tạo phải tất định (`ifc_engine/ids.py`).
- **Ghi nhiều bảng cùng lúc phải qua RPC** (transaction Postgres). Bước apply và export phải idempotent.
- **Không sửa lịch sử revision.** Mọi thay đổi tạo version mới.

---

## 4. Định nghĩa hoàn thành (Definition of Done)

Feature hoàn thành = **kiểm chứng end-to-end đã đạt**, không phải "đã viết code".

Các mức kiểm chứng bắt buộc, chạy theo thứ tự:

1. **Unit test đạt:** `uv run pytest tests/unit`
2. **Integration test đạt:** `uv run pytest tests/integration --run-cloud` (dùng IFC mẫu trong `tests/fixtures/`, **Supabase cloud project test riêng** hoặc fake store). Xem mục 4.1.
3. **Kiểm chứng luồng end-to-end đạt:** `uv run pytest tests/e2e` (client MCP giả lập theo kịch bản + Workbench API trên IFC mẫu; không gọi LLM)

Quy tắc:

- Mức 1 lỗi thì **không** chạy mức 2. Mức 2 lỗi thì **không** chạy mức 3.
- Repository vẫn khởi động lại được theo đường chuẩn (`bash init.sh`) sau khi thay đổi.
- Feature xuất hiện trong `feature_list.json` với `status: "pass"` và `evidence` đạt chuẩn ở mục 6.

Mọi test dùng LLM giả. Gọi model thật chỉ khi người dùng cho phép trong phiên, sau khi báo ước tính số token.

Test có marker `live` (gọi Supabase **project chính**) và lượt thử bằng host AI thật (Claude, ChatGPT) **không** thuộc Definition of Done và chỉ chạy khi người dùng cho phép rõ ràng.

### 4.1 Test trên Supabase cloud (project test riêng)

Quyết định của người dùng ngày 2026-12-01: máy dev không chạy được Supabase local (thiếu RAM), nên test DB chạy trên **một project Supabase cloud riêng cho test**. Agent được phép tự làm, **không cần hỏi lại**, các việc sau, **chỉ trên project test**:

- Chạy `bash scripts/test-db.sh reset|push|dry-run` (áp/đặt lại migration lên project test).
- Ghi, sửa, xóa dữ liệu và object Storage trên project test trong lúc chạy test.

Ràng buộc bắt buộc:

- Cấu hình nằm trong `.env.test` (gitignored, mẫu `.env.test.example`). Test cloud **KHÔNG ĐƯỢC** đọc `SUPABASE_URL`/`SUPABASE_KEY` của `.env`.
- Test chạm cloud mang marker `cloud`; chỉ chạy với cờ `--run-cloud`. Có cờ mà thiếu `.env.test` → test **lỗi** (không được skip ngầm).
- Guard `tests/support/cloud_guard.py` và `scripts/test-db.sh` **PHẢI** từ chối chạy khi ref của project test trùng ref trong `supabase/.temp/project-ref` hoặc trong `SUPABASE_URL` của `.env`.
  Ngoại lệ (quyết định người dùng 2026-12-02): khi `.env.test` đặt `SUPABASE_TEST_ALLOW_APP_ENV=1`, `SUPABASE_URL` của `.env` được phép trỏ vào chính project test (app dev chạy trên project test). Ref trùng `supabase/.temp/project-ref` luôn bị từ chối, kể cả khi có cờ.
- **KHÔNG ĐƯỢC** dùng `supabase db reset --remote` / `db push --remote` không kèm URL (sẽ nhắm vào project chính đang link). Chỉ gọi qua `scripts/test-db.sh`.
- **KHÔNG ĐƯỢC** chạy `supabase link` (ghi đè liên kết của project chính).
- Mỗi test tạo dữ liệu dưới project có tên tiền tố `pytest-<run_id>` và tự dọn trong fixture; `scripts/cleanup_test_cloud.py` dọn phần sót.
- Mọi thao tác lên **project chính** vẫn theo mục 9.

### 4.2 Nhịp chạy test và IFC dùng chung (quyết định người dùng 2026-12-22)

- Trong lúc làm một feature: chạy unit và **các file integration liên quan** tới feature đó.
- Toàn bộ `tests/integration --run-cloud` chạy **một lần ở cuối đợt**, trên code cuối cùng, trước khi đặt `pass` cho các feature trong đợt. Không feature nào được `pass` nếu chưa qua lượt đầy đủ đó.
- IFC mẫu chỉ upload lên project test **một lần mỗi lượt chạy**, bằng fixture `scope="session"` trong `tests/integration/conftest.py` (`ctr_cloud_project`, `sample_cloud_project`), qua đúng đường upload thật (`POST /projects`). Không tách test upload file lớn ra sau một cờ riêng.
- Test **chỉ đọc** dùng chung các project đó; test **ghi** tạo project riêng. Test đo "lần đọc đầu" dùng `workspace_dir` riêng (cache lạnh), không upload lại.
- Dữ liệu dựng tốn kém mà chỉ đọc (reader `ctr_tran_gia_hop_ky_thuat.ifc`, cảnh thử đi tuyến) dùng chung theo package (`tests/integration/phase3/conftest.py`), không dựng lại cho từng test.

---

## 5. Kết thúc phiên (End Of Session)

Trước khi kết thúc một phiên:

1. Cập nhật trạng thái và `evidence` trong `feature_list.json`.
2. Cập nhật file trong `docs/` nếu thay đổi ảnh hưởng tới kiến trúc, contract, schema hoặc vận hành.
3. Ghi mọi rủi ro hoặc blocker chưa giải quyết vào báo cáo cuối phiên.
4. Chạy `bash scripts/check.sh` (lint, format, type check, kiểm tra `feature_list.json`, unit test).
5. Chạy `bash scripts/check-architecture.sh`.
6. Cập nhật `session-handoff.md` (mục 7).
7. Commit với message mô tả rõ, **chỉ khi** công việc ở trạng thái an toàn (các lệnh kiểm tra đạt). Không commit `.env` hay file chứa secret.
8. Để repository đủ sạch cho phiên sau chạy được quy trình khởi động (xem `clean-state-checklist.md`).

---

## 6. Chuẩn viết bằng chứng (Evidence Writing Standard)

Khi đặt `status` của một feature thành `"pass"` trong `feature_list.json`, trường `evidence` **PHẢI** đáp ứng **tất cả** các điều sau:

1. **Nêu tên hàm hoặc lớp cụ thể.** Ví dụ: `PanelProposer.propose_circuits()`, `run_sizing()`, không chỉ viết "hàm phân mạch".
2. **Nêu file nguồn.** Ví dụ: `engines/circuits/proposer.py`, `workflow/orchestrator.py`.
3. **Nêu điểm giao tiếp nếu feature vượt ranh giới tầng:**
   - tên tool MCP (ví dụ `panel_save_draft`);
   - endpoint API (ví dụ `POST /projects/{id}/stages/{stage}/approve`);
   - RPC hoặc bảng Supabase (ví dụ RPC `design_save_revision`, bảng `design_revisions`);
   - sự kiện WebSocket (ví dụ `type="draft_saved"`).
4. **Nêu kết quả quan sát được:** một dòng được ghi vào bảng, một file được upload lên Storage, một layer IFC được sinh ra, một chuyển trạng thái của `stage_states`, một artifact SVG/CSV, một sự kiện được phát, hoặc một test cụ thể đạt (tên test).
5. **Bao phủ ít nhất một trường hợp biên hoặc ràng buộc:** dữ liệu playbook thiếu (`PLAYBOOK_MISSING_DATA`), xung đột version (`VERSION_CONFLICT`), trường bị khóa (`LOCK_CONFLICT`), không có tuyến (`NO_ROUTE`), file IFC2X3 bị từ chối, chạy lại idempotent, v.v.

Ví dụ đạt chuẩn:

> `Orchestrator.approve()` trong `workflow/orchestrator.py` gọi RPC `design_approve_revision` qua `RevisionStore.approve()` (`database/revision_store.py`), chuyển `stage_states(panels)` từ `in_review` sang `applying` rồi `approved` và sinh `layer_panels` trong bucket `ifc-files` (test `tests/integration/test_panel_approve.py::test_approve_writes_layer`). Edge case: duyệt một version cũ trả `409 VERSION_CONFLICT` và không đổi trạng thái (`test_approve_rejects_stale_version`).

**Không** viết bằng chứng kiểu:

- "Đã implement feature và chạy tốt"
- "Đã test và xác minh"
- "Đã thêm code cho feature này"

Đó là lời khẳng định, không phải bằng chứng; không thể kiểm chứng chỉ từ văn bản.

---

## 7. Bàn giao phiên (Session Handoff)

Khi tiếp tục công việc, đọc `session-handoff.md` để lấy bối cảnh phiên trước.

Khi kết thúc phiên, thêm một mục mới **lên đầu** `session-handoff.md` (ghi ngày theo định dạng `YYYY-MM-DD`) gồm:

- Việc đã hoàn thành
- Việc còn lại
- Blocker hoặc quyết định đã đưa ra (kèm lý do)
- Danh sách file đã sửa
- Kết quả benchmark/hiệu năng nếu có (ví dụ thời gian dựng đồ thị routing, số vòng lặp sizing)

Không xóa các mục cũ trong `session-handoff.md`. Các phiên trước 2026-12-16 nằm ở `docs/archive/session-handoff-agent.md`.

---

## 8. Lệnh kiểm chứng (Verification Commands)

```bash
bash init.sh                          # cài dependency (uv sync), kiểm tra .env, khởi tạo sạch
uv run ruff check .                   # lint
uv run ruff format --check .          # kiểm tra format
uv run mypy contracts engines dxf_engine sld exports   # type check (thêm mcp_server từ M01)
uv run pytest tests/unit              # mức 1
uv run pytest tests/integration --run-cloud   # mức 2 (Supabase project test, mục 4.1)
bash scripts/test-db.sh reset         # đặt lại project test và áp mọi migration
uv run pytest tests/e2e               # mức 3
bash scripts/check.sh                 # gộp: lint + format + type check + feature_list + unit test
uv run python scripts/validate_feature_list.py   # kiểm tra cấu trúc và evidence của feature_list.json
bash scripts/check-architecture.sh    # kiểm tra ranh giới tầng (mục 3)
```

Trên Windows, chạy các lệnh `bash` bằng Git Bash.

---

## 9. An toàn và bí mật

- **Không** in, log, commit hoặc gửi ra ngoài giá trị trong `.env` (`SUPABASE_KEY`, `API_TOKEN`, `LLM_API_KEY`…).
- **Không** gửi bản vẽ công trình thật lên API LLM miễn phí. Dùng `tests/fixtures/Ifc4_SampleHouse.ifc`.
- Backend dùng key `service_role` / `sb_secret_*`. **Không** nới quyền `anon`/`public` trên Supabase để chữa lỗi.
- **Không** chạy lệnh ghi lên Supabase **project chính**, gọi LLM thật, hay xóa dữ liệu/bucket của project chính khi chưa được người dùng cho phép rõ ràng trong phiên. Project test riêng theo mục 4.1 là ngoại lệ đã được cho phép thường trực.
- **Không** dùng `--no-verify`, không force push, không viết lại lịch sử git.
- Migration Supabase chỉ được **thêm mới** trong `supabase/migrations/`; không sửa migration đã áp dụng.
