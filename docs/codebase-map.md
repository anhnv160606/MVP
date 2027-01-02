# Bản đồ codebase — vai trò từng file

> Lập ngày 2026-12-19 trên nhánh `MCP_SERVER` (commit `3a62854` + thay đổi chưa commit).
> Mục đích: đọc một lần là biết **file nào làm gì, gọi ai, và chỗ nào cần để ý**.
> Đây là ảnh chụp tại thời điểm lập; tài liệu chuẩn vẫn là `docs/mcp-architecture.md` và `docs/architecture.md`.

---

## 0. Tóm tắt trong 1 phút

- Repo có **440 file được git theo dõi**: khoảng 200 file Python chạy thật, 161 file test, 31 file Supabase, phần còn lại là tài liệu, script, giao diện web.
- Sản phẩm đích gồm 3 phần: **MCP server** (cho Claude/ChatGPT gọi), **skill** (hướng dẫn cho AI), **Workbench** (trang web cho kỹ sư duyệt).
- **Hiện trạng thật:** Workbench + lõi tính toán chạy được. **Thư mục `mcp_server/` chưa tồn tại** — tức là phần "cắm vào Claude" (M01) chưa có dòng code nào. Skill đã có bản nháp.
- `feature_list.json`: **0 feature `pass`**, 9 `in_progress` (M00, M12–M20), 12 `not_started` (M01–M11).
- Pipeline thiết kế có 6 stage theo thứ tự: `questionnaire → devices → panels → routing → sizing → export`. Mỗi stage: **chạy engine → bản nháp → kỹ sư sửa/duyệt → áp vào IFC**.

---

## 1. Kiến trúc theo tầng (đọc từ dưới lên)

```
              ┌──────────────────────────┐      ┌───────────────────────┐
  Kỹ sư ────▶ │ api/  (Workbench, :8000) │      │ mcp_server/ (CHƯA CÓ) │ ◀── Claude/ChatGPT
              └────────────┬─────────────┘      └──────────┬────────────┘
                           ▼                               ▼
              ┌────────────────────────────────────────────────────────┐
              │ workflow/  state machine, phiên stage, runner từng stage │
              └────────────┬───────────────────────────────────────────┘
                           ▼
              ┌────────────────────────────────────────────────────────┐
              │ tools/  ghép engine + IFC + DB thành "thao tác" có tên   │
              └──┬──────────┬──────────────┬────────────┬──────────────┘
                 ▼          ▼              ▼            ▼
           engines/    ifc_engine/     sld/, exports/   database/ ──▶ Supabase
          (tính toán   (đọc/ghi IFC)   (SVG, CSV)       (đọc/ghi DB, Storage)
           thuần)
                 └──────────┴──────────────┴────────────┘
                                   ▼
                        contracts/  (Pydantic: kiểu dữ liệu dùng chung)
```

Quy tắc import giữa các tầng nằm ở `AGENTS.md` §3 và được `scripts/check_architecture.py` kiểm tự động. Ý chính:

| Tầng | Được phép | Vì sao |
|---|---|---|
| `contracts/` | chỉ pydantic | Là "từ điển" chung, không phụ thuộc ai |
| `engines/` | `contracts/` + thư viện toán | Thuần, không I/O → test dễ, tất định |
| `ifc_engine/`, `sld/`, `exports/` | `contracts/` (+ ifcopenshell) | Chỉ biến đổi dữ liệu ↔ file |
| `database/` | `contracts/`, supabase | Chỉ nói chuyện với Supabase |
| `tools/` | mọi tầng dưới | Nơi ghép |
| `workflow/` | mọi tầng trừ `api/`, `mcp_server/` | Điều phối |
| `api/` | `workflow/`, `contracts/`, `database/` (đọc) | Giao diện |

**Phase ↔ stage** (tên thư mục `tools/phaseN` là tên cũ):

| Thư mục | Stage |
|---|---|
| `tools/phase0/` | IFC upload + `questionnaire` |
| `tools/phase1/` | `devices` (đèn, ổ cắm, công tắc, thiết bị điện) |
| `tools/phase2/` | `panels` (tủ điện, phân mạch) |
| `tools/phase3/` | `routing`, `sizing`, `export` |

---

## 2. Luồng chạy thực tế của một stage (ví dụ `devices`)

1. Kỹ sư bấm **Chạy** trong Workbench → `api/static/app.js` gọi `POST /projects/{id}/stages/devices/run`.
2. `api/routes/stages.py` → `Orchestrator.run_stage()` (`workflow/orchestrator.py`): kiểm transition (`workflow/pipeline.py::check_transition`), ghim playbook (`database/context_store.py`), chuyển `stage_states` sang `running`.
3. Orchestrator gọi runner của stage: `DevicesRunner` (`workflow/runtime.py`) → `EngineRun` (`tools/phase1/engine_run.py`) chạy 4 engine trong `engines/devices/` + `engines/lighting/`.
4. Kết quả lưu thành **bản nháp** qua `PlacementService` (`tools/phase1/placement_drafts.py`) → `RevisionStore` (`database/revision_store.py`) → RPC Supabase, bảng `design_revisions`. Trạng thái → `in_review`.
5. Sự kiện tiến độ đi qua `EventBus` (`api/events.py`) → WebSocket `/projects/{id}/events` → giao diện.
6. Kỹ sư kéo thả/sửa form → `POST .../draft/operations` hoặc `.../draft/form` → `DevicesEditor`. Hoàn tác: `.../draft/undo|redo` (`workflow/draft_history.py`).
7. Kỹ sư **Duyệt cuối** (đủ bốn stage) → `POST /projects/{id}/finalize` → `Orchestrator.finalize()` → `DevicesApplier` → `placement_apply` (`tools/phase1/placement_apply.py`) ghi layer IFC (`ifc_engine/writers/devices.py`) lên Storage.

Stage khác tương tự: `PanelsRunner/Editor/Applier` (`workflow/runtime_panels.py`), `SizingRunner/...` (`workflow/runtime_sizing.py`), `RoutingEditor` (`workflow/runtime_routing.py` — **chưa có runner**, Workbench trả `409 no_runner`), `ProjectExporter` (`workflow/runtime_export.py`).

---

## 3. File gốc của repo

| File | Vai trò |
|---|---|
| `AGENTS.md` | Luật cho coding agent: thứ tự khởi động, ranh giới tầng, Definition of Done, chuẩn evidence. **File quan trọng nhất để kiểm soát AI code** |
| `README.md` | Giới thiệu ngắn, cách chạy Workbench |
| `feature_list.json` | Danh sách feature M00–M20, trạng thái, tiêu chí chấp nhận, evidence. Kiểm bởi `scripts/validate_feature_list.py` |
| `sprint-contract.md` | Phạm vi sprint hiện tại (vẫn ghi "chờ người dùng xác nhận") |
| `session-handoff.md` | Nhật ký bàn giao từng phiên, mới nhất ở trên |
| `evaluator-rubric.md` | Rubric chấm trước khi đặt `pass` |
| `clean-state-checklist.md` | Checklist để repo sạch cuối phiên |
| `init.sh` | `uv sync`, kiểm `.env`, khởi tạo |
| `pyproject.toml`, `uv.lock`, `.python-version` | Dependency Python 3.12 (FastAPI, ifcopenshell, supabase, shapely, networkx). **Chưa có gói `mcp`** |
| `.env.example`, `.env.test.example` | Mẫu cấu hình (app / project Supabase test) |
| `.gitignore` | Bỏ qua `.env`, `*.ifc` (trừ fixtures), `data/`, cache |
| `.github/workflows/ci.yml` | CI trên `main`: init → check.sh → check-architecture → e2e |
| `.claude/launch.json` | Cấu hình preview Workbench cho Claude Code (chưa commit) |

**File lạ ở gốc, không được git theo dõi** (nên dọn hoặc chuyển chỗ): `1. DIEN_NUOC.dwg` (3 MB), `Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx` (phiếu gốc làm căn cứ bảng hỏi), `image-1797507755846.png`, thư mục `out/` (ảnh/SVG/IFC minh chứng M12–M18), `dist/` (wheel cũ tên `electrical_design_agent-0.1.0`), `data/` (cache workspace: IFC tải về, JSON mặt bằng; **và `data/runtime.sqlite3` — tàn dư hướng cũ, trái bất biến "không SQLite"**).

---

## 4. `docs/` — tài liệu

| File | Vai trò |
|---|---|
| `mcp-architecture.md` | Kiến trúc đích MCP (thắng khi mâu thuẫn). Ngắn, nên đọc trước |
| `architecture.md` | Đặc tả miền điện, contract, engine, IFC, Supabase — **3 563 dòng**, docstring trong code trỏ về các mục `§x.y` của file này |
| `implementation-plan.md` | Các mốc M00–M10, điểm quyết định, câu hỏi D1–D4 chờ bạn trả lời |
| `PRODUCT.md` | Yêu cầu sản phẩm, tiêu chí thành công |
| `RELIABILITY.md` | Log, timeout, ghi dữ liệu an toàn |
| `playbook-assumptions.md` | Các giá trị kỹ thuật **giả định** đã đưa vào playbook (cần kỹ sư xác nhận) |
| `archive/` | Feature list và handoff của hướng cũ (agent tự xây, F000–F051) |
| `codebase-map.md` | File này |

---

## 5. `contracts/` — kiểu dữ liệu (17 file)

Mọi dữ liệu đi giữa các tầng đều là model Pydantic ở đây. Đổi một trường ở đây ảnh hưởng toàn hệ thống.

| File | Chứa |
|---|---|
| `common.py` | Nền: `Point3`, `BBox3`, `Stage`, `Severity`, `ErrorCode`, `Issue`, `ToolResult`, `RevisionRef`… |
| `project.py` | Project, upload IFC, kết quả đọc IFC: `Storey`, `Space`, `WallFace`, `CeilingZone`, `Opening`… |
| `questionnaire.py` | Bảng hỏi: `Question`, `SurveySection`, `Prefill`, `ModelInventory`… |
| `playbook.py` | Snapshot playbook: tham số, quy tắc phòng, quy tắc mạch, RCD, cao độ lắp, catalog (616 dòng) |
| `placement.py` | Stage devices: `PlacedDevice`, `PlacementPayload`, ứng viên ổ cắm, nội thất |
| `lighting.py` | `RoomLighting` — kết quả tính chiếu sáng một phòng |
| `panels.py` | Stage panels: `LoadDevice`, `Panel`, `Feeder`, `PanelDesignContext`, cây tủ… |
| `routing.py` | Stage routing: `Route`, `RouteSegment`, `RiserCandidate`, `ContainmentRun` |
| `sizing.py` | Stage sizing: `CableSpec`, `ProtectionSpec`, các kiểm tra sụt áp/ngắn mạch, `SizingPayload` |
| `sld.py` | Input/output vẽ SLD |
| `exports.py` | `ExportManifest` |
| `artifacts.py` | Báo cáo gộp layer, kiểm IFC |
| `editing.py` | Form sửa phần tử, lịch sử undo/redo |
| `reconcile.py` | Đối soát khi stage trước bị mở lại: `ChangeSet`, `ReconcileReport` |
| `pipeline.py` | Trạng thái pipeline |
| `proposals.py` | Đề xuất có thao tác: `ProposalCandidate`, `Proposal`, `ProposalDecision` (M42) |
| `review.py` | M47: danh sách tự rà mỗi giai đoạn, ghép kết quả engine với đánh giá của agent |
| `agent.py` | Tin nhắn, lượt, sự kiện, token của lõi agent (M44) |
| `events.py` | `PipelineEvent` (WebSocket + bảng `pipeline_events`) |

---

## 6. `engines/` — tính toán thuần (69 file)

Không đọc file, không gọi mạng. Nhận contract + playbook, trả contract. Đây là "bộ não kỹ thuật điện".

| Thư mục / file | Vai trò |
|---|---|
| `textmatch.py` | Khớp từ khóa playbook với tên phòng/phần tử IFC (bỏ dấu, theo từ) |
| `ceiling.py` | Vùng trần đặt được thiết bị, loại trừ thông tầng (M19) |
| **`devices/`** | Stage devices |
| ├ `slots.py` | Vị trí ứng viên trên tường, nhãn tường, khoảng cửa — nền cho mọi engine đặt thiết bị |
| ├ `appliance_plan.py` | Điều hòa, bình nóng lạnh, quạt hút theo quy tắc hình học |
| ├ `outdoor_plan.py` | Dàn nóng nối với dàn lạnh (M13) |
| ├ `supply_plan.py` | Ổ cắm / đầu chờ cấp cho từng thiết bị điện (M13) |
| ├ `outlet_plan.py` | Ổ cắm chung theo nội thất và quy tắc phòng |
| ├ `outlet_candidates.py` | Sinh ứng viên ổ cắm (docstring còn ghi "LLM chọn" — tàn dư hướng cũ) |
| ├ `switch_plan.py` | Công tắc theo cửa và chiều mở cửa (M15) |
| ├ `furniture.py` | Phân loại nội thất IFC |
| └ `names.py` | Đặt tên thiết bị tất định |
| **`lighting/`** | `lumen.py` tính số đèn theo quang thông; `groups.py` chia đèn thành nhóm công tắc (M14) |
| `terminals/points.py` | Điểm chờ (hộp nối) cho thiết bị |
| `load/` | `preliminary.py` phụ tải sơ bộ; `summary.py` tổng hợp tải cho tủ |
| `questionnaire/` | `prefill.py` điền sẵn bảng hỏi từ IFC; `survey.py` kiểm câu trả lời → yêu cầu tải |
| **`circuits/`** | Phân mạch: `split.py` chia mạch theo tầng (M20), `proposer.py` đề xuất mạch, `currents.py` dòng thiết kế, `phase_balance.py` cân pha, `rcd_groups.py` nhóm RCD, `common.py` tiện ích |
| **`topology/`** | `tree.py` dựng cây tủ từ số mạch (M20); `suggest.py` đề xuất cây cấp điện (bản cũ, vẫn được dùng làm tiện ích) |
| `location/panel_location.py` | Gợi ý/kiểm vị trí tủ trên mặt tường (708 dòng) |
| **`panels/`** (M20) | Chuỗi engine tủ: `main_panel.py` kiểm điểm kỹ sư đặt tủ tổng → `pool.py` gom thiết bị + giữ phần khóa → `assign.py` gán mạch vào tủ, đánh số → `locate.py` ước cỡ tủ, đặt tủ tầng → `plan.py` dựng cả phương án; `attach.py` gán thiết bị mới khi devices được duyệt lại |
| **`routing/`** | `graph.py` đồ thị tuyến trực giao (792 dòng), `risers.py` trục đứng, `router.py` đi tuyến feeder/mạch nhánh, `containment_paths.py` gán ống/máng |
| **`sizing/`** | `runner.py` vòng lặp chính; `installation.py` điều kiện lắp; `cable.py` chọn tiết diện + In; `protection.py` chọn CB; `voltage_drop.py` sụt áp; `short_circuit.py` ngắn mạch; `cabinet.py` RCCB, CB tổng, vỏ tủ; `containment.py` cỡ ống/máng; `network.py` cây phân phối; `explain.py` giải thích kết quả bằng phép tính thế số |
| **`validation/`** | Bộ kiểm từng stage: `placements.py`, `panels.py`, `routing.py`, `sizing.py` — sinh `Issue` chặn/không chặn duyệt |
| `proposals/` (M42) | `problems.py` tìm tuyến vòng, sụt áp gần giới hạn, tủ lệch tâm…; `plans.py` sinh phương án dời ổ cắm, tách mạch, dời tủ tầng |
| `reconcile/` | `fingerprint.py`, `changeset.py`, `merge.py` — đối soát khi stage trước đổi |

---

`dxf_engine/` (mặt bằng DXF → `BuildingDraft`, xem `docs/dxf-import-plan.md` §4) chỉ phụ thuộc `contracts/`, `ezdxf`, `shapely`.

## 7. `ifc_engine/` — đọc/ghi IFC (23 file)

| File | Vai trò |
|---|---|
| `reader.py` | `BuildingReader`: đọc tầng, phòng, tường, cửa từ IFC → contract (782 dòng) |
| `geometry.py` | Hình học thuần: diện tích đa giác, điểm trong đa giác, tiếp xúc tường |
| `ceiling.py` | Chia mặt bằng phòng theo trần / thông tầng / hở trời (M19) |
| `furniture.py` | Đọc nội thất, thiết bị vệ sinh |
| `inventory.py` | Kiểm kê phần tử để điền bảng hỏi |
| `floor_plan.py` | Mặt bằng 2D cho Workbench (670 dòng) |
| `plan_lines.py` | Nét chiếu nội thất trên mặt bằng 2D (M17) |
| `ids.py` | GlobalId tất định cho phần tử do hệ thống tạo |
| `layers.py` | Sinh layer IFC từ revision đã duyệt |
| `merger.py` | Gộp IFC kiến trúc + các layer → model làm việc / xuất |
| `export_model.py` | Đóng dấu `Pset_MVP_Design` trước khi xuất |
| `validator.py` | Kiểm model IFC |
| `writers/` | Ghi layer: `devices.py`, `panels.py`, `routing.py`; `common.py` khung chung; `shapes.py` ghi hình 3D |
| `shapes/` | Thư viện hình 3D thiết bị (M18): `catalog.py` chọn hình, `mesh.py` khối cơ bản, `pose.py` hướng/điểm neo, `cabinet.py` tủ và CB trong tủ |

---

## 8. `sld/`, `exports/`

| File | Vai trò |
|---|---|
| `sld/renderer.py` | Vẽ SLD dạng SVG: sơ bộ (sau panels) và hoàn chỉnh (sau sizing) |
| `exports/boq.py` | `boq.csv` — bảng khối lượng vật tư |
| `exports/cable_schedule.py` | `cable_schedule.csv` — bảng cáp |
| `exports/csv_format.py` | Định dạng CSV chung (UTF-8 BOM) |

---

## 9. `database/` — Supabase (15 file)

| File | Bảng / RPC | Vai trò |
|---|---|---|
| `supabase_client.py` | — | Tạo client từ `config/settings.py` |
| `project_store.py` | `projects`, `files`, `stage_states` | Tạo project, bản ghi file, snapshot trạng thái |
| `revision_store.py` | `design_revisions`, `stage_states` (RPC) | Lưu bản nháp, duyệt, mở lại — **trái tim của luồng duyệt** |
| `revision_rows.py` | — | Chuyển contract ↔ row |
| `context_store.py` | `design_contexts` (RPC `context_register`) | Ghim playbook cho mỗi lượt chạy |
| `playbook_store.py` | các bảng playbook tiếng Việt (`tham_so_thiet_ke`…) | `PlaybookRepository`: đọc playbook thành snapshot có phiên bản (964 dòng) |
| `questionnaire_store.py` | `questionnaire_revisions`, `project_custom_devices` | Bảng hỏi |
| `proposal_store.py` | `change_proposals` | Đề xuất do engine tìm và quyết định của kỹ sư |
| `conversation_store.py` | `agent_conversations`, `agent_messages`, `agent_runs`, `agent_steps` | Hội thoại, giữ chỗ một lượt mỗi project, vết (M45) |
| `event_store.py` | `pipeline_events`, `agent_turns` | Nhật ký sự kiện (`agent_turns` là tàn dư) |
| `artifact_store.py` | `artifacts` + Storage | Upload tất định (SLD, CSV, IFC) |
| `ifc_storage.py`, `storage_codec.py` | Storage | Đọc/ghi IFC, nén gzip |
| `errors.py` | — | `VersionConflict`, `StoreConflict` |
| `readiness.py` | — | Kiểm môi trường triển khai (chỉ đọc) |

---

## 10. `tools/` — lớp ghép (38 file)

`tools/registry.py` (`ToolRegistry`): khai báo tool có JSON schema, **từ chối tên đặc quyền** (`*_approve`, `*_apply`, `export_*`, `stage_reopen`). Sẽ là nguồn cho MCP server (M01).

| File | Vai trò |
|---|---|
| `common/pipeline_tools.py` | `pipeline_get_status` |
| `common/playbook_tools.py` | `playbook_get_parameters`, `playbook_query_catalog` |
| **phase0** | |
| `ifc_upload.py` | Kiểm và tải IFC kiến trúc lên |
| `ifc_inspect.py` | Tool đọc IFC (`ifc_get_building_summary`, `ifc_get_spaces`…) |
| `questionnaire_get_template.py` | Dựng bảng hỏi từ IFC + playbook |
| `questionnaire_submit.py` | Nộp bảng hỏi → ngữ cảnh tải |
| `questionnaire_get_load_context.py`, `questionnaire_create_custom_device.py` | Đọc ngữ cảnh tải; thêm thiết bị tự định nghĩa |
| **phase1** | |
| `engine_run.py` | **Một lượt chạy 4 engine** của stage devices (733 dòng) |
| `placement_drafts.py` | `PlacementService`: bản nháp thiết bị, khóa, sửa (**1 241 dòng — file lớn nhất**) |
| `device_form.py` | Form thêm/sửa thiết bị cho kỹ sư (977 dòng) |
| `placement_apply.py` | Áp bản đã duyệt vào IFC (chỉ hệ thống gọi) |
| `room_tools.py`, `lighting_tools.py`, `placement_context.py`, `playbook_tools.py` | Tool theo phòng / chiếu sáng / ngữ cảnh / playbook — phần lớn từ thời AI tự đặt thiết bị; vẫn được `engine_run` và `runtime.py` dùng |
| `device_shapes.py` | Kích thước, hướng, hình 3D thiết bị cho tab 3D |
| **phase2** | |
| `panel_context.py` | Dựng `PanelDesignContext` (thuần), `device_power()` |
| `panel_drafts.py` | `PanelDraftService`: bản nháp tủ/mạch (1 041 dòng) |
| `panel_location.py`, `circuits.py`, `load_summary.py` | Tool vị trí tủ, mạch, tổng tải (bọc engine) |
| `panel_sld.py` | Render SLD lên Storage |
| `panel_apply.py` | Áp tủ vào IFC (chỉ hệ thống) |
| `panel_shapes.py` | Hình tủ cho tab 3D |
| **phase3** | |
| `routing_graph.py`, `routing_tools.py`, `routing_drafts.py` | Dựng đồ thị từ IFC, tool đi tuyến, bản nháp routing |
| `sizing_tools.py`, `sizing_drafts.py` | Tool sizing (hiện chỉ test dùng `sizing_tools`), bản nháp sizing |
| `design_apply.py` | Áp tủ + tuyến sau sizing vào IFC (chỉ hệ thống) |
| `export_build.py` | Dựng hồ sơ xuất: IFC, SLD, CSV (chỉ hệ thống) |

---

## 11. `workflow/` — điều phối (10 file)

| File | Vai trò |
|---|---|
| `pipeline.py` | Định nghĩa stage, `TOOLSETS` (tool AI được dùng ở mỗi stage), bảng chuyển trạng thái, `check_transition()` |
| `orchestrator.py` | `Orchestrator`: `run_stage`, `cancel`, `modify_draft`, `restore_draft`, `finalize`, `recompute`, `undo_changes`, `reconcile`, `export`. Khóa theo project |
| `dry_run.py` | `DryRunner`: tính thử trên lớp tạm trong RAM và áp dụng đúng kết quả đã tính (M41) |
| `proposals.py` | `ProposalService`: tìm, hiện, đồng ý, giữ nguyên, chọn vị trí khác (M42) |
| `agent_locks.py` | `settle_agent_locks()`: chốt khóa sau khi AI sửa theo `basis` (M40) |
| `runtime.py` | Stage devices: `DevicesRunner`, `DevicesEditor`, `DevicesApplier` |
| `runtime_panels.py` | Stage panels: `PanelsRunner/Editor/Applier` |
| `runtime_routing.py` | Stage routing: chỉ có `RoutingEditor`, **chưa có runner** |
| `runtime_sizing.py` | Stage sizing: `SizingRunner/Editor/Applier` |
| `runtime_export.py` | `ProjectExporter` |
| `runtime_artifacts.py` | Render lại SLD bị lỗi |
| `draft_history.py` | Undo/redo trên lịch sử revision |
| `briefs.py` | Tóm tắt cho host AI khi `stage_start` — **chưa được code nào gọi**, chờ M02 |

---

## 12. `api/` — Workbench (26 file)

**Backend Python**

| File | Vai trò |
|---|---|
| `app.py` | `create_app()`: dựng FastAPI, ghép store/orchestrator/router. Điểm vào của `uvicorn` |
| `routes/project.py` | `POST/GET /projects`, `/readiness`, `POST /projects/{id}/export`, tải IFC |
| `routes/questionnaire.py` | `.../questionnaire/template`, `submit`, `custom-devices`, `load-context` |
| `routes/stages.py` | `.../stages/{stage}/run`, `main-panel`, `riser`, `cancel`, `draft`, `draft/operations|form|undo|redo`, `agree`, `reconcile`, `revisions` |
| `routes/proposals.py` | Tìm, xem đề xuất; đồng ý, giữ nguyên, chọn vị trí khác |
| `routes/chat.py` | Chat với agent: đọc, gửi, dừng, tiếp tục, nâng trần (M46) |
| `agent.py` | Dựng `AgentRunner` từ settings; `None` khi chưa có khóa |
| `routes/artifacts.py` | Liệt kê, tải, render lại artifact |
| `frontend.py` | Phục vụ trang tĩnh + endpoint chỉ đọc: `floor-plan`, `device-shapes`, `architecture-ifc`, hình học phòng |
| `websocket.py`, `events.py` | WebSocket tiến độ + `EventBus` |
| `errors.py` | Ánh xạ lỗi nghiệp vụ → mã HTTP |

**Frontend (`api/static/`, JavaScript thuần, không build)**

| File | Vai trò |
|---|---|
| `index.html`, `styles.css` | Khung trang 3 cột |
| `app.js` | Điều khiển chính: gọi API, nhận WebSocket, nút Chạy/Duyệt |
| `flow.js` | M39: nút Cập nhật, Đồng ý đi tiếp, danh sách thay đổi + hoàn tác, hộp thoại Duyệt cuối |
| `proposals.js` | M43: thẻ đề xuất (Đồng ý, Giữ nguyên, Chọn vị trí khác), vị trí cũ và mới trên mặt bằng |
| `chat.js` | M46: chat, tiến độ, dừng/tiếp tục, thay đổi xen giữa tin nhắn |
| `survey.js` | M46: trạng thái chung của phiếu và thẻ bảng hỏi, lưu nháp từng câu |
| `ui.js` | Logic thuần không chạm DOM (test được bằng node) |
| `plan.js` | Mặt bằng 2D: vẽ, zoom, kéo thả thiết bị, đặt tủ tổng (1 283 dòng) |
| `questionnaire.js` | Form bảng hỏi |
| `entity_form.js` | Form sửa phần tử dựng từ mô tả của backend |
| `layout.js` | Kéo đổi độ rộng cột |
| `viewer3d.js`, `viewer3d_logic.js` | Tab 3D, mặt cắt theo cao độ (M16) |
| `vendor/thatopen/` | Thư viện 3D đã build sẵn (không sửa tay) |

`frontend/viewer3d/` là **mã nguồn build** thư viện 3D (Node, `build.mjs`) ra `api/static/vendor/thatopen/`. Chỉ chạy lại khi đổi cách chuyển IFC → 3D.

---

## 13. `config/`, `plugin/`

| File | Vai trò |
|---|---|
| `config/settings.py` | `Settings` đọc `.env` (Supabase, workspace, token) |
| `config/logging.py` | Log JSON, che secret |
| `config/standards.py` | `StandardReference` — **không file nào import** (code chết) |
| `plugin/skills/electrical-design/SKILL.md` | Skill tổng: quy trình, cấm AI tự duyệt |
| `plugin/skills/design-{devices,panels,routing,sizing}/SKILL.md` | Skill từng stage |

---

## 14. `supabase/` — schema và dữ liệu playbook

- `config.toml`: cấu hình CLI. **Không chạy `supabase link`** (AGENTS.md §4.1).
- `migrations/` — 30 file, chỉ được **thêm**, không sửa. Nhóm theo nội dung:

| Nhóm | Migration |
|---|---|
| Playbook (quy chuẩn, tham số, catalog) | `20261111*_playbook_*`, `20261202000000–03`, `20261203000001`, `20261210*`, `20261211*`, `20261212*`, `20261213*`, `20261215*`, `20261216*`, `20261217*`, `20261218*`, `20261219*`, `20261220*`, `20261221*` |
| Project, file, revision, trạng thái stage | `20261114*_project_schema`, `20261201*_runtime_schema` |
| Bảng hỏi | `20261116*`, `20261208*` |
| Hướng cũ (agent, plan cũ) | `20261117*`, `20261124*`, `20261125*`, `20261203000000_drop_legacy_plan_tables`, `20261209*_agent_trace`, `20261202000004` |

- **Chỉ áp lên project test, chưa áp project chính:** `20261216…`, `20261219…`, `20261220…`, `20261221…` (file cuối còn chưa commit).

---

## 15. `scripts/`

| File | Vai trò |
|---|---|
| `check.sh` | Gộp: ruff lint + format, mypy, validate feature_list, unit test |
| `check-architecture.sh` → `check_architecture.py` | Quét import (AST), báo vi phạm ranh giới tầng và tên tool đặc quyền |
| `architecture-baseline.txt` | Vi phạm đã biết — **hiện rỗng** (tốt) |
| `validate_feature_list.py` | Kiểm cấu trúc và evidence của `feature_list.json` |
| `test-db.sh` | `reset/push/dry-run` migration lên **project test** (có guard) |
| `cleanup_test_cloud.py` | Dọn project `pytest-*` sót trên project test |

---

## 16. `tests/` (161 file)

| Thư mục | Nội dung | Chạy |
|---|---|---|
| `evals/` | M48, M64: tình huống tiếng Việt chấm agent. LLM giả trong unit; model thật chỉ khi được phép | `uv run python -m tests.evals`, xem `docs/agent-evals.md` |
| `unit/` (~120 file) | Engine (43 file), ifc_engine, tools, workflow, api, sld, exports, contracts. Khoảng 955 test | `uv run pytest tests/unit` — mức 1 |
| `integration/` | Theo tầng: api, database, phase0–3, playbook, exports, ifc_engine. Chạm Supabase project test | `--run-cloud` — mức 2. **3 test lỗi có từ trước M12** |
| `e2e/` | Chỉ còn `test_frontend_smoke.py`. E2E nhiều stage cũ đã xóa, chờ viết lại ở M03–M06 | mức 3 |
| `fakes/fake_supabase.py` | Supabase giả trong RAM cho unit/e2e |
| `support/` | `cloud_guard.py` (chặn chạm project chính), fixture playbook từng stage, helper API |
| `fixtures/` | IFC mẫu: `Ifc4_SampleHouse.ifc`, `ctr_tran_gia_hop_ky_thuat.ifc` |
| `acceptance/revit.md` | Kịch bản kiểm thủ công trên Revit |
| `conftest.py` | Cờ `--run-cloud`, marker `cloud`/`live` |

---

## 17. Những điểm bạn nên nắm để kiểm soát

Xếp theo mức quan trọng.

1. **Phần cốt lõi của sản phẩm chưa có.** `mcp_server/` không tồn tại, `pyproject.toml` chưa có gói `mcp`. Mọi thứ đang chạy là Workbench + engine. Sprint gần đây (M12–M20) đều là engine và giao diện, chen trước M01.
2. **Chưa feature nào đạt `pass`.** 9 feature đang `in_progress` cùng lúc — trái quy tắc "mỗi lần một feature" của chính `AGENTS.md`. Integration/e2e của M20 chưa chạy theo yêu cầu của bạn.
3. **Nhiều thay đổi chưa commit** (giao diện panels, `contracts/panels.py`, `panel_context.py`, migration công suất ổ cắm, test UI). Nên chốt lại thành commit trước khi làm tiếp.
4. **Migration lệch giữa hai project Supabase**: 4 migration gần nhất chỉ có trên project test. Chạy app trên project chính sẽ thiếu tham số → lỗi `PLAYBOOK_MISSING_DATA`.
5. **Tàn dư hướng "agent tự xây"** chưa dọn hết:
   - bảng `agent_runs`, `agent_steps`, `agent_stage_policies`, `agent_turns` (còn được `event_store.py` ghi `agent_turns`);
   - docstring "LLM chọn" (`engines/devices/outlet_candidates.py`), "shared by all LLM providers" (`tools/registry.py`);
   - các tool từ thời AI tự đặt thiết bị (`room_tools`, `lighting_tools`, `placement_context`, `phase1/playbook_tools`, `phase2/circuits`, `load_summary`, `panel_location`) vẫn được đăng ký dù toolset hiện không lộ ra phần lớn;
   - `data/runtime.sqlite3`, `dist/electrical_design_agent-0.1.0…whl`.
6. **Code không ai gọi**: `config/standards.py` (không import nào), `workflow/briefs.py` (chỉ test, chờ M02), `tools/phase3/sizing_tools.py` (chỉ test).
7. **Stage routing chưa có runner** — Workbench trả `409 no_runner`; luồng end-to-end từ IFC tới xuất hồ sơ hiện bị đứt ở đây.
8. **File quá lớn, khó review**: `placement_drafts.py` (1 241), `plan.js` (1 283), `panel_drafts.py` (1 041), `device_form.py` (977), `playbook_store.py` (964), `orchestrator.py` (838), `architecture.md` (3 563).
9. **Giá trị kỹ thuật giả định**: nhiều tham số playbook là giả định của agent (xem `docs/playbook-assumptions.md`), cần kỹ sư điện xác nhận trước khi dùng thật.
10. **Câu hỏi đang chờ bạn**: D1–D4 và ngưỡng Điểm quyết định 1 trong `docs/implementation-plan.md`; `sprint-contract.md` vẫn "chờ xác nhận".

### Cách tự kiểm tra nhanh mỗi khi AI sửa code

```sh
git status                              # AI đã đụng những file nào
bash scripts/check.sh                   # lint + type + unit
bash scripts/check-architecture.sh      # có phá ranh giới tầng không
git diff scripts/ tests/ evaluator-rubric.md   # AI có lén đổi luật kiểm tra không
```
