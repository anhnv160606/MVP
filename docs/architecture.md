# Kiến trúc phần mềm — MVP thiết kế hệ thống điện từ IFC kiến trúc (nhà phố 2–5 tầng)

> **Từ 2026-12-16 (nhánh `MCP_SERVER`):** [mcp-architecture.md](mcp-architecture.md) thắng tài liệu này về Agent, tool lộ ra ngoài, giao diện và cách chạy. Trong các mục còn lại, "Agent" nghĩa là **host AI** (Claude, ChatGPT) gọi tool qua MCP; `agent/` đã đổi thành `workflow/`. Mã `F0xx` là feature của hướng cũ, xem `git show fdeb9e8:feature_list.json`.
>
> **Trạng thái tài liệu:** Kiến trúc ĐÍCH của toàn bộ MVP (sau khi viết lại Phase 2 và bổ sung Phase 3).
> **Người đọc:** developer và coding Agent. Mọi chỗ ghi **PHẢI / KHÔNG ĐƯỢC** là ràng buộc bắt buộc; chỗ ghi **NÊN** là khuyến nghị.
> **Quan hệ với code hiện tại:** khi code khác tài liệu này, tài liệu này thắng. 
> **Giá trị kỹ thuật điện:** mọi ngưỡng số (sụt áp, hệ số, dự phòng…) là **dữ liệu playbook**, không hard-code. Các giá trị gợi ý trong tài liệu cần kỹ sư điện xác nhận trước khi đổi trạng thái sang "Đã phê duyệt".

## Mục lục

0. [Quy ước và thuật ngữ](#0-quy-ước-và-thuật-ngữ)
1. [Mục tiêu và phạm vi](#1-mục-tiêu-và-phạm-vi)
2. [Tổng quan kiến trúc](#2-tổng-quan-kiến-trúc)
3. [Pipeline và state machine](#3-pipeline-và-state-machine)
4. [Mô hình dữ liệu và lưu trữ Supabase](#4-mô-hình-dữ-liệu-và-lưu-trữ-supabase)
5. [Phiên bản, rollback và chạy lại một phần](#5-phiên-bản-rollback-và-chạy-lại-một-phần)
6. [Chiến lược IFC theo lớp](#6-chiến-lược-ifc-theo-lớp)
7. [Agent](#7-agent)
8. [Quy ước tool và contract dùng chung](#8-quy-ước-tool-và-contract-dùng-chung)
9. [Phase 0 — Khởi tạo dự án](#9-phase-0--khởi-tạo-dự-án)
10. [Phase 1 — Đặt thiết bị](#10-phase-1--đặt-thiết-bị)
11. [Phase 2 — Phân nhóm tải vào tủ và SLD sơ bộ](#11-phase-2--phân-nhóm-tải-vào-tủ-và-sld-sơ-bộ)
12. [Phase 3 — Đi tuyến, chọn cáp và thiết bị đóng cắt, xuất hồ sơ](#12-phase-3--đi-tuyến-chọn-cáp-và-thiết-bị-đóng-cắt-xuất-hồ-sơ)
13. [Quy tắc tính toán kỹ thuật](#13-quy-tắc-tính-toán-kỹ-thuật)
14. [Playbook trên Supabase](#14-playbook-trên-supabase)
15. [Đầu ra: IFC, SLD, bảng tính cáp, BOQ](#15-đầu-ra-ifc-sld-bảng-tính-cáp-boq)
16. [API local và frontend tối giản](#16-api-local-và-frontend-tối-giản)
17. [Lộ trình](#17-lộ-trình)
18. [Giả định và câu hỏi còn mở](#18-giả-định-và-câu-hỏi-còn-mở)

---

## 0. Quy ước và thuật ngữ

### 0.1 Thuật ngữ

| Ký hiệu / thuật ngữ | Nghĩa |
|---|---|
| **Stage** | Một giai đoạn có duyệt riêng: `questionnaire`, `devices`, `panels`, `routing`, `sizing`, `export`. Phase 0 = `questionnaire`; Phase 1 = `devices`; Phase 2 = `panels`; Phase 3 = `routing` + `sizing` + `export`. |
| **Draft / Revision** | Một phiên bản (version) của kết quả một stage. Mỗi lần lưu tạo version mới, không ghi đè. |
| **Approved revision** | Revision kỹ sư đã duyệt. Bất biến. |
| **Stale** | Stage có approved revision nhưng stage phía trước đã thay đổi, nên kết quả không còn đáng tin. |
| **Lock** | Đánh dấu một thuộc tính do kỹ sư chỉnh tay. Khi chạy lại một phần, hệ thống không được tự đổi thuộc tính bị khóa. |
| **Fingerprint** | SHA-256 của dữ liệu đầu vào mà một thực thể phụ thuộc. Dùng để biết thực thể nào bị ảnh hưởng. |
| **Layer IFC** | File IFC4 chỉ chứa phần tử của một stage, sinh ra từ approved revision. |
| **Working model** | File IFC gộp từ kiến trúc gốc và các layer đã duyệt tới stage trước đó; tool đọc hình học từ đây. |
| **Pb** | Công suất đặt (W). **Ptt** — công suất tính toán sau hệ số nhu cầu (W). |
| **Ib** | Dòng điện thiết kế của mạch (A). |
| **In** | Dòng định mức của thiết bị bảo vệ (A). |
| **Iz** | Khả năng mang dòng của cáp sau hiệu chỉnh (A). |
| **I2** | Dòng tác động chắc chắn của thiết bị bảo vệ (A); với MCB theo IEC 60898-1, I2 = 1,45·In. |
| **Icu / Icn** | Khả năng cắt ngắn mạch của CB (kA). |
| **Ik max / Ik min** | Dòng ngắn mạch lớn nhất (tại thanh cái) / nhỏ nhất (cuối tuyến) (kA). |
| **IΔn** | Dòng rò tác động định mức của RCD (mA). |
| **ΔU%** | Sụt áp phần trăm so với điện áp danh định. |
| **RCD group** | Nhóm mạch đi chung một RCCB (hoặc dùng RCBO riêng). Phase 2 tạo nhóm logic; Phase 3 chọn thiết bị. |
| **Feeder** | Đường cáp trục từ tủ cấp trên xuống tủ cấp dưới. |
| **Final circuit** | Mạch nhánh từ tủ tới thiết bị tiêu thụ. |
| **Containment** | Ống luồn dây (conduit) hoặc máng/thang cáp (tray, trunking). |
| **SLD** | Sơ đồ nguyên lý một sợi (single-line diagram). |
| **BOQ** | Bảng khối lượng vật tư. |

### 0.2 Quy ước kỹ thuật bắt buộc

1. **Đơn vị SI trong mọi contract.** Tên trường mang hậu tố đơn vị: `_m`, `_mm`, `_mm2`, `_w`, `_var`, `_va`, `_a`, `_ka`, `_ma`, `_v`, `_pct`, `_c` (°C), `_ohm`, `_ohm_per_km`. Tọa độ luôn là **mét trong hệ tọa độ thế giới của model** (sau khi áp IfcMapConversion/đơn vị file).
2. **Định danh:**
   - `space_id`, `storey_id`, `host_id`, `ifc_global_id`: **IFC GlobalId** (22 ký tự). Không dùng tên phòng hay STEP ID.
   - `device_id`, `panel_id`, `circuit_id`, `feeder_id`, `rcd_group_id`, `route_id`, `segment_id`, `containment_id`, `protective_device_id`, `cable_id`: định danh ổn định do backend sinh (UUID v4 dạng chuỗi), giữ nguyên qua mọi version.
   - GlobalId của phần tử IFC do hệ thống tạo là **tất định**: `ifcopenshell.guid.compress(uuid5(NAMESPACE, f"{project_id}:{entity_type}:{entity_id}"))`. Nhờ vậy xuất lại không đổi GlobalId.
3. **Thời gian:** UTC, ISO-8601.
4. **Hash:** SHA-256 hex của JSON chuẩn hóa (`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`), số thực làm tròn 6 chữ số thập phân trước khi băm.
5. **Pha:** `L1`, `L2`, `L3`. Nguồn 1 pha chỉ có `L1`.
6. **Ngôn ngữ:** code, tên bảng runtime, tên trường contract: tiếng Anh. Bảng playbook: tiếng Việt không dấu snake_case (giữ quy ước hiện có). Thông điệp hiển thị cho kỹ sư: tiếng Việt.
7. **Python 3.12**, Pydantic v2, FastAPI, ifcopenshell, networkx, supabase-py, Pillow (ảnh phòng cho model, M59). Quản lý môi trường bằng `uv`.

---

## 1. Mục tiêu và phạm vi

### 1.1 Mục tiêu

Từ **một file IFC4 kiến trúc** (xuất từ Revit) của nhà phố 2–5 tầng, hệ thống tạo ra:

1. **File IFC4 hoàn chỉnh** gồm kiến trúc gốc và hệ thống điện: thiết bị, tủ điện, thiết bị đóng cắt, cáp (`IfcCableSegment`), ống/máng (`IfcCableCarrierSegment`), phụ kiện, mạch (`IfcDistributionCircuit`). File **phải mở được trong Revit**.
2. **SLD** (SVG) sơ bộ ở Phase 2 và hoàn chỉnh ở Phase 3.
3. **Bảng tính cáp** (`cable_schedule.csv`).
4. **Bảng khối lượng** (`boq.csv`).

Agent (LLM) đề xuất. Engine rule-based tính toán. Kỹ sư duyệt từng stage. **LLM không bao giờ tự duyệt hoặc tự ghi IFC.**

### 1.2 Phạm vi MVP

| Trong phạm vi | Ngoài phạm vi |
|---|---|
| Nhà phố 2–5 tầng, nguồn hạ áp 1 pha hoặc 3 pha từ lưới | Công trình có trạm biến áp riêng, máy phát, ATS, điện mặt trời |
| Chiếu sáng, ổ cắm, tải chuyên dụng (điều hòa, nóng lạnh, bơm, bếp…) | Điện nhẹ (mạng, camera, chuông), chống sét, nối đất chi tiết |
| Đi tuyến 3D thật trên hình học IFC | Phối hợp va chạm với hệ MEP khác (nước, HVAC) |
| Chạy local, một người dùng | Đăng nhập, phân quyền, nhiều người dùng, deploy cloud |
| Frontend tối giản: tiến trình, SLD, duyệt/sửa; mặt bằng 2D theo tầng (xem + kéo thả vị trí thiết bị/tủ, điểm đi qua tuyến — quyết định người dùng 2026-12-07, §16.2); trình xem 3D chỉ xem, mặt cắt theo cao độ (quyết định người dùng 2026-12-17, §16.2) | Sửa thiết kế trong trình xem 3D, vẽ/sửa hình học kiến trúc trên giao diện |
| Xuất IFC4, SVG, CSV | Xuất bản vẽ 2D (DWG/PDF), dự toán giá |
| Đầu vào IFC4, hoặc mặt bằng DXF dựng thành IFC4 (quyết định người dùng 2026-12-26, `docs/dxf-import-plan.md`) | Đọc DWG, PDF, ảnh quét; vẽ tường trên Workbench |

### 1.3 Nguyên tắc kiến trúc

1. **Supabase là nguồn dữ liệu duy nhất** (Postgres + Storage). Không có SQLite, không có file Excel ở runtime. File cục bộ trong `workspace_dir` chỉ là cache, xóa đi phải tái tạo được.
2. **Dữ liệu thiết kế là JSON trong revision; IFC là sản phẩm phái sinh.** Layer IFC luôn sinh lại được từ approved revisions.
3. **Tách "đề xuất" và "tính toán".** Agent chỉ quyết định những bước có cột "Agent" trong quy trình; mọi con số kỹ thuật đến từ engine rule-based và playbook.
4. **Mọi revision bị ghim nguồn** (`SourceRefs`): model revision, questionnaire revision, playbook revision, upstream revisions. Duyệt chỉ hợp lệ khi nguồn còn khớp.
5. **Không ghi đè lịch sử.** Sửa = tạo version mới. Rollback = tạo draft mới từ một version cũ.
6. **Thiếu dữ liệu thì nói rõ, không đoán.** Tool trả `status="partial"` hoặc `"blocked"` kèm `missing_data`, không tự điền giá trị mặc định ngầm.

---

## 2. Tổng quan kiến trúc

### 2.1 Sơ đồ thành phần

Xem [mcp-architecture.md §2](mcp-architecture.md#2-thành-phần).

### 2.2 Trách nhiệm từng thành phần

| Thành phần | Trách nhiệm | Không được làm |
|---|---|---|
| `api/` | Nhận request, xác thực đầu vào, gọi orchestrator, phát sự kiện qua WebSocket, phục vụ frontend tĩnh. | Chứa logic nghiệp vụ, gọi engine trực tiếp (trừ endpoint chỉ đọc). |
| `workflow/orchestrator.py` | Giữ state của project, chuyển trạng thái, khóa theo project, chạy phần engine của stage, duyệt, áp dụng, rollback, đối soát (reconcile). | Gọi LLM trực tiếp, sinh số liệu kỹ thuật. |
| `workflow/briefs.py` | Tóm tắt dữ liệu đã ghim của stage cho host AI. | Chứa chỉ dẫn (đặt trong `plugin/skills/`), nhét toàn bộ hình học. |
| `tools/` | Hàm tool có schema Pydantic; mỏng, gọi engine và store. | Chứa thuật toán dài (đặt trong `engines/`). |
| `engines/` | Thuật toán thuần (pure), tất định, test được độc lập: tổng hợp tải, phân mạch, cân pha, vị trí tủ, đồ thị tuyến, tính cáp, sụt áp, ngắn mạch, đối soát thay đổi. | Truy cập Supabase hoặc LLM. Nhận dữ liệu qua tham số. |
| `ifc_engine/` | Đọc IFC, trích hình học, ghi layer IFC4, gộp layer, kiểm tra schema. | Quyết định thiết kế. |
| `sld/` | Render SVG từ payload `panels` hoặc `sizing`. | Tính toán. |
| `exports/` | Sinh CSV từ approved revisions. | Tính toán lại. |
| `database/` | Mọi truy cập Supabase (bảng, RPC, Storage). `PlaybookRepository` là cửa duy nhất đọc playbook. | Logic nghiệp vụ. |
| `mcp_server/` | Chuyển `ToolRegistry` thành tool MCP, ép phiên stage. | Chứa logic nghiệp vụ, lộ tool duyệt/áp dụng/xuất. |

### 2.3 Luồng một lượt chạy

Xem [mcp-architecture.md §3–§4](mcp-architecture.md#3-giao-diện-giữa-người-dùng-và-hệ-thống).

### 2.4 Cấu trúc repo

Xem [mcp-architecture.md §8](mcp-architecture.md#8-cấu-trúc-repo). Ranh giới import: `AGENTS.md` §3.

---

## 3. Pipeline và state machine

> **Đang đổi (M32–M38):** trạng thái, chuyển trạng thái, đối soát (§5.4), đề xuất (§5.5) và duyệt theo [agent-flow.md](agent-flow.md). Mỗi feature cập nhật mục tương ứng ở đây khi xong.

### 3.1 Các stage và phase

| Phase | Stage | Mục tiêu | Ai làm chính | Kết quả được duyệt | Layer IFC |
|---|---|---|---|---|---|
| 0 | `questionnaire` | Upload IFC, đọc công trình, bảng hỏi | Kỹ sư | Questionnaire revision | — |
| 1 | `devices` | Đặt thiết bị điện | Agent + rule | `PlacementPayload` | `layer_devices` |
| 2 | `panels` | Cây cấp điện, phân mạch, cân pha, nhóm RCD logic, vị trí tủ, SLD sơ bộ | Rule (kỹ sư đặt tủ tổng) | `PanelPlanPayload` | `layer_panels` (tủ với kích thước dự kiến) |
| 3a | `routing` | Đi tuyến trục và mạch nhánh 3D | Rule + Agent chọn trục | `RoutingPayload` | — (chưa có kích thước cáp/ống) |
| 3b | `sizing` | Chọn CB + cáp, sụt áp, ngắn mạch, RCD, tủ, ống/máng, SLD hoàn chỉnh | Rule (vòng lặp) + Agent giải thích | `SizingPayload` | `layer_routing` + `layer_panels` sinh lại với tủ thật |
| 3c | `export` | Gộp IFC, xuất CSV, SLD | System | `ExportManifest` | `export_ifc` |

### 3.2 Enum trạng thái

```python
# workflow/pipeline.py
from enum import StrEnum


class Stage(StrEnum):
    QUESTIONNAIRE = "questionnaire"
    DEVICES = "devices"
    PANELS = "panels"
    ROUTING = "routing"
    SIZING = "sizing"
    EXPORT = "export"


STAGE_ORDER: tuple[Stage, ...] = (
    Stage.QUESTIONNAIRE,
    Stage.DEVICES,
    Stage.PANELS,
    Stage.ROUTING,
    Stage.SIZING,
    Stage.EXPORT,
)


class StageStatus(StrEnum):
    NOT_STARTED = "not_started"
    RUNNING = "running"  # Agent hoặc engine đang chạy
    IN_REVIEW = "in_review"  # có bản nháp (nghĩa mới: docs/agent-flow.md §2.1)
    APPLYING = "applying"  # đang ghi layer IFC / artifact sau khi duyệt
    APPROVED = "approved"
    STALE = "stale"  # cần cập nhật: bản nháp ghim version cũ của stage trước; vẫn sửa được (M32)
    FAILED = "failed"  # lỗi hệ thống; xem last_error


class Phase(StrEnum):
    """Trạng thái tổng hợp hiển thị và kiểm tra transition (tương thích code cũ)."""

    IFC_LOADED = "IFC_LOADED"
    QUESTIONNAIRE = "QUESTIONNAIRE"
    PLACING_DEVICES = "PLACING_DEVICES"
    REVIEW_DEVICES = "REVIEW_DEVICES"
    APPLYING_DEVICES = "APPLYING_DEVICES"
    DEVICES_APPROVED = "DEVICES_APPROVED"
    PLACING_PANELS = "PLACING_PANELS"
    REVIEW_PANELS = "REVIEW_PANELS"
    APPLYING_PANELS = "APPLYING_PANELS"
    PANELS_APPROVED = "PANELS_APPROVED"
    ROUTING = "ROUTING"
    REVIEW_ROUTING = "REVIEW_ROUTING"
    ROUTING_APPROVED = "ROUTING_APPROVED"
    SIZING = "SIZING"
    REVIEW_SIZING = "REVIEW_SIZING"
    APPLYING_DESIGN = "APPLYING_DESIGN"
    DESIGN_APPROVED = "DESIGN_APPROVED"
    EXPORTING = "EXPORTING"
    EXPORTED = "EXPORTED"
```

`Phase` là **giá trị suy ra** từ `stage_states` (stage hoạt động sớm nhất chưa `approved`). Nguồn sự thật là `stage_states`. Hàm suy ra đặt trong `workflow/pipeline.py::derive_phase(stage_states) -> Phase`.

### 3.3 Sơ đồ chuyển trạng thái

```mermaid
stateDiagram-v2
    [*] --> IFC_LOADED: upload IFC4 hợp lệ
    IFC_LOADED --> QUESTIONNAIRE: mở bảng hỏi
    QUESTIONNAIRE --> PLACING_DEVICES: submit questionnaire + run devices

    PLACING_DEVICES --> REVIEW_DEVICES: Agent đã lưu draft
    REVIEW_DEVICES --> PLACING_DEVICES: feedback / chạy lại
    REVIEW_DEVICES --> APPLYING_DEVICES: kỹ sư duyệt
    APPLYING_DEVICES --> DEVICES_APPROVED: ghi layer_devices OK

    DEVICES_APPROVED --> PLACING_PANELS: run panels
    PLACING_PANELS --> REVIEW_PANELS: draft + SLD sơ bộ
    REVIEW_PANELS --> PLACING_PANELS: feedback
    REVIEW_PANELS --> APPLYING_PANELS: kỹ sư duyệt
    APPLYING_PANELS --> PANELS_APPROVED

    PANELS_APPROVED --> ROUTING: run routing
    ROUTING --> REVIEW_ROUTING: draft tuyến
    REVIEW_ROUTING --> ROUTING: feedback
    REVIEW_ROUTING --> ROUTING_APPROVED: kỹ sư duyệt (chỉ DB)

    ROUTING_APPROVED --> SIZING: engine tự chạy
    SIZING --> REVIEW_SIZING: draft sizing + SLD hoàn chỉnh
    REVIEW_SIZING --> SIZING: sửa / chạy lại
    REVIEW_SIZING --> APPLYING_DESIGN: kỹ sư duyệt
    APPLYING_DESIGN --> DESIGN_APPROVED: ghi layer_routing + layer_panels

    DESIGN_APPROVED --> EXPORTING: export
    EXPORTING --> EXPORTED

    note right of REVIEW_SIZING
        Agent có thể tạo change proposal
        (ví dụ sụt áp không giải được)
        → kỹ sư chấp nhận → reopen stage trước
    end note
```

**M38 (thay mục này):** không còn duyệt từng stage, `reopen` hay tự chạy sizing khi duyệt routing. Bản nháp nào cũng sửa được trực tiếp; các stage sau thành `stale`. Duyệt một lần ở cuối: `docs/agent-flow.md` §2.3, §3.4.

### 3.4 Bảng transition (Orchestrator PHẢI kiểm tra)

| Hành động | Điều kiện | Kết quả |
|---|---|---|
| `run_stage(S)` | **M32:** bảng hỏi đã nộp; mọi stage trước S có bản nháp và không bận (`questionnaire_missing`, `upstream_missing`, `upstream_busy`); S không `RUNNING`/`APPLYING` | S → `RUNNING` → `IN_REVIEW` nếu có draft hợp lệ, ngược lại về trạng thái cũ (`last_error` được ghi) |
| `modify_draft(S, ops)` | **M32:** S có bản nháp (`no_draft`), không `RUNNING`/`APPLYING`; `plan_id`/`version` khớp draft hiện tại | Version mới, S → `IN_REVIEW`; stage sau có bản nháp → `STALE` |
| `approve(S, plan_id, version)` | S ở `IN_REVIEW`; version là draft mới nhất; `validation.valid`; `validated_payload_hash == payload_hash`; `SourceRefs` còn khớp | S → `APPLYING` → `APPROVED`; nếu S = `routing` thì tự kích hoạt `run_stage(sizing)` |
| `reconcile(S)` | S ở `STALE`; stage trước S có bản nháp (M32: không đợi duyệt) | Tạo draft đối soát (chạy lại một phần), S → `IN_REVIEW` |
| `export()` | `sizing` ở `APPROVED` | `export` → `RUNNING` → `APPROVED` |

Quy tắc chung:

- **`STALE` là trạng thái suy ra (M32):** `Orchestrator._refresh_sources()` chạy ở mỗi lần đổi trạng thái, so version ghim trong `source_refs.upstream`, `model_revision`, `questionnaire_revision` của từng bản nháp với hiện tại (`workflow/pipeline.py::source_status()`), rồi đặt hoặc bỏ `STALE`. Stage trước cần cập nhật thì stage sau cũng cần cập nhật (`stale_reason.indirect`). Revision cũ không ghi đủ nguồn thì giữ nguyên trạng thái.
- **Hình học kiến trúc (M34):** panels, routing và export đọc qua `ArchitectureCache.reader()`, khóa (`model_revision`, `playbook_revision`), nên đổi devices hoặc panels không mở lại IFC. File `*.geometry-v<n>-*.json` nằm cạnh IFC đã tải trong `workspace_dir`, xóa hoặc hỏng thì tự tạo lại; đổi cách đọc hình học thì tăng `CACHE_VERSION`. `GET /projects/{id}/floor-plan` làm nóng cache ở tiến trình con với IFC lớn.
- **Bộ bản nháp (M33):** `bundle_status()` (`workflow/pipeline.py`) so version ghim của bốn stage và `playbook_revision` của lượt engine gần nhất (`RevisionStore.engine_playbook()`), trả `consistent`, `blockers` (`no_draft`, `busy`, `needs_update`, `validation_invalid`), `can_finalize`. `GET /projects/{id}` có `bundle`, `current_stage`, `agreed_version`. `POST /projects/{id}/stages/{stage}/agree {version}` ghi mốc đi tiếp.
- **Stage sau đọc bản nháp hiện tại** của stage trước (`current_rows()`, `current_devices()`), một lần đầu lượt, rồi ghim. Duyệt từng stage và `export` theo bảng trên còn giữ tới M38.
- **Một lock bất đồng bộ cho mỗi project** (`asyncio.Lock`) trong process. Mọi ghi `project_state` dùng **optimistic concurrency** (`state_revision`), sai thì trả `409 VERSION_CONFLICT`.
- **Ghi trạng thái `APPLYING` trước tác dụng phụ** (ghi IFC/Storage). Các bước apply phải **idempotent**: chạy lại sau khi crash cho cùng kết quả (GlobalId tất định, object path tất định).
- Huỷ (cancel) giữa chừng: draft đã lưu vẫn giữ; state trở về `IN_REVIEW` nếu có draft, ngược lại về trạng thái trước `RUNNING`.
- Bảng transition hiện thực dạng dữ liệu trong `workflow/pipeline.py::TRANSITIONS` + `check_transition()`; vi phạm → `TransitionError` (mã `INVALID_TRANSITION`, hoặc `VERSION_CONFLICT` khi `plan_id`/`version` không phải draft hiện tại).
- Khởi động lại giữa `RUNNING` (`Orchestrator.recover()`): trạng thái trước không được lưu nên suy ra: có draft mới hơn bản duyệt → `IN_REVIEW`; có `stale_reason` → `STALE`; có approved → `APPROVED`; còn lại → `NOT_STARTED`; `last_error = {code: INTERRUPTED}`.
- Lượt chạy không lưu draft: stage về trạng thái cũ, `last_error = {code: NO_DRAFT_SAVED}`.

---

## 4. Mô hình dữ liệu và lưu trữ Supabase

### 4.1 Tổng quan bảng runtime

Mọi bảng runtime nằm trong schema `public`, bật RLS, chỉ cấp quyền cho `service_role` (backend). Ghi nhiều bảng cùng lúc **phải** qua RPC (transaction trong Postgres).

```mermaid
erDiagram
    projects ||--o{ project_files : has
    projects ||--|| project_state : has
    projects ||--o{ stage_states : has
    projects ||--o{ stage_sessions : has
    projects ||--o{ questionnaire_revisions : has
    projects ||--o| questionnaire_drafts : has
    projects ||--o{ project_custom_devices : has
    projects ||--o{ design_contexts : pins
    projects ||--o{ design_revisions : has
    projects ||--o{ design_change_sets : has
    design_revisions ||--o{ artifacts : produces
    projects ||--o{ change_proposals : has
    projects ||--o{ pipeline_events : logs
    projects ||--o{ agent_turns : logs
    projects ||--o{ agent_conversations : has
    agent_conversations ||--o{ agent_messages : has
    projects ||--o{ agent_runs : traces
    agent_runs ||--o{ agent_steps : has
    project_files ||--o{ artifacts : stores
```

### 4.2 Định nghĩa bảng

```sql
-- Giữ nguyên (đã có)
projects(id uuid pk, name text, created_at timestamptz)
  -- cột phase cũ: bỏ, thay bằng project_state.phase

project_files(
  id uuid pk, project_id uuid fk, file_kind text, original_name text,
  bucket text, object_path text unique, size_bytes bigint, sha256 text,
  ifc_schema text null, content_type text, status text, created_at timestamptz)
  -- file_kind mở rộng: 'architecture' | 'layer_devices' | 'layer_panels'
  --   | 'layer_routing' | 'working_model' | 'export_ifc'
  --   | 'sld_svg' | 'cable_schedule_csv' | 'boq_csv' | 'playbook_snapshot'

-- Mới: thay SQLite runtime_projects
project_state(
  project_id uuid pk fk,
  state_revision bigint not null,          -- optimistic lock
  phase text not null,                     -- Phase suy ra, lưu để truy vấn nhanh
  architecture_file_id uuid not null,
  model_revision text not null,            -- hash hình học kiến trúc (SpatialIndex.revision)
  questionnaire_revision bigint null,
  supply_profile_id text null,             -- ma_nguon trong playbook (từ questionnaire)
  last_error jsonb null,
  updated_at timestamptz)

stage_states(
  project_id uuid, stage text, status text,
  draft_plan_id uuid null, draft_version bigint null,
  approved_plan_id uuid null, approved_version bigint null,
  stale_reason jsonb null,                 -- {changed_stage, changeset_id}
  updated_at timestamptz,
  primary key (project_id, stage))

-- M02: phiên stage do host điều khiển (docs/mcp-architecture.md §4); ghi chỉ qua RPC
stage_sessions(
  id uuid pk, project_id uuid, stage text,  -- devices | panels | routing | sizing
  run_id uuid, playbook_revision text null, reconcile boolean, feedback text,
  previous_status text,                     -- trạng thái stage trước khi mở phiên
  baseline_draft_version bigint null,       -- draft_version trước khi engine chạy
  opened_at timestamptz, closed_at timestamptz null)
  -- unique (project_id, stage) where closed_at is null: một phiên mở mỗi stage

-- M37: danh sách thay đổi mỗi đợt ghi (docs/agent-flow.md §5.2); chỉ thêm, ghi chỉ qua design_save_batch
design_change_sets(
  id uuid pk, seq bigint identity, project_id uuid,
  actor text,                               -- engineer | agent | system
  basis text,                               -- own_initiative | engineer_request | proposal | recompute
  request_message_id text null,
  versions jsonb,                           -- {stage: {before, after}}
  changes jsonb,                            -- [DesignChange] (contracts/changes.py)
  undo_of uuid null, created_at timestamptz)
  -- unique (undo_of): mỗi đợt chỉ hoàn tác được một lần

-- M45: chat với agent (docs/agent-flow.md §6.4); ghi chỉ qua RPC
agent_conversations(
  id uuid pk, project_id uuid, status text, -- idle | running | interrupted
  run_id uuid null, lease_until timestamptz null, cancel_requested boolean,
  used_tokens bigint, token_limit bigint, next_seq int,
  last_outcome jsonb null, last_finished_at timestamptz null, created_at timestamptz)
  -- mỗi project tối đa một hội thoại đang chạy
agent_messages(conversation_id uuid, seq int, project_id uuid, run_id uuid, content jsonb, created_at,
  primary key (conversation_id, seq))       -- content: ChatMessage (contracts/agent.py); chỉ thêm
-- agent_runs, agent_steps: vết từng lượt; agent_runs có thêm conversation_id

-- Đổi tên từ phase1_*; project_id đổi sang uuid + FK
questionnaire_revisions(project_id uuid, revision bigint, snapshot jsonb, created_at, pk(project_id, revision))
project_custom_devices(project_id uuid, request_id text, load_class_id text, payload jsonb, item jsonb, pk(project_id, request_id))

-- M04: nháp bảng hỏi do host AI điền qua chat (docs/mcp-architecture.md §5); ghi chỉ qua RPC
-- questionnaire_draft_save; kỹ sư nộp bằng questionnaire_save như cũ
questionnaire_drafts(
  project_id uuid pk, version bigint,       -- tăng mỗi lần lưu (expected_version, VERSION_CONFLICT)
  base_revision bigint,                     -- revision đã nộp lúc lưu; khác revision hiện tại → nháp cũ
  model_revision text,
  answers jsonb,                            -- [{question_id, scope_id, value, source: "agent" | "engineer" (M46), updated_at}]
  updated_at timestamptz)

-- Gộp panel_design_contexts; dùng cho mọi stage
design_contexts(
  project_id uuid, stage text, context_id text, snapshot jsonb,
  source_refs jsonb, is_current boolean, created_at,
  primary key (project_id, stage, context_id))

-- Gộp phien_ban_phuong_an_bo_tri + phien_ban_phuong_an_tu_dien
design_revisions(
  id uuid pk,
  project_id uuid fk, stage text,
  plan_id uuid, version bigint,
  parent_version bigint null,              -- version trước trong cùng plan
  restored_from jsonb null,                -- {plan_id, version} khi rollback về bản cũ
  request_id text,                         -- idempotency key
  payload jsonb, payload_hash text,
  schema_version int,
  source_refs jsonb,
  validation jsonb,                        -- ValidationReport
  diff jsonb,                              -- RevisionDiff so với parent
  design_reasons jsonb,
  created_by text,                         -- 'agent' | 'engineer' | 'system'
  review_status text,                      -- 'draft' | 'pending_review' | 'approved' | 'rejected' | 'superseded'
  reviewed_by text null, reviewed_at timestamptz null,
  applied_at timestamptz null,
  created_at timestamptz,
  unique (project_id, stage, plan_id, version),
  unique (project_id, stage, request_id),
  check (review_status <> 'approved' or (validation->>'valid')::boolean
         and validation->>'validated_payload_hash' = payload_hash))

artifacts(
  id uuid pk, project_id uuid, stage text, plan_id uuid, version bigint,
  kind text,                               -- 'sld_preliminary' | 'sld_final' | 'cable_schedule' | 'boq' | 'ifc_layer' | 'ifc_export'
  file_id uuid null fk project_files,
  status text,                             -- 'pending' | 'ready' | 'failed'
  content_hash text null, error jsonb null, created_at)

change_proposals(
  id uuid pk, project_id uuid, created_by text,    -- 'agent' | 'engineer'
  source_stage text, target_stage text,
  reason text, evidence jsonb, suggested_actions jsonb,
  candidate jsonb null, situation_hash text null,  -- M42: phương án và kết quả tính thử, không sửa được
  explanation text null, replaced_by uuid null,
  status text,                             -- found | pending | accepted | kept | replaced | outdated; dữ liệu cũ: rejected | note
  decided_at timestamptz null,
  consumed_run_id uuid null, consumed_at timestamptz null,  -- F019: lượt chạy đã dùng feedback
  created_at)

pipeline_events(project_id uuid, run_id uuid, seq bigint, type text, payload jsonb, created_at,
  primary key (project_id, run_id, seq))

agent_turns(id bigint identity pk, project_id uuid, stage text, role text, content text, created_at)
```

### 4.3 RPC bắt buộc

| RPC | Việc làm (trong một transaction) |
|---|---|
| `project_state_save(p_project_id, p_expected_revision, p_patch)` | Cập nhật `project_state` nếu `state_revision` khớp; trả state mới hoặc `{conflict}`. |
| `design_save_revision(p_project_id, p_stage, p_row, p_expected_version)` | Kiểm tra version kế tiếp, idempotent theo `request_id` (cùng `request_id` + cùng hash → trả lại bản cũ; khác hash → conflict), chèn revision, đánh dấu revision `pending_review` trước đó là `superseded`, cập nhật `stage_states.draft_*`. |
| `design_save_batch(p_project_id, p_base, p_items, p_change_set)` | **M37** (migration `20261228000000_design_change_sets.sql`). Lưu nhiều revision (gọi `design_save_revision` theo thứ tự) và một dòng `design_change_sets` trong một transaction; một phần tử bị từ chối thì bỏ cả đợt. M40 (`20261230000000_change_request_quote.sql`) thêm `request_quote`; M42 (`20261231000000_design_proposals.sql`) thêm `proposal_id`: đánh dấu đề xuất `accepted` cùng transaction, thẻ không còn chờ → `INVALID_TRANSITION`. `p_base` (version mỗi stage, model, bảng hỏi) đã đổi → `VERSION_CONFLICT` (`source_changed`). Tính lại hoặc hoàn tác khi stage đang chạy → `INVALID_TRANSITION` (`stage_busy`). Gọi lại cùng `id` → trả đợt đã lưu. |
| `stage_advance(p_project_id, p_stage, p_version, p_current_stage)` | **M33** (migration `20261227000000_agreed_version.sql`). "Đồng ý, đi tiếp": `p_version` phải là `draft_version` hiện tại (`VERSION_CONFLICT`), ghi `stage_states.agreed_version` và `project_state.current_stage`. `p_version` null: chỉ đổi `current_stage`. Không đổi `status`, không khóa gì. |
| `design_finalize(p_project_id, p_bundle, p_reviewer, p_request_id, p_acknowledged)` | **M38** (migration `20261229000000_design_approvals.sql`). Duyệt cuối: kiểm bộ bốn version theo `docs/agent-flow.md` §3.4, chèn `design_approvals` (`applying`), bốn stage → `applying`. Cùng bộ đang ghi dở hoặc đã ghi xong → `existing`. |
| `design_finalize_done(p_project_id, p_approval_id, p_files, p_error)` | **M38**. Ghi artifact, bốn revision và stage → `approved`, `approved_version`, dòng duyệt → `applied`. Có `p_error`: dòng duyệt → `failed`, stage trở lại bản nháp, bộ đã duyệt trước đó giữ nguyên. |
| `design_approve_revision`, `stage_mark_applied`, `stage_reopen` | Bỏ từ M38: hàm còn trong DB nhưng `service_role` không còn quyền gọi. |
| `agent_turn_begin`, `agent_turn_touch`, `agent_turn_append`, `agent_turn_end`, `agent_turn_cancel`, `agent_set_limit` | **M45** (migration `20270101000000_agent_conversations.sql`). Giữ chỗ một lượt mỗi project có hạn, ghi tin nhắn và token, kết thúc, xin dừng, đổi trần. Đang có lượt khác → `AGENT_BUSY`; lượt đã mất giữ chỗ → `AGENT_TURN_LOST`. |
| `context_register(p_project_id, p_stage, p_context)` | Ghim context mới, bỏ `is_current` của context cũ. |
| `artifact_set(p_project_id, p_artifact)` | Tạo (không có `id`) hoặc cập nhật trạng thái artifact. |
| `questionnaire_save(p_project_id uuid, p_expected_revision, p_submission, p_context)` | Lưu questionnaire revision (thay `phase1_save_questionnaire`; hàm cũ còn là shim gọi sang, xóa ở F010). |
| `stage_session_open(p_project_id, p_stage, p_run_id, p_playbook_revision, p_reconcile, p_feedback, p_expected_status)` | M02. Đã có phiên mở → trả phiên đó (`existing`). Ngược lại: status phải bằng `p_expected_status` (`VERSION_CONFLICT`), chèn phiên với `previous_status`, `baseline_draft_version` hiện tại, đổi stage sang `running`. |
| `stage_session_close(p_session_id, p_action)` | M02. `submit`: `draft_version > baseline` → `in_review`, không → `previous_status`; `cancel` → `previous_status`. Ghi `closed_at`. Phiên đã đóng hoặc stage không `running` → `INVALID_TRANSITION`. |

Chi tiết hiện thực (migration `20261201000000_runtime_schema.sql`, F001):

- Mọi RPC `security definer`, `set search_path = ''`, khóa `pg_advisory_xact_lock` theo project; chỉ `service_role` được `execute`. Kết quả: `{status, row, ...}` hoặc `{conflict: {code, reason, ...}}` với mã §8.5.
- `project_state_save` với `p_expected_revision = 0` và chưa có dòng → **tạo** `project_state` (revision 1) cùng 6 dòng `stage_states` (`not_started`).
- `design_save_revision`: `p_expected_version` = version mới nhất mà caller biết (`null`/0 khi chưa có). Một plan cho mỗi stage: unique `(project_id, stage, version)`.
- `design_approvals` (M38): `service_role` chỉ đọc; tối đa một dòng `applying` mỗi project; unique `(project_id, request_id)`.
- Quyền `service_role`: chỉ `select` trên bảng ghi qua RPC; `update(status, stale_reason)` trên `stage_states` (đổi trạng thái có điều kiện `status in (...)`); `insert` trên `pipeline_events`, `agent_turns`; `insert/update` trên `change_proposals`. **Không** có `DELETE`.
- Trigger `design_revisions_guard`: nội dung revision bất biến; `approved`/`rejected`/`superseded` không đổi `review_status`. Trigger `change_proposals_guard`: trạng thái chỉ đi xuôi (`found` → `pending` → quyết định), `candidate` không sửa được.
- `artifacts`: unique `(project_id, stage, plan_id, version, kind, file_id)` khi có `file_id` (để `design_finalize_done` idempotent).
- `project_files`: thêm cột `content_type`; `ifc_schema` cho phép null; `file_kind` giữ thêm `'electrical'` cho IFC Phase 1 cũ (TODO F011).

### 4.4 Storage

| Bucket | Đường dẫn | Nội dung |
|---|---|---|
| `ifc-files` | `{project_id}/architecture/{file_id}.ifc` | IFC kiến trúc gốc (bất biến) |
| `ifc-files` | `{project_id}/layers/{stage}/{plan_id}-v{version}.ifc` | Layer IFC |
| `ifc-files` | `{project_id}/exports/{export_id}/model.ifc` | IFC cuối |
| `artifacts` | `{project_id}/{stage}/{plan_id}-v{version}/sld/{panel_id}.svg` | SLD |
| `artifacts` | `{project_id}/exports/{export_id}/cable_schedule.csv`, `boq.csv` | CSV |
| `playbook-snapshots` | `{playbook_revision}.json` | Snapshot playbook đã ghim (dùng chung mọi project) |

Bucket đều private. Đường dẫn tất định để apply idempotent (`upsert=false`; nếu object đã tồn tại với cùng SHA-256 thì coi là thành công).

**Nén object IFC** (quyết định người dùng 2026-12-04, để dùng gói Supabase Free giới hạn 50 MB/object): mọi object trong `ifc-files` được ghi dạng gzip (`mtime=0`, byte tất định) qua `database/storage_codec.py` (`encode_object`/`decode_object`), **giữ nguyên đường dẫn `.ifc`** ở bảng trên. Chỉ tầng `database/` (`ArtifactStore.upload/download`, `ifc_storage.upload_ifc/download_ifc`) biết về nén; tầng khác luôn nhận nội dung gốc. `project_files.sha256`, `size_bytes`, `model_revision` và so sánh SHA-256 khi upload lại đều tính trên nội dung gốc. Đọc: object có magic gzip (`1f 8b`) thì giải nén, không thì trả nguyên (object cũ chưa nén vẫn đọc được). IFC ~4 lần nhỏ hơn khi nén → file gốc tới ~190 MB vừa giới hạn. Bucket `artifacts`, `playbook-snapshots` không nén.

### 4.5 Cache cục bộ

`settings.workspace_dir/{project_id}/` chứa bản tải về của IFC kiến trúc, working model và các layer, đặt tên theo `file_id`. Cache được kiểm tra bằng SHA-256 trong `project_files`. **Không có dữ liệu nào chỉ tồn tại ở cache.**

---

## 5. Phiên bản, rollback và chạy lại một phần

### 5.1 Mô hình phiên bản

- Mỗi stage có **một dòng plan** (`plan_id`) cho mỗi project trong MVP. Version tăng dần 1, 2, 3…
- Mỗi lần Agent lưu, kỹ sư sửa, hoặc hệ thống đối soát đều tạo **version mới** với `diff` so với version trước.
- Duyệt chỉ áp dụng cho **draft mới nhất**. Các draft cũ chưa duyệt chuyển `superseded`.
- Approved revisions **bất biến**. Lịch sử đầy đủ xem qua `GET /projects/{id}/stages/{stage}/revisions`.
- **Khôi phục bản cũ**: hoàn tác tạo version mới mang payload của version nguồn, ghi `restored_from`. Không xóa gì.

### 5.2 Metadata thực thể (dùng chung mọi payload)

Mọi thực thể thiết kế (device, panel, circuit, feeder, rcd group, route, containment, sizing) có trường `meta`:

```python
class EntityMeta(Contract):
    origin: Literal["rule", "agent", "engineer", "reconcile"]
    locked_fields: list[
        str
    ] = []  # đường dẫn trường, ví dụ "location", "device_ids", "cable.phase_mm2"
    inputs_fingerprint: str  # SHA-256 của DependencyInputs (§5.3)
    updated_in_version: int
    notes: list[str] = []
```

- Khi kỹ sư sửa một trường qua `*_modify_draft`, backend **tự thêm** đường dẫn trường đó vào `locked_fields` và đặt `origin="engineer"`.
- Kỹ sư có thể mở khóa bằng thao tác `unlock`.
- Agent **không được** sửa trường kỹ sư đã khóa: tool trả lỗi `LOCK_CONFLICT`.
- **M25 (quyết định người dùng 2026-12-23):** Agent sửa được mọi phần tử như kỹ sư. Trường Agent sửa cũng tự khóa, và được ghi thêm vào `EntityMeta.agent_locked_fields` (tập con của `locked_fields`), nên engine giữ khi chạy lại còn Agent vẫn sửa tiếp được. Khóa của kỹ sư = `locked_fields` trừ `agent_locked_fields`. Agent chỉ `unlock` khóa của mình. Quy tắc nằm ở `contracts/locks.py`; chi tiết ở [mcp-architecture.md](mcp-architecture.md) §5, "Cài đặt M25".
- **M40:** Agent tự chỉnh thì không khóa; sửa theo yêu cầu của kỹ sư thì thành khóa của kỹ sư. Quy tắc và ngoại lệ ở [agent-flow.md](agent-flow.md) §5.3.

### 5.3 Đồ thị phụ thuộc và fingerprint

Mỗi loại thực thể khai báo một hàm `dependency_inputs(entity, upstream) -> dict`. Fingerprint = hash của dict đó. Bảng phụ thuộc chuẩn:

| Thực thể (stage) | Đầu vào phụ thuộc |
|---|---|
| `PlacedDevice` (devices) | questionnaire requirement liên quan, `model_revision` của phòng chứa |
| `Circuit` (panels) | tập `device_ids`; với từng device: `load_class_id`, `terminal_class_id`, `p_w`, `power_factor`, `phases_required`, `space_id`, `storey_id` |
| `Feeder` (panels) | `p_demand_w`, `phases` của **mọi** circuit phía dưới: tủ con và các tủ sau nó (M35) |
| `RcdGroup` (panels) | `circuit_ids`, `kind` + `space_type` của các circuit |
| `Panel.location` (panels) | tâm tải của các circuit được tủ phục vụ (làm tròn 0,1 m), `model_revision`, `envelope_m` |
| `Route` mạch nhánh (routing) | nút của tủ, tập device (vị trí làm tròn 1 mm, `host_id`, `space_id`, công tắc điều khiển đèn nào trong mạch), dự phòng chiều dài, `routing_base_revision` (M36) |
| `Route` feeder (routing) | nút hai tủ, `riser_id`, dự phòng chiều dài, `routing_base_revision` (M36) |
| `ContainmentRun` (routing) | tập `(route_id, segment_id)` đi qua |
| `CircuitSizing` (sizing) | `route.length_total_m`, `installation`, `ib_a`, `phases`, sizing của feeder phía trên (tổng trở), `supply_profile`, `playbook_revision` |
| `RcdSelection` (sizing) | `In` của các circuit trong nhóm, yêu cầu IΔn/loại |
| `PanelSelection` (sizing) | danh sách thiết bị trong tủ (module), Ik max thanh cái |
| `ContainmentSizing` (sizing) | đường kính ngoài các cáp đi qua |

`routing_graph_revision` = hash của hình học dùng để dựng đồ thị (kiến trúc + layer devices + layer panels), trục đứng, đường lưới của tuyến giữ lại (M36) và các tham số routing trong playbook. `routing_base_revision` chỉ gồm kiến trúc và tham số, quy tắc routing: dời một thiết bị không làm đổi fingerprint của tuyến khác. Tên và công suất không vào fingerprint tuyến.

### 5.4 Luồng rollback và chạy lại một phần

```mermaid
sequenceDiagram
    participant K as Kỹ sư / Agent
    participant OR as Orchestrator
    participant RC as Reconcile
    participant EN as Engines
    participant SB as Supabase

    K->>OR: sửa devices (hoặc accept change_proposal rồi chạy lại)
    OR->>SB: design_save_batch → devices có bản nháp mới; panels/routing/sizing STALE
    K->>OR: sửa thiết bị, approve(devices)
    OR->>SB: devices APPROVED (version mới)
    OR->>RC: reconcile(panels)
    RC->>RC: ChangeSet(devices: old_approved → new_approved)
    RC->>EN: tính lại fingerprint mọi circuit/feeder/panel
    RC->>RC: phân loại: unchanged / affected / locked_conflict / new_unassigned
    RC->>EN: tính lại phần affected bằng rule
    alt có device mới chưa gán mạch
        RC->>OR: gọi Agent với context giới hạn (chỉ device mới)
    end
    RC->>SB: lưu draft panels (origin=reconcile) + diff + issues
    OR-->>K: panels IN_REVIEW (đánh dấu phần thay đổi)
    Note over K,OR: Kỹ sư duyệt panels → reconcile(routing) → … lần lượt tới sizing
```

**Thuật toán đối soát `reconcile(stage)`** (`engines/reconcile/merge.py`):

1. Lấy `prev` = approved revision gần nhất của stage (đang `STALE`), `upstream` = approved revisions mới của các stage trước.
2. Tính `ChangeSet` của stage ngay trước: `added`, `removed`, `modified` (theo id, kèm danh sách trường).
3. Với mỗi thực thể `e` trong `prev`:
   - Tính `fp_new = fingerprint(dependency_inputs(e, upstream))`.
   - `fp_new == e.meta.inputs_fingerprint` → **giữ nguyên** (copy).
   - Khác và `e.meta.locked_fields` rỗng → **tính lại** bằng engine của stage, `origin="reconcile"`.
   - Khác và có trường bị khóa → **giữ trường khóa**, tính lại phần còn lại; nếu kết quả vi phạm ràng buộc (ví dụ mạch khóa chứa device đã bị xóa) → issue `LOCK_CONFLICT` mức `error`, kỹ sư phải xử lý trước khi duyệt.
4. Thực thể upstream mới không có chỗ trong `prev` (ví dụ device mới) → gom vào `unassigned`. Stage `panels`: gọi Agent với toolset giới hạn để gán vào mạch; stage khác: rule xử lý.
5. Thực thể tham chiếu tới id đã bị xóa → xóa, ghi vào `diff.removed` kèm lý do.
6. **Lan truyền điện học (chỉ stage `sizing`):** nếu sizing của một feeder thay đổi, mọi mạch phía sau tủ đó phải **kiểm tra lại** sụt áp và ngắn mạch (không tự đổi tiết diện nếu đạt).
7. Lưu draft mới, chạy validation của stage, chuyển `IN_REVIEW`. Frontend tô màu thực thể `affected`, `new`, `removed`, `lock_conflict`.

**Theo stage (M35, M36, `docs/agent-flow.md` §4):** bản so sánh là bản nháp hiện tại, không cần duyệt.

- `sizing`: `reconcile_sizing()` (`engines/reconcile/sizing.py`). Tuyến có đầu vào riêng đổi thì chọn lại cáp, CB. Tuyến khác giữ lựa chọn và được kiểm lại; không đạt mới chọn lại, kèm lý do (đi chung ống/máng, feeder phía trên đổi, không còn đúng quy tắc mạch). Mạch vẫn sụt áp thì mở thêm feeder phía trên.
- `routing`: `changed_routes()` và `reroute()` (`engines/routing/partial.py`). Đồ thị dựng thêm đường lưới của tuyến giữ lại; tuyến giữ lại phải nằm trọn trên đồ thị đó, không thì cũng đi lại kèm lý do. Ống/máng gom lại và kiểm tra cho cả nhà. Tuyến phải đi lại vẫn dùng trục cũ khi trục đó còn là ứng viên. Sửa stops, via, trục và đặt trục bằng tay cũng chỉ đi lại tuyến liên quan.
- Playbook hoặc kiến trúc đổi thì chạy toàn bộ, vẫn giữ trường khóa.
- Bản nháp routing lưu trước M36 có fingerprint kiểu cũ, nên lần cập nhật đầu tiên đi lại mọi tuyến.

Kỹ sư cũng có thể chọn **"Chạy lại toàn bộ"** cho stage (bỏ qua đối soát, vẫn giữ các trường khóa).

### 5.5 Đề xuất có thao tác (M42)

Theo [agent-flow.md §5.4](agent-flow.md). Engine tìm vấn đề và phương án, tính thử, xếp hạng; agent chỉ chọn thẻ và viết giải thích; kỹ sư quyết định trên Workbench.

- Contract `contracts/proposals.py`; engine `engines/proposals/`; dịch vụ `workflow/proposals.py` (`ProposalService`, `Orchestrator.advisor`); kho `database/proposal_store.py`.
- Tool của agent: `proposal_find`, `proposal_present` (`workflow/host_tools.py`). Không có tool đồng ý hay giữ nguyên.
- API: `GET /projects/{id}/proposals` (thẻ đang chờ), `POST .../proposals/find`, `POST .../proposals/{pid}/accept|keep|alternative`. Quyết định lần hai → `409 INVALID_TRANSITION` (`proposal_not_pending`).
- Đề xuất kiểu cũ (F019, chỉ có lời văn): dòng đang chờ thành `note`; dòng đã chấp nhận mà chưa dùng vẫn vào `RunContext.feedback` của lượt chạy kế, đánh dấu `consumed_run_id` một lần.

### 5.6 Hiện thực (F018)

- Contract: `contracts/reconcile.py` (`ChangeSet`, `ReconcileEntity`, `ReconcileReport`).
- Engine: `engines/reconcile/fingerprint.py` (`*_inputs`, `plan_fingerprints` theo bảng §5.3), `engines/reconcile/changeset.py` (`device_changeset`), `engines/reconcile/merge.py` (`classify` dùng chung mọi stage, `reconcile_panels`).
- `PanelDraftService.stamp` ghi `inputs_fingerprint` = hash đầu vào phụ thuộc (§5.3), không còn là hash của chính thực thể. Để tương thích revision lưu trước F018, `classify` coi thực thể là "không đổi" khi fingerprint mới bằng `meta.inputs_fingerprint` **hoặc** bằng fingerprint tính trên context cũ đã ghim.
- `PanelDraftService.save_reconciled` lưu draft `created_by="system"`; tính lại dòng/cân pha/RCD chỉ cho tủ bị ảnh hưởng, thực thể `unchanged` được ghim tạm để không đổi; issue `LOCK_CONFLICT` của đối soát gộp vào validation (chặn duyệt); `diff.removed` có `reason`.
- Vị trí tủ có tâm tải đổi: giữ vị trí cũ + issue `STALE_SOURCE` mức `warning` (chưa tự tính lại vị trí — cần hình học tầng).
- Stage sau không tự đối soát khi stage trước được duyệt (bỏ ở M38); "Cập nhật" và "Đồng ý, đi tiếp" tính lại phần cần cập nhật (`docs/agent-flow.md` §4.3).
- API: đối soát qua `POST /projects/{id}/stages/{stage}/reconcile` hoặc `POST /projects/{id}/recompute` (§16.1).

---

## 6. Chiến lược IFC theo lớp

### 6.1 Nguyên tắc

- **Base** = IFC kiến trúc gốc, bất biến. Phải là **IFC4** (Revit: *IFC4 Reference View* hoặc *IFC4 Design Transfer View*). File IFC2X3 bị từ chối ở Phase 0 với lỗi `IFC_SCHEMA_UNSUPPORTED`.
- **Layer** = file IFC4 **độc lập**, chỉ chứa phần tử của một stage, sinh tất định từ approved revisions (`ifc_engine/layers.py`). Layer có **bộ khung không gian sao chép** từ base: `IfcProject`, `IfcSite`, `IfcBuilding`, `IfcBuildingStorey` với **cùng GlobalId**, cùng đơn vị và cùng `IfcGeometricRepresentationContext`, để có thể gộp và để Revit link riêng từng layer nếu cần.
- Quan hệ tới phần tử kiến trúc (tường chứa thiết bị, phòng chứa) không thể tham chiếu chéo file, nên layer ghi **GlobalId của host** vào property set `Pset_MVP_Link` (`HostGlobalId`, `SpaceGlobalId`). Merger dựng lại quan hệ thật khi gộp.
- **Working model** = `merge(base, layers đã duyệt của các stage trước)`. Được cache và chỉ dùng để đọc hình học.
- **Export model** = `merge(base, layer_devices, layer_panels, layer_routing)` + kiểm tra hợp lệ.

| Layer | Sinh khi | Nội dung |
|---|---|---|
| `layer_devices` | `devices` approved | Thiết bị đầu cuối: `IfcOutlet`, `IfcLightFixture`, `IfcSwitchingDevice`, `IfcJunctionBox`, `IfcElectricAppliance`… kèm `IfcDistributionPort` |
| `layer_panels` | `panels` approved (kích thước dự kiến); **sinh lại** khi `sizing` approved (kích thước tủ thật, thiết bị bảo vệ) | `IfcElectricDistributionBoard`, `IfcProtectiveDevice` (chỉ sau sizing), port |
| `layer_routing` | `sizing` approved | `IfcCableSegment`, `IfcCableFitting`, `IfcCableCarrierSegment`, `IfcCableCarrierFitting`, `IfcDistributionCircuit`, quan hệ port |

### 6.2 Ánh xạ thực thể IFC4

| Khái niệm | Thực thể IFC4 | PredefinedType / ghi chú |
|---|---|---|
| Tủ điện | `IfcElectricDistributionBoard` + `IfcElectricDistributionBoardType` | `DISTRIBUTIONBOARD` (tủ tầng), `SWITCHBOARD` (tủ tổng) |
| CB / MCB / MCCB | `IfcProtectiveDevice` | `CIRCUITBREAKER` |
| RCCB | `IfcProtectiveDevice` | `RESIDUALCURRENTSWITCH` |
| RCBO | `IfcProtectiveDevice` | `RESIDUALCURRENTCIRCUITBREAKER` |
| Thiết bị trong tủ | Gắn với tủ bằng `IfcRelAggregates` (tủ là whole) | Hình học đơn giản (khối hộp theo module) hoặc không có hình học |
| Cáp | `IfcCableSegment` | `CABLESEGMENT`; mỗi đoạn thẳng một thực thể |
| Chỗ uốn / nối cáp | `IfcCableFitting` | `JUNCTION` / `CONNECTOR` |
| Ống luồn dây | `IfcCableCarrierSegment` | `CONDUITSEGMENT` |
| Máng cáp | `IfcCableCarrierSegment` | `CABLETRAYSEGMENT` |
| Trunking | `IfcCableCarrierSegment` | `CABLETRUNKINGSEGMENT` |
| Co, tê ống/máng | `IfcCableCarrierFitting` | `BEND`, `TEE`, `CROSS`, `REDUCER` |
| Mạch điện | `IfcDistributionCircuit` (`PredefinedType=ELECTRICAL`) | Gán phần tử bằng `IfcRelAssignsToGroup`; phục vụ tòa nhà qua `IfcRelServicesBuildings` |
| Hệ thống điện tổng | `IfcDistributionSystem` (`ELECTRICAL`) | Chứa các circuit qua `IfcRelAggregates` |
| Đầu nối | `IfcDistributionPort` (`PredefinedType=CABLE`, `SystemType=ELECTRICAL`) | Nest vào phần tử bằng `IfcRelNests`; nối bằng `IfcRelConnectsPorts` |
| Vị trí trong không gian | `IfcRelContainedInSpatialStructure` → `IfcBuildingStorey` | Gán phòng bằng `IfcRelReferencedInSpatialStructure` → `IfcSpace` |

### 6.3 Yêu cầu để Revit mở được

1. Schema **IFC4 ADD2 TC1**; header `FILE_DESCRIPTION` theo *ReferenceView_V1.2*.
2. Chỉ dùng hình học **`IfcExtrudedAreaSolid`** (profile `IfcCircleProfileDef`, `IfcCircleHollowProfileDef`, `IfcRectangleProfileDef`, `IfcUShapeProfileDef`) và **`IfcTriangulatedFaceSet`** cho fitting và hình thiết bị (§6.5). Được dùng `IfcMappedItem` (nhiều thiết bị chung một hình) và `IfcStyledItem` (màu). **Không** dùng `IfcSweptDiskSolid`, boolean, NURBS.
3. Mỗi phần tử có `IfcShapeRepresentation` với `RepresentationIdentifier="Body"`, context `Model/Body/MODEL_VIEW`.
4. Mỗi phần tử nằm trong đúng một `IfcBuildingStorey`.
5. Property set dùng tên chuẩn (`Pset_CableSegmentTypeCableSegment`, `Pset_CableCarrierSegmentTypeConduitSegment`, `Pset_ProtectiveDeviceTypeCircuitBreaker`, `Pset_ElectricalDeviceCommon`, `Pset_ElectricDistributionBoardTypeCommon`) và một pset riêng `Pset_MVP_Design` cho dữ liệu dự án (circuit_id, Ib, In, ΔU%…).
6. Sau khi gộp: chạy `ifcopenshell.validate` (schema + where rules). Lỗi → export `FAILED`.
7. Tiêu chí chấp nhận thủ công (ghi trong `tests/acceptance/revit.md`): mở `model.ifc` trong Revit 2024+, thấy cáp, ống/máng, tủ ở đúng tầng, xem được property.

### 6.4 Gộp layer (`ifc_engine/merger.py`)

```python
def merge_layers(base_path: Path, layer_paths: list[Path], output_path: Path) -> MergeReport: ...
```

1. Mở base (không sửa file gốc; ghi ra `output_path` mới).
2. Với từng layer theo thứ tự `devices → panels → routing`:
   - Ánh xạ `IfcProject/IfcSite/IfcBuilding/IfcBuildingStorey` theo GlobalId sang thực thể của base; **không** sao chép khung.
   - Sao chép sâu (`ifcopenshell.file.add`) mọi phần tử, type, pset, quan hệ của layer.
   - Dựng lại quan hệ từ `Pset_MVP_Link`: `IfcRelContainedInSpatialStructure`, `IfcRelReferencedInSpatialStructure` tới `IfcSpace` của base.
3. Kiểm tra: mọi GlobalId của base còn nguyên; không trùng GlobalId; mọi port nối hai đầu tồn tại.
4. Trả `MergeReport(element_counts, warnings, output_sha256)`.

GlobalId tất định nên gộp lại nhiều lần cho cùng kết quả. Merger sao chép cả `IfcStyledItem` gắn với hình của layer; thực thể này không có quan hệ ngược từ phần tử nên phải tìm riêng.

**Hiện thực (F011)**: `ifc_engine/ids.py::deterministic_global_id(*parts)` (UUIDv5 → nén 22 ký tự). Layer (`ifc_engine/writers/common.py::new_layer`, `writers/devices.py::write_devices`): khung không gian cùng GlobalId với base, đặt tuyệt đối theo tọa độ thế giới (đơn vị dự án của base), header `ReferenceView_V1.2` + timestamp cố định → layer tất định byte-by-byte. Merger sao chép sâu có ghi nhớ (memo), ánh xạ context `Model`/`Body` của layer sang context của base, dựng `IfcRelReferencedInSpatialStructure` từ `Pset_MVP_Link.SpaceGlobalId`; `MergeReport` (`contracts/artifacts.py`) thêm `first_system_step_id`, `system_global_ids`. Tham chiếu chéo layer (F028): layer chỉ ghi "cuống" (`Description="MVP_EXTERNAL_REF"`, cùng GlobalId, không hình học) cho CB/tủ/thiết bị/port của layer trước; merger ánh xạ cuống sang thực thể đã gộp (thiếu → `MergeError`, nên thứ tự gộp phải là devices → panels → routing), sao chép thêm `IfcRelAggregates` (trừ khung không gian), `IfcRelAssignsToGroup`, `IfcRelConnectsPorts`, `IfcRelServicesBuildings` và kiểm mọi port được nối thuộc một phần tử. Validator: lỗi `ifcopenshell.validate` ở thực thể có STEP id ≥ `first_system_step_id` là lỗi hệ thống (fail apply với `IFC_VALIDATION_FAILED`), còn lại là cảnh báo của base (file mẫu có 15 lỗi `IfcStyledItem` trùng); kiểm thêm mỗi `IfcElement` hệ thống nằm đúng một `IfcBuildingStorey` và có biểu diễn `Body`.

### 6.5 Hình thiết bị (`ifc_engine/shapes/`, M18)

Web và IFC lấy hình từ cùng một thư viện, nên trùng lưới, màu, điểm neo và hướng.

1. **Chọn hình:** `select_shape(device)` dùng `device_type` và `properties`, không dùng tên. Thiếu thuộc tính → biến thể cơ bản. Hiện có ổ cắm (đơn, đôi, chống nước), công tắc (1–4 nút, đảo chiều, bình nóng lạnh), đèn (âm trần, ốp trần), hộp nối và điểm chờ (tường, trần), cầu dao cách ly. `appliance` nằm ngoài phạm vi: `None`, giữ khối hộp trong IFC và ký hiệu trên web.
2. **Dựng hình:** `build_shape(spec, size)`; kích thước bao lấy từ quy tắc lắp đặt trong playbook. Đèn lấy kiểu lắp và kích thước từ `den_chieu_sang` (`kieu_lap`, `duong_kinh_m`, `chieu_cao_m`, chỉ để vẽ); thiếu → đèn ốp trần cỡ của quy tắc lắp đặt. Hệ tọa độ của hình: gốc ở điểm neo trên mặt gắn, X là bề ngang, **Y là mặt trước**, Z hướng lên, đơn vị mét.
3. **Hướng và neo:** `wall_pose()` quay mặt trước vuông góc với tường chủ, về phía phòng; thiết bị có cờ `outside` quay ra ngoài nhà. `yaw_deg` giữ nguyên ý nghĩa và giá trị; góc kỹ sư nhập lệch khỏi tường không làm hình quay theo. Biên phòng trong IFC có khi nằm trong lòng tường: khi đó hình được dời ra mặt tường đo trên lưới (`BuildingReader.wall_face_distance()`), còn `position_m`, `ObjectPlacement` và port không đổi.
   Đèn, và hộp nối ở cao độ trần không thuộc tường nào, được gắn trần: mặt trước hướng xuống, chỉ quay theo `yaw_deg` (`device_pose()`).
4. **Tủ điện:** `build_cabinet()` dựng vỏ hộp, cánh đóng có ô kính mờ, và xếp thiết bị bảo vệ theo hàng trên thanh ray, theo thứ tự CB tổng → feeder → RCCB → mạch nhánh. Bước mô đun suy từ kích thước tủ và số mô đun, không có kích thước mm cố định. Quy ước vị trí tủ không đổi (`position_m` là tâm mặt sau). Với tủ âm tường, mặt cánh theo `position_m` trùng mặt tường, nên hình tủ và CB được dời 1 cm ra phía phòng (`front_shift_m()`); `position_m` và `ObjectPlacement` không đổi. Tường trong IFC kiến trúc không bị khoét, nên mặt tường vẫn che CB phía sau ô kính.
5. **IFC:** mỗi cặp biến thể và kích thước là một `IfcRepresentationMap`; thiết bị trỏ tới nó bằng `IfcMappedItem`, phép quay và dời nằm trong `MappingTarget`. Mỗi màu là một `IfcTriangulatedFaceSet` có `IfcStyledItem`.
6. **Web:** `GET /projects/{id}/device-shapes` trả `shapes` (lưới dùng chung) và `items` (hình, góc quay, độ dời của từng thiết bị và tủ; tủ có thêm `inner` là thiết bị bên trong). CB chỉ hiện khi bản `sizing` mới nhất tính trên đúng version `panels` đang hiện; nếu không, tủ vẽ rỗng theo kích thước dự kiến.

Model đã duyệt trước M18 không tự đổi hình; phải duyệt một version mới.

---

## 7. Agent

Vòng lặp LLM nội bộ, prompt, trace và chính sách token (§7.1, §7.3, §7.5 cũ; F037) đã bị xóa. Thay bằng host AI + MCP + skill: [mcp-architecture.md](mcp-architecture.md) §4–§6. Nội dung cũ: `git show fdeb9e8:docs/architecture.md`.

### 7.2 Toolset theo stage

Nguồn duy nhất: `workflow/pipeline.py::TOOLSETS` và `RECONCILE_TOOLSETS`. Không bao giờ có `*_approve`, `*_apply`, `export_*`, `stage_reopen`.

### 7.4 Bước nào là của AI

| Stage | AI quyết định | Engine làm |
|---|---|---|
| `devices` | Đèn, công tắc, thiết bị cố định còn lại (máy bơm, bếp từ…) | Ổ cắm (§10.10–10.11), điều hòa, bình nóng lạnh, quạt hút (§10.13), điểm chờ, kiểm tra hình học, ghi IFC |
| `panels` | Không có (chỉ giải thích và sửa nhỏ) | Phân mạch, cây tủ, Ib, cân pha, nhóm RCD, vị trí tủ tầng, kiểm tra, SLD. Kỹ sư đặt tủ tổng |
| `routing` | Trục đứng cho feeder | Đồ thị, tìm đường, ống/máng, kiểm tra |
| `sizing` | Giải thích, đề xuất thay đổi | Toàn bộ bước 3.3–3.8 |

---

## 8. Quy ước tool và contract dùng chung

### 8.1 Đăng ký tool

- Mọi tool đăng ký qua `ToolRegistry.add(function, name=..., description=..., bound=...)` (giữ thiết kế hiện tại: schema sinh từ chữ ký hàm, `extra="forbid"`, `strict=True`).
- **Đối số do backend ràng buộc** (`project_id`, `plan_id`, revision, đường dẫn IFC, client Supabase) được truyền bằng `bound=` và **không** xuất hiện trong schema gửi LLM.
- Mỗi tool có **một lớp input Pydantic** và **một lớp output Pydantic**. Hàm tool nhận các trường của input làm tham số keyword và trả `ToolResult[Output]` dạng dict (`model_dump(mode="json")`).
- Mô tả tool ≥ 40 ký tự, nói rõ đơn vị, định danh và tác dụng phụ.
- Tool chia hai loại gọi: **agent** (có trong toolset LLM) và **system** (orchestrator/API gọi trực tiếp). Tool system vẫn dùng cùng contract.
- Tên tool: `<domain>_<động từ>[_<đối tượng>]`, domain ∈ `ifc`, `questionnaire`, `playbook`, `placement`, `calc`, `panel`, `routing`, `sizing`, `pipeline`, `design`, `export`.

### 8.2 Contract nền (`contracts/common.py`)

```python
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
GlobalId = Annotated[str, StringConstraints(pattern=r"^[0-9A-Za-z_$]{22}$")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
PhaseName = Literal["L1", "L2", "L3"]
NonNeg = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Point3(Contract):
    """Tọa độ thế giới của model, đơn vị mét."""

    x: float
    y: float
    z: float


class BBox3(Contract):
    min: Point3
    max: Point3


class Dimensions(Contract):
    width_m: Positive
    height_m: Positive
    depth_m: Positive


class Stage(StrEnum):
    QUESTIONNAIRE = "questionnaire"
    DEVICES = "devices"
    PANELS = "panels"
    ROUTING = "routing"
    SIZING = "sizing"
    EXPORT = "export"


class Severity(StrEnum):
    ERROR = "error"  # chặn duyệt
    WARNING = "warning"  # cho phép duyệt, phải hiển thị
    INFO = "info"


class Issue(Contract):
    code: str  # mã trong §8.5
    severity: Severity
    message: str  # tiếng Việt, cho kỹ sư
    entity_type: str | None = None  # "device" | "circuit" | "panel" | "route" | ...
    entity_id: str | None = None
    rule_id: str | None = None  # mã quy tắc playbook liên quan
    data: dict[str, JsonValue] = Field(default_factory=dict)


class MissingData(Contract):
    entity_type: str | None = None
    entity_id: str | None = None
    field: str
    source: Literal["ifc", "questionnaire", "playbook", "upstream", "engineer"]
    reason: str


class Page(Contract):
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    total: int = Field(ge=0)
    next_offset: int | None = None


T = TypeVar("T")


class ToolResult(Contract, Generic[T]):
    status: Literal["ok", "partial", "blocked", "error"]
    data: T | None = None
    issues: list[Issue] = Field(default_factory=list)
    missing_data: list[MissingData] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    page: Page | None = None


class RevisionRef(Contract):
    stage: Stage
    plan_id: str
    version: int = Field(ge=1)
    payload_hash: Sha256


class SourceRefs(Contract):
    project_id: str
    architecture_file_id: str
    model_revision: str
    questionnaire_revision: int | None = None
    playbook_revision: Sha256
    upstream: list[RevisionRef] = Field(default_factory=list)  # approved revisions các stage trước
    routing_graph_revision: Sha256 | None = None  # chỉ routing/sizing


class EntityMeta(Contract):
    origin: Literal["rule", "agent", "engineer", "reconcile"]
    locked_fields: list[str] = Field(default_factory=list)
    inputs_fingerprint: Sha256
    updated_in_version: int = Field(ge=1)
    notes: list[str] = Field(default_factory=list)


class ValidationReport(Contract):
    valid: bool  # True khi không có issue severity=error
    validated_payload_hash: Sha256
    issues: list[Issue] = Field(default_factory=list)
    checked_rules: list[str] = Field(default_factory=list)


class EntityChange(Contract):
    entity_type: str
    entity_id: str
    change: Literal["added", "removed", "modified"]
    fields: list[str] = Field(default_factory=list)
    reason: str | None = None


class RevisionDiff(Contract):
    base_version: int | None
    changes: list[EntityChange] = Field(default_factory=list)


class DesignReason(Contract):
    entity_type: str
    entity_id: str
    reason: str
    rule_ids: list[str] = Field(default_factory=list)


ReviewStatus = Literal["draft", "pending_review", "approved", "rejected", "superseded"]

P = TypeVar("P")


class DesignRevision(Contract, Generic[P]):
    project_id: str
    stage: Stage
    plan_id: str
    version: int = Field(ge=1)
    parent_version: int | None = None
    restored_from: RevisionRef | None = None
    request_id: str
    schema_version: int
    payload: P
    payload_hash: Sha256
    source_refs: SourceRefs
    validation: ValidationReport
    diff: RevisionDiff
    design_reasons: list[DesignReason] = Field(default_factory=list)
    created_by: Literal["agent", "engineer", "system"]
    review_status: ReviewStatus
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    applied_at: str | None = None
    created_at: str
```

### 8.3 Thao tác sửa draft (dùng chung mọi stage)

Kỹ sư (qua API) và Agent (qua `*_modify_draft`) sửa draft bằng danh sách thao tác. Backend áp dụng tuần tự, chạy lại validation, lưu version mới.

```python
class DraftOperation(Contract):
    op: Literal["set", "add", "remove", "move_to", "lock", "unlock"]
    entity_type: str  # "device" | "circuit" | "panel" | "feeder" | "rcd_group" | "route" | "containment" | "circuit_sizing" | ...
    entity_id: str | None = None  # None khi op="add" (backend sinh id)
    path: str | None = None  # đường dẫn trường kiểu "location.position_m" hoặc "device_ids"
    value: JsonValue = None
    reason: str = Field(min_length=1, max_length=500)


class ModifyDraftInput(Contract):
    expected_version: int = Field(ge=1)
    operations: list[DraftOperation] = Field(min_length=1, max_length=200)


class ModifyDraftOutput(Contract):
    plan_id: str
    version: int
    validation: ValidationReport
    diff: RevisionDiff
```

- `set` bởi **engineer** → tự khóa `path`. `set` bởi **agent** vào trường đã khóa → `LOCK_CONFLICT`.
- `move_to` dùng để chuyển thực thể con (ví dụ device sang circuit khác: `entity_type="device"`, `path="circuit_id"`).
- Sai `expected_version` → `VERSION_CONFLICT`.

#### 8.3.1 Form sửa của kỹ sư (F047)

Quyết định người dùng 2026-12-15: kỹ sư sửa, thêm, xóa được **mọi phần tử hệ thống thiết kế**, qua ô nhập đúng nghĩa (nhãn, đơn vị, lựa chọn), không phải gõ JSON.

- `POST /projects/{id}/stages/{stage}/draft/form` `{entity_type?, entity_id|null, values}` (`entity_type` bắt buộc ở stage có nhiều loại phần tử) → `EntityForm` (`contracts/editing.py`): `fields` (`key`, `label`, `kind`, `unit`, `group`, `options` kèm `fill`, `required`, `minimum`/`maximum`, `help`, `refresh`) và `values` điền sẵn. Chỉ đọc. `values` gửi lên là giá trị đang nhập; trường `refresh=true` đổi thì frontend gọi lại. Stage chưa có form → `409 INVALID_TRANSITION` (`reason="no_form"`).
- Lưu vẫn qua `draft/operations`, dạng gọn: sửa = `op="set", path="form", value={chỉ trường đã đổi}`; thêm = `op="add", value={device_type, space_id, x_m, y_m, …}`; xóa = `op="remove"`. Backend đổi thành thao tác chuẩn, nên khóa trường, validation, version như cũ.
- Frontend **không** tự biết trường nào sửa được và không tính hình học.
- Có ở cả bốn stage: `devices` (§10.12) và ba stage dưới đây (M11). Form theo trường (gõ JSON) đã bỏ. Từ M25, host AI cũng dùng được thao tác dạng gọn và đọc form qua `draft_get_form`.

| Stage | Phần tử | Form | Thêm / xóa |
|---|---|---|---|
| `panels` (`tools/phase2/panel_form.py`) | `panel` | Tên, tầng được cấp, tủ cấp nguồn (loại chính nó và tủ con), số pha, tầng đặt, cách lắp, X/Y trên mặt tường. Tủ tổng chỉ tên và tầng được cấp; vị trí đổi bằng "Dời tủ tổng" | Thêm tủ tầng kèm feeder. Xóa: mạch và tủ con chuyển về tủ cấp nguồn; tủ tổng không xóa được |
| | `circuit` | Tủ, nhóm mạch, tên, số, pha, mạch riêng, thiết bị (chỉ thiết bị hợp nhóm; chọn thiết bị của mạch khác = chuyển mạch) | Thêm; pha để trống thì engine cân. Xóa: thiết bị thành chưa gán (`DEVICE_UNASSIGNED`, chặn duyệt) cho tới khi gán lại hoặc chạy lại |
| | `rcd_group` | Tên, cách bảo vệ, IΔn, loại | Không |
| `routing` (`tools/phase3/routing_form.py`) | `route` | Feeder khác tầng: chọn trục trong `riser_candidates`. Mạch nhánh: thứ tự thiết bị, điểm đi qua (`z` trống = cao độ đoạn ngang gần nhất của tuyến, ưu tiên tầng đang xem) | Không: tuyến sinh ra từ mạch |
| | `containment` | Loại ống/máng | Không |
| `sizing` (`tools/phase3/sizing_form.py`) | `line` | Cáp (`cable_options`) và CB (`protection_candidates`) hợp với tuyến | Không |
| | `panel`, `containment` | Vỏ tủ; cỡ ống/máng, theo loại catalog | Không |

- Kỹ sư sửa lại hoặc xóa được trường **chính mình** đã khóa mà không bị `LOCK_CONFLICT`. Khóa vẫn chặn host AI, và lần chạy lại vẫn giữ nguyên.

#### 8.3.2 Undo/Redo (F047, mọi stage)

- `POST …/draft/undo` | `…/draft/redo` `{expected_version}`: lưu **version mới** mang payload, `source_refs`, validation của version nguồn, ghi `restored_from`; không sửa/xóa revision cũ. Cùng điều kiện với sửa draft (stage `in_review`, đúng version mới nhất).
- Không có bảng riêng: `workflow/draft_history.py::draft_history()` suy ra ngăn xếp từ `version`, `created_by`, `request_id` (`modify:`/`sizing:modify:` của kỹ sư = một bước; `undo:`/`redo:` = di chuyển). Sửa mới sau khi undo → bỏ nhánh redo. Revision của Agent/hệ thống hoặc `stage_reopen` là mốc mới: không undo qua được.
- `GET …/draft` (không `section`) trả `history {undo_version, redo_version, undo_count, redo_count}`. Hết bước → `409 INVALID_TRANSITION` (`reason="nothing_to_undo"|"nothing_to_redo"`).
- SLD gắn theo version: sau undo/redo ở `panels`/`sizing`, backend render lại (`DraftEditor.restored()`); render lỗi không làm mất revision (§8.4).

### 8.4 Mẫu tool lưu và đọc draft (dùng chung)

```python
class SaveDraftOutput(Contract):
    plan_id: str
    version: int
    payload_hash: Sha256
    validation: ValidationReport
    diff: RevisionDiff
    artifacts: list["ArtifactRef"] = Field(default_factory=list)  # ví dụ SLD


class GetDraftInput(Contract):
    section: str | None = None  # tên danh sách trong payload, ví dụ "circuits"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)
    entity_ids: list[str] | None = None


class GetDraftOutput(Contract):
    plan_id: str | None
    version: int | None
    review_status: ReviewStatus | None
    summary: dict[str, JsonValue]  # số lượng mỗi loại thực thể, số issue theo severity
    items: list[dict[str, JsonValue]]
    validation: ValidationReport | None


class ArtifactRef(Contract):
    artifact_id: str
    kind: Literal[
        "sld_preliminary", "sld_final", "cable_schedule", "boq", "ifc_layer", "ifc_export"
    ]
    status: Literal["pending", "ready", "failed"]
    file_id: str | None = None
    download_url: str | None = None  # URL nội bộ của API local, không phải signed URL Supabase
```

Từ M37, engine và editor ghi vào lớp revision tạm rồi `design_save_batch` lưu cả đợt; `/run` và `/reconcile` vẫn gọi thẳng `design_save_revision`. Lưu draft luôn: (1) chạy validation của stage, (2) tính `payload_hash`, (3) tính `diff`, (4) gọi RPC `design_save_revision`, (5) sinh artifact phụ (SLD) **sau** khi revision đã lưu; artifact lỗi không làm mất revision (`status="failed"`, có thể `retry`).

### 8.5 Danh mục mã lỗi / issue

| Mã | Mức mặc định | Ý nghĩa |
|---|---|---|
| `INVALID_TOOL_CALL` | error | Tham số sai schema |
| `TOOL_FAILED` | error | Lỗi backend không mong đợi |
| `VERSION_CONFLICT` | error | Version mong đợi không khớp |
| `INVALID_TRANSITION` | error | Hành động không hợp lệ ở trạng thái stage hiện tại (bảng §3.4); API trả `409` |
| `PROPOSAL_REQUIRED` | error | Agent tự ý sửa stage đứng trước stage đang làm (M40); cần kỹ sư yêu cầu hoặc đồng ý |
| `ROUTE_DETOUR`, `VOLTAGE_DROP_NEAR_LIMIT`, `PANEL_OFF_CENTER` | warning | Vấn đề engine nêu trong đề xuất (M42), không phải lỗi của bản nháp |
| `AGENT_BUSY` | error | Project đang có một lượt agent chạy (M45) |
| `AGENT_TURN_LOST` | error | Lượt đã hết hạn giữ chỗ nên không được ghi tiếp (M45) |
| `AGENT_BUDGET_EXCEEDED` | error | Hội thoại chạm trần token (M44) |
| `LLM_QUOTA_EXHAUSTED`, `LLM_RATE_LIMITED` *(M51)*, `LLM_AUTH_FAILED`, `LLM_BAD_REQUEST`, `LLM_UNAVAILABLE` | error | Lỗi gọi model (M44); không kèm lời của nhà cung cấp |
| `STALE_SOURCE` | error | Nguồn ghim (model/questionnaire/playbook/upstream) đã thay đổi |
| `LOCK_CONFLICT` | error | Sửa trường bị khóa hoặc khóa mâu thuẫn upstream |
| `IFC_SCHEMA_UNSUPPORTED` | error | File không phải IFC4 |
| `GEOMETRY_MISSING` | warning | Thiếu trần/hộp kỹ thuật; dùng phương án dự phòng |
| `PLAYBOOK_MISSING_DATA` | error | Thiếu giá trị playbook bắt buộc |
| `PLAYBOOK_UNVERIFIED` | warning | Dùng giá trị playbook chưa "Đã phê duyệt" |
| `PLACEMENT_INVALID` | error | Thiết bị ngoài phòng, sai host, trùng cửa/cửa sổ, sai cao độ theo `quy_tac_cao_do_lap_dat`, tham chiếu sai (F010; `data.check` nêu phép kiểm tra). Khoảng cách tối thiểu: mức warning |
| `REQUIREMENT_UNPLACED` | warning | Yêu cầu bảng hỏi chưa đủ số thiết bị (F010) |
| `DEVICE_UNASSIGNED` | error | Thiết bị cần cấp điện chưa thuộc mạch nào |
| `CIRCUIT_OVERLOADED` | error | Mạch vượt giới hạn điểm/công suất trong `quy_tac_phan_mach` |
| `PHASE_UNBALANCED` | warning | Lệch pha vượt ngưỡng |
| `PANEL_LOCATION_INVALID` | error | Vị trí tủ va chạm/vi phạm quy tắc |
| `PANEL_PLAN_INVALID` | error | Phương án tủ/mạch sai cấu trúc: cây tủ, tham chiếu, pha, RCD, dòng chưa tính đủ, vượt công suất nguồn (F015; `data.check` nêu phép kiểm tra) |
| `NO_ROUTE` | error | Không tìm được đường đi |
| `RISER_UNCONFIRMED` | warning | Trục đứng do engine gợi ý, kỹ sư chưa chọn/khóa (M23) |
| `ROUTE_THROUGH_FORBIDDEN_ZONE` | error | Tuyến đi qua vùng cấm |
| `ROUTE_INVALID` | error | Phương án đi tuyến sai cấu trúc (F023; `data.check`: `discontinuous`, `not_orthogonal`, `length_mismatch`, `empty_route`, `duplicate_route`, `duplicate_id`, `unknown_owner`, `stop_not_in_circuit`, `stops_mismatch`, `panel_mismatch`, `segment_without_containment`, `unknown_containment`, `containment_routes_mismatch`, `via_point_not_on_route`) |
| `VOLTAGE_DROP_EXCEEDED` | error | ΔU vượt giới hạn |
| `VOLTAGE_DROP_UNRESOLVABLE` | error | Đã tới tiết diện tối đa vẫn vượt ΔU |
| `OVERLOAD_COORDINATION_FAILED` | error | Không thỏa Ib ≤ In ≤ Iz |
| `BREAKING_CAPACITY_INSUFFICIENT` | error | Icu < Ik max |
| `DISCONNECTION_NOT_ASSURED` | error | Ik min không đủ để thiết bị cắt tức thời |
| `THERMAL_WITHSTAND_FAILED` | error | k²S² < I²t |
| `SELECTIVITY_NOT_MET` | warning | Không đạt tỷ lệ chọn lọc trên/dưới |
| `CABINET_NOT_FOUND` | error | Không có tủ đủ module/điều kiện |
| `CONTAINMENT_OVERFILL` | error | Vượt hệ số lấp đầy với cỡ lớn nhất |
| `IFC_WRITE_FAILED` / `IFC_VALIDATION_FAILED` | error | Lỗi ghi/kiểm tra IFC |
| `LIGHTING_BELOW_TARGET` | warning | Độ rọi đạt được < yêu cầu của `tieu_chuan_chieu_sang` (F038, §10.5) |
| `LIGHTING_LPD_EXCEEDED` | warning | Mật độ công suất chiếu sáng > LPD tối đa (F038, §10.5) |
| `LIGHTING_SPACING_EXCEEDED` | warning | Khoảng cách đèn > SHR·h, độ đồng đều kém (F038, §10.5) |
| `LIGHTING_VOID_UNLIT` | warning | Phòng có phần thông tầng/hở trời chưa có đèn; `data.void_area_m2` (M19, §10.5) |
| `TERMINAL_POINT_MISSING` | error | Thiết bị cần cấp điện không có đúng một điểm chờ, hoặc `appliance` thiếu lớp đầu cuối (F039, §10.6) |

### 8.6 Tool dùng chung

#### `pipeline_get_status` — agent

Đọc trạng thái pipeline để Agent biết stage nào đã duyệt, stage nào stale.

```python
class PipelineStatusOutput(Contract):
    phase: str
    stages: list["StageStateView"]
    pending_proposals: int


class StageStateView(Contract):
    stage: Stage
    status: str
    draft_version: int | None
    approved_version: int | None
    stale_reason: dict[str, JsonValue] | None
```

#### `playbook_get_parameters` — agent

Đọc tham số thiết kế đã ghim (bảng `tham_so_thiet_ke`).

```python
class GetParametersInput(Contract):
    group: str | None = (
        None  # "sut_ap" | "ngan_mach" | "phan_mach" | "tuyen_day" | "du_phong" | ...
    )
    codes: list[str] | None = None


class DesignParameter(Contract):
    code: str
    group: str
    value_num: float | None
    value_text: str | None
    unit: str | None
    description: str
    standard_ref: str | None
    verification_status: str


class GetParametersOutput(Contract):
    playbook_revision: Sha256
    parameters: list[DesignParameter]
```

#### `playbook_query_catalog` — agent

Tra catalog (cáp, thiết bị đóng cắt, tủ, ống, máng, phụ kiện) để giải thích hoặc gợi ý thay thế.

```python
class QueryCatalogInput(Contract):
    category: Literal["cable", "protective_device", "cabinet", "conduit", "tray", "fitting"]
    filters: dict[str, JsonValue] = Field(
        default_factory=dict
    )  # ví dụ {"kind": "mcb", "in_a_min": 16}
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class QueryCatalogOutput(Contract):
    playbook_revision: Sha256
    items: list["CatalogItem"]  # định nghĩa ở §14.6
```

`filters` so khớp đúng khóa `specs`; hậu tố `_min`/`_max` là cận của spec số (ví dụ `in_a_min`). Khóa lạ → `INVALID_TOOL_CALL`. Kết quả phân trang qua `ToolResult.page`. Cả hai tool trả issue `PLAYBOOK_UNVERIFIED` (warning) cho mục chưa `'Đã phê duyệt'`; `playbook_get_parameters` trả `status="partial"` + `PLAYBOOK_MISSING_DATA` (error) + `missing_data` cho mã/nhóm không có.

---

## 9. Phase 0 — Khởi tạo dự án

### 9.1 Quy trình

1. Kỹ sư tạo project và upload file IFC kiến trúc → `project_create` + `ifc_upload_architecture`.
2. Backend kiểm tra file (IFC4, có tầng, có phòng), tính `model_revision`, lưu Storage, tạo `project_state` với phase `IFC_LOADED`.
3. Kỹ sư mở bảng hỏi → `questionnaire_get_template` (phiếu khảo sát, điền sẵn từ IFC — §9.4 F036); khai báo thiết bị tùy chỉnh nếu cần → `questionnaire_create_custom_device`; nộp → `questionnaire_submit`. Bảng hỏi **bắt buộc** có câu về nguồn cấp (1 pha / 3 pha, hệ nối đất nếu biết) để chọn `supply_profile_id`.
4. `stage_states(questionnaire) = approved` khi submit thành công; phase `QUESTIONNAIRE` → sẵn sàng chạy `devices`.

Nộp lại bảng hỏi → mọi stage sau `STALE`.

**Chưa có IFC: dựng từ mặt bằng DXF (M26–M30).** Chi tiết và quyết định ở `docs/dxf-import-plan.md`.

1. `POST /dxf/analyze` (multipart `files`, form `confirmation`): `dxf_engine.recognize()` trả `DxfAnalysis` (`contracts/building_draft.py`) gồm phần nhận ra, lỗi/cảnh báo, bảng chiều cao kèm nguồn và nét gốc. Không ghi gì.
2. Kỹ sư khớp layer, đặt tên vùng, xác nhận mọi giá trị `assumed` trên `api/static/dxf.js`. Dòng trần là tùy chọn: để trống thì không dựng trần.
3. `POST /projects/from-dxf` (thêm `name`, `request_id`): `apply_confirmation()` → `ifc_engine/building_writer.py::write_building()` → `ifc_upload_architecture` như file IFC thường. Id project suy từ `request_id` nên gửi lại không tạo trùng; cùng `request_id` mà khác nội dung → 409. File gốc và phần xác nhận lưu ở `project_files` (`source_dxf`, `dxf_confirmation`).
4. Còn lỗi nặng, giả định chưa xác nhận hoặc giá trị sai → 422, chưa ghi gì. Cùng DXF và cùng xác nhận cho cùng SHA-256.

### 9.2 Tool hệ thống

#### `project_create` — system (API)

```python
class ProjectCreateInput(Contract):
    name: str = Field(min_length=1, max_length=200)


class ProjectCreateOutput(Contract):
    project_id: str
    name: str
    created_at: str
```

#### `ifc_upload_architecture` — system (API)

Module: `tools/phase0/ifc_upload.py`.

```python
class IfcUploadInput(Contract):
    project_id: str
    local_path: str  # file tạm API đã nhận (multipart)
    original_name: str


class IfcUploadOutput(Contract):
    file_id: str
    ifc_schema: Literal["IFC4"]
    sha256: Sha256
    size_bytes: int
    model_revision: str
    storey_count: int
    space_count: int
    issues: list[Issue]
```

Lỗi: `IFC_SCHEMA_UNSUPPORTED`, `IFC_VALIDATION_FAILED` (không có `IfcBuildingStorey` hoặc `IfcSpace`). Cảnh báo `GEOMETRY_MISSING` nếu không có `IfcCovering(CEILING)` hoặc không nhận diện được hộp kỹ thuật (thiết kế tiếp tục bằng phương án dự phòng ở §12.3).

### 9.3 Tool đọc IFC — agent (mọi stage)

Module: `tools/phase0/ifc_inspect.py` (lớp `IfcInspection`, bind theo đường dẫn working model của lượt chạy).

| Tool | Input | Output |
|---|---|---|
| `ifc_get_building_summary` | — | `BuildingSummary` |
| `ifc_get_storeys` | — | `list[Storey]` |
| `ifc_get_spaces` | `storey_id: GlobalId \| None` | `list[Space]` |
| `ifc_get_space_geometry` | `space_id: GlobalId` | `SpaceGeometry` |
| `ifc_get_doors_windows` | `space_id: GlobalId` | `list[Opening]` |
| `ifc_get_space_adjacency` | `space_id: GlobalId` | `list[Adjacency]` |
| `ifc_search_elements` | `ifc_class: str`, `storey_id: GlobalId \| None`, `name_contains: str \| None`, `offset`, `limit` | `list[ElementRef]` + `Page` |

```python
# contracts/project.py
class Storey(Contract):
    storey_id: GlobalId
    name: str
    elevation_m: float
    height_m: float | None  # tới tầng trên; None với tầng trên cùng nếu không xác định


class Space(Contract):
    space_id: GlobalId
    storey_id: GlobalId
    name: str
    long_name: str | None
    space_type: (
        str | None
    )  # nhãn chuẩn hóa: "phong_ngu", "wc", "bep", "hanh_lang", "cau_thang", "hop_ky_thuat", ...
    area_m2: float | None
    bbox: BBox3


class SpaceGeometry(Contract):
    space_id: GlobalId
    footprint: list[Point3]  # đa giác sàn, z = cao độ sàn
    floor_z_m: float
    ceiling_z_m: float | None  # từ IfcCovering(CEILING) nếu có
    slab_above_bottom_z_m: float | None
    walls: list["WallFace"]
    ceiling_zones: list["CeilingZone"]  # M19; rỗng = không tính được


class CeilingZone(Contract):  # phần mặt bằng phòng có cùng mặt che phía trên
    kind: Literal["tran", "thong_tang", "ho_troi"]
    outline: list[Point3]
    holes: list[list[Point3]]
    area_m2: float
    bottom_z_m: float | None  # None khi hở trời
    host_id: GlobalId | None


class WallFace(Contract):
    wall_id: GlobalId
    start: Point3
    end: Point3
    thickness_m: float
    height_m: float
    is_external: bool | None
    openings: list[GlobalId]


class Opening(Contract):
    element_id: GlobalId
    kind: Literal["door", "window"]
    host_wall_id: GlobalId | None
    bbox: BBox3


class Adjacency(Contract):
    space_id: GlobalId
    shared_wall_ids: list[GlobalId]
    door_ids: list[GlobalId]


class ElementRef(Contract):
    element_id: GlobalId
    ifc_class: str
    name: str | None
    storey_id: GlobalId | None
    bbox: BBox3 | None


class BuildingSummary(Contract):
    model_revision: str
    storeys: list[Storey]
    space_count_by_type: dict[str, int]
    has_ceilings: bool
    shaft_space_ids: list[GlobalId]
    total_floor_area_m2: float | None
```

**Hiện thực (F008)** — `ifc_engine/reader.py::BuildingReader`, `ifc_engine/geometry.py`, `tools/phase0/ifc_inspect.py`, `tools/phase0/ifc_upload.py`:

- Mọi tool trả `ToolResult[...]`. `Space.space_type` chỉ lấy từ quy tắc nhận diện playbook (`ObjectRule` có `terminal_class_id = None`, khớp từ khóa trên `Name`/`LongName`/`ObjectType`, nhãn = `khong_gian_thuong_gap` bỏ dấu snake_case, ví dụ `hop_ky_thuat`); không khớp → `None` (không đoán theo tên phòng trong code). `shaft_space_ids` = phòng có nhãn `hop_ky_thuat`; `space_count_by_type` dùng khóa `unknown` cho phòng chưa có nhãn.
- `footprint`: biên các tam giác mặt đáy của khối `IfcSpace` (hỗ trợ phòng lõm), CCW. `ceiling_z_m`: đáy `IfcCovering(CEILING)` có quan hệ `IfcRelCoversSpaces` hoặc tâm nằm trong footprint. `slab_above_bottom_z_m`: đáy `IfcSlab` cao hơn sàn và chồng XY.
- **Vùng trần (M19)** — `ifc_engine/ceiling.py`, đọc qua `BuildingReader.space_geometry()`. Tại mỗi điểm, mặt che là trần/sàn/mái có đáy thấp nhất phía trên sàn phòng, tính trên lưới thật nên lỗ khoét trong sàn được nhận ra; mái dốc lấy điểm thấp nhất của phần nằm trên phòng.
  - `thong_tang`: giữa trần của phòng và mặt che có **sàn của một phòng ở tầng trên** (tầng không có `IfcSpace`, ví dụ tầng mái, không tính). `ho_troi`: không có gì che. Còn lại là `tran`.
  - Khe hẹp dưới 0,2 m (mép tường, khe ghép trần) và lỗ nhỏ hơn `THONG_TANG_DIEN_TICH_TOI_THIEU_M2` nhập vào vùng trần kề bên. Tool `ifc_get_space_geometry` không đọc playbook nên vẫn trả cả lỗ nhỏ.
  - `SpaceGeometry.ceiling_at(x, y)` và `ceiling_z_at(x, y)` cho vùng và cao độ tại một điểm. Hai cao độ chung `ceiling_z_m`, `slab_above_bottom_z_m` giữ nguyên cách tính; đi tuyến (§12) vẫn dùng chúng và **chưa** tránh thông tầng.
  - Giới hạn: phòng mà IFC vẽ một `IfcSpace` cao suốt hai tầng và không có sàn nào che một phần thì trần cao vẫn là `tran`.
- Tường bao: `IfcWall` có biểu diễn `Axis`, song song cạnh phòng, cạnh nằm trong bề dày tường (trục có thể là tim hoặc mặt). `Adjacency`: phòng cùng tầng ở **phía bên kia** cùng một tường và chồng đoạn dọc trục; `door_ids` = cửa đi trên tường chung đó.
- `GEOMETRY_MISSING` (warning) mang `data.missing` = `ceiling` | `shaft` | `walls`.
- Upload: kiểm tra header STEP, schema `IFC4`, có tầng và phòng **trước** khi tạo project (API trả 422 `{error: {code, message, details}}`). `file_id = uuid5(project_id, sha256)` → `ifc-files/{project_id}/architecture/{file_id}.ifc` tất định; upload lại cùng file → cùng `file_id`/`model_revision` (= SHA-256); file khác cho project đã có IFC → `VERSION_CONFLICT`.

### 9.4 Tool bảng hỏi

Module: `tools/phase0/questionnaire_*.py` (chuyển từ `tools/phase1/`). Catalog thiết bị cho bảng hỏi đọc từ **playbook Supabase** (`lop_phu_tai`, `lop_dau_cuoi`, `quy_tac_phong`) qua `PlaybookRepository`, **không** đọc file Excel.

#### `questionnaire_get_template` — system (API)

```python
# contracts/questionnaire.py
class QuestionnaireTemplateInput(Contract):
    model_revision: str


class RoomGroup(Contract):
    group_id: str
    space_type: str
    space_ids: list[GlobalId]
    suggested_device_options: list[str]  # load_class_id


class Question(Contract):
    question_id: str
    scope: Literal["building", "room_group", "room"]
    text: str
    answer_type: Literal["boolean", "integer", "number", "choice", "multi_choice", "text"]
    options: list[str] = Field(default_factory=list)
    required: bool


class QuestionnaireTemplate(Contract):
    model_revision: str
    playbook_revision: Sha256
    room_groups: list[RoomGroup]
    questions: list[Question]  # bắt buộc gồm "supply.phases", "supply.earthing_system"
    load_groups: list[dict[str, JsonValue]]
```

#### `questionnaire_create_custom_device` — system (API)

```python
class CustomDeviceInput(Contract):
    request_id: str
    name: str
    load_group: str | None = None
    p_w: Positive | None = None
    power_factor: float | None = Field(default=None, gt=0, le=1)
    phases: Literal[1, 3] = 1
    dedicated_circuit: bool | None = None


class CustomDeviceOutput(Contract):
    load_class_id: str  # sinh dạng "CUSTOM-<project>-<n>"
    item: dict[str, JsonValue]
```

#### `questionnaire_submit` — system (API)

```python
class Answer(Contract):
    question_id: str
    scope_id: str | None = None  # space_id hoặc group_id
    value: JsonValue


class QuestionnaireSubmitInput(Contract):
    model_revision: str
    expected_revision: int | None  # None khi nộp lần đầu
    answers: list[Answer]


class QuestionnaireSubmitOutput(Contract):
    revision: int
    supply_profile_id: str | None
    requirement_count: int
    issues: list[Issue]
```

#### `questionnaire_get_load_context` — agent + system

```python
class LoadContextInput(Contract):
    space_id: GlobalId | None = None


class LoadRequirement(Contract):
    requirement_id: str  # ổn định qua các revision
    space_id: GlobalId | None
    load_class_id: str
    count: int = Field(ge=1)
    p_w: float | None
    power_factor: float | None
    phases: Literal[1, 3]
    dedicated_circuit: bool | None
    hint: str | None


class LoadContext(Contract):
    status: Literal["ok", "partial", "missing"]
    questionnaire_revision: int
    model_revision: str
    supply: "SupplyAnswer"
    requirements: list[LoadRequirement]
    unknowns: list[MissingData]
    unallocated: list[LoadRequirement]  # yêu cầu cấp công trình chưa gắn phòng


class SupplyAnswer(Contract):
    phases: Literal[1, 3] | None
    earthing_system: Literal["TT", "TN-C-S", "TN-S"] | None
    supply_profile_id: str | None
```

**Hiện thực (F009)** — `contracts/questionnaire.py`, `database/questionnaire_store.py`, `tools/phase0/questionnaire_{get_template,create_custom_device,submit,get_load_context}.py`, API `api/routes/questionnaire.py` (`GET /template`, `POST /submit`, `POST /custom-devices`, `GET /load-context`):

- Câu hỏi: `supply.phases` (bắt buộc, `1`/`3`), `supply.earthing_system` (tùy chọn, có `unknown`), và `load.<load_class_id>` cho mỗi lớp phụ tải của snapshot (gồm `CUSTOM-*`). Câu trả lời `load.*`: số nguyên ≥ 0 hoặc `{count, p_w?, power_factor?, dedicated_circuit?, hint?}`; `scope_id` = `space_id`, `group_id` (áp cho mọi phòng trong nhóm) hoặc `None` (cấp công trình → `unallocated`).
- `RoomGroup`: nhóm theo `space_type`, nếu không có thì theo tên phòng IFC chuẩn hóa (bỏ số thứ tự). `QuestionnaireTemplate.current_revision` (bổ sung) = revision mới nhất để client gửi `expected_revision`; `LoadContext.playbook_revision` (bổ sung) = snapshot dùng khi nộp.
- `requirement_id = "REQ-" + sha256("<space_id|building>|<load_class_id>")[:16]` → ổn định qua revision. `p_w` không khai báo → `unknowns` (không lấy từ khoảng tham khảo). Lớp phụ tải thiếu `so_pha` → issue `PLAYBOOK_MISSING_DATA`, bỏ yêu cầu.
- `supply_profile_id`: dòng `nguon_cap` duy nhất khớp số pha (+ hệ nối đất); không duy nhất → `None` + `MissingData(field="supply.earthing_system", source="engineer")`. Orchestrator ghi `project_state.supply_profile_id` khi nộp thành công.
- Lỗi: thiếu nguồn cấp / câu trả lời sai → 422; sai `expected_revision` → 409 `VERSION_CONFLICT` (nộp lại đúng bài cũ là idempotent); sai `model_revision` → `STALE_SOURCE`. Thiết bị tùy chỉnh: `load_class_id = CUSTOM-<project>-<n>`, idempotent theo `request_id`.

**Phiếu khảo sát (F036, quyết định người dùng 2026-12-08)** — bảng hỏi hỏi **đúng** các thông tin của phiếu `Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx`: phần đầu phiếu, 23 mục I–VII (sheet 1, mỗi mục có "Trạng thái xác nhận" Đã chốt / Chưa rõ / Không áp dụng và "Ghi chú kỹ thuật") và bảng kê thiết bị theo từng phòng (sheet 2). Người dùng trả lời bằng lựa chọn hoặc số nguyên; chữ tự do chỉ ở phần đầu phiếu và cột ghi chú.

- **Dữ liệu phiếu trong playbook** (migration `20261208000000_questionnaire_survey.sql`, không đọc Excel lúc runtime): `muc_khao_sat` (nguyên văn phiếu), `cau_hoi_khao_sat` (câu con: `pham_vi` thong_tin_chung / cong_trinh / phong, `kieu_tra_loi`, min/max, `lop_phu_tai_ma`, `cong_suat_tu_cau_hoi`, `ghi_de_cho`, `hien_khi`), `lua_chon_khao_sat` (`cong_suat_w`, `so_pha`, `dien_tich_toi_da_m2`, `tu_khoa_phong`), `quy_tac_dien_san` (quy tắc điền sẵn từ IFC). Lớp phụ tải mới `TẢI-022..029`. Snapshot: `PlaybookSnapshot.survey_items / survey_questions / survey_options / prefill_rules` (`contracts/playbook.py`); trường rỗng không tính vào `playbook_revision` (`OPTIONAL_SNAPSHOT_FIELDS`) nên snapshot ghim trước F036 giữ nguyên hash và dùng bảng hỏi dạng cũ (`mode="legacy"`).
- **Điền sẵn từ IFC** (tất định, không gọi LLM): `ifc_engine/inventory.py::read_inventory()` → `ModelInventory` (phần tử trừ kết cấu/bao che, tầng, phòng chứa theo quan hệ `IfcSpace` hoặc điểm đặt trong đa giác phòng). `engines/questionnaire/prefill.py::compute_prefill()` áp `quy_tac_dien_san` theo `thu_tu`: so từ khóa không phân biệt hoa thường theo ranh giới chữ (trường có dấu so giữ dấu, trường ASCII so bỏ dấu), `tu_khoa_loai_tru`, mọi nhóm `nhom_tu_khoa` phải khớp trong phạm vi (cùng phòng với câu `phong`, toàn mô hình với câu cấp công trình). Cách điền: `chon`, `them`, `dem` (lấy max giữa quy tắc), `theo_phong`, `theo_dien_tich`, `phong_chua`, `so_tang`, `tong_dien_tich`, `ten_du_an`. Kết quả `Prefill` mang `source` `ifc` (thấy trực tiếp) / `inferred` (gợi ý — người dùng xác nhận), `option_sources`, `evidence` (GlobalId phần tử/phòng).
- **Template** (`mode="survey"`): `sections` (mục + câu cấp công trình + cột/lựa chọn bảng kê thuộc mục), `header_question_ids`, `room_question_ids`, `rooms` (bảng kê theo tầng), `prefill`, `statuses`. `Question` bổ sung `item_no`, `column`, `unit`, `min_value`, `max_value`, `choices`, `show_if`, `order`; `answer_type` thêm `count_by_option`, `date`, `space`; `scope` thêm `header`. API `GET /template` nhận kiểm kê qua `resolve_inventory` (cache theo `model_revision` trong `api/app.py`).
- **Nộp** (`engines/questionnaire/survey.py`): `normalize_answer()` kiểm kiểu/lựa chọn/khoảng/phạm vi (sai → 422); câu đang ẩn theo `show_if` bị bỏ; `status.<mục>` ∈ 3 trạng thái, `note.<mục>` ≤ 500 ký tự. `survey_loads()`: câu số lượng có `lop_phu_tai_ma` → `LoadRequirement` (công suất theo lựa chọn của `cong_suat_tu_cau_hoi` cùng phòng); lựa chọn có `lop_phu_tai_ma` → yêu cầu 1 hoặc theo số đếm; `ghi_de_cho` ghi đè công suất (đơn vị kW/W hoặc `cong_suat_w`) / số pha của lựa chọn đích, đích chưa có ở phòng nào mà có công suất → `unallocated`; mục "Không áp dụng" bỏ yêu cầu của mục; mục chưa chốt → `MissingData(entity_type="survey_item")` (vẫn nộp được). `requirement_id = REQ-sha256("<phòng|building>|<lớp>#<câu>:<lựa chọn>")`. Context lưu thêm `survey` (answers, item_status, notes, summary) → `LoadContext.survey`.
- Điện nhẹ, nối đất, chống sét, vật tư, hồ sơ: chỉ lưu câu trả lời (chưa có phase thiết kế). Câu `supply.phases` / `supply.earthing_system` giữ nguyên id và logic chọn `supply_profile_id`.
- Frontend: `api/static/questionnaire.js` (`renderSurvey()`, logic thuần `createState/derivedStatus/progress/buildAnswers`): nhãn "Từ IFC" / "Gợi ý" (✓ để xác nhận), trạng thái mục tự suy (gợi ý chưa xác nhận không tính là đã chốt) hoặc chọn tay, khối "Tổng hợp tiến độ khảo sát", nộp lại mở bản đã nộp gần nhất (`GET /load-context` → `survey`).
- **Nháp từ chat (M04, docs/mcp-architecture.md §5):** host AI lưu câu trả lời vào `questionnaire_drafts` (`questionnaire_save_draft`), không nộp. Workbench `GET /questionnaire/draft?model_revision=` trả nháp và `current` (nháp lưu sau lần nộp mới nhất, trên đúng IFC hiện tại); `createState(template, submitted, draft)` nạp theo thứ tự điền sẵn < bản đã nộp < nháp, nhãn "Từ AI"; kỹ sư sửa giá trị từ IFC hoặc từ AI → nhãn "Kỹ sư sửa". Nộp vẫn là `POST /submit` (đúng đường kiểm tra cũ); revision tăng nên nháp cũ tự hết hiệu lực, không cần xóa.

---

## 10. Phase 1 — Đặt thiết bị

### 10.1 Quy trình

> Từ M12: bước 1–2 được thay bằng một lượt chạy 4 engine, xem §10.14.

1. Orchestrator ghim `SourceRefs` (model, questionnaire, playbook), chạy Agent stage `devices`.
2. `RoomTools.seed_devices()` chạy 4 engine cho cả nhà, sinh điểm chờ, kiểm tra và lưu một version (§10.14). Host AI chỉ đọc kết quả, giải thích và sửa nhỏ đèn/công tắc.
3. Kỹ sư review: sửa qua `placement_modify_draft` (API), duyệt.
4. Orchestrator: `APPLYING_DEVICES` → sinh `layer_devices` → cập nhật working model → `DEVICES_APPROVED`.

### 10.2 Payload

```python
# contracts/placement.py
DeviceType = Literal["outlet", "light", "switch", "junction_box", "appliance", "isolator"]


class Orientation(Contract):
    yaw_deg: float  # quay quanh trục Z thế giới


class PlacedDevice(Contract):
    device_id: str  # UUID ổn định
    proposed_id: str  # id Agent đặt trong một plan, giữ ổn định giữa các lần lưu
    ifc_global_id: GlobalId  # tất định từ device_id
    device_type: DeviceType
    ifc_class: str  # IfcOutlet | IfcLightFixture | IfcSwitchingDevice | ...
    space_id: GlobalId
    storey_id: GlobalId
    host_id: GlobalId  # tường/sàn/trần gắn thiết bị
    position_m: Point3
    orientation: Orientation
    mounting_height_m: float  # so với sàn hoàn thiện
    requirement_id: str | None  # liên kết yêu cầu questionnaire
    load_class_id: str | None  # None với thiết bị không tiêu thụ (công tắc)
    terminal_class_id: str | None
    p_w: float | None  # công suất đặt
    power_factor: float | None
    phases_required: Literal[1, 3] = 1
    requires_supply: bool  # False với công tắc
    controls_device_ids: list[str] = Field(default_factory=list)  # công tắc → đèn
    dedicated_circuit: bool | None = None
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)
    meta: EntityMeta


class PlacementPayload(Contract):
    schema_version: Literal[2] = 2
    devices: list[PlacedDevice] = Field(max_length=2000)
    removed_ids: list[str] = Field(default_factory=list)  # F047: proposed_id kỹ sư đã xóa
    agent_removed_ids: list[str] = []  # M25: phần của removed_ids do Agent xóa
    # F051: requirement_id → lý do engine không đặt được
    unplaced: dict[str, str] = Field(default_factory=dict)
```

### 10.3 Tool

#### Tool tra playbook — agent

Module: `tools/phase1/playbook_tools.py` (tách từ `tools/ifc_read.py`). Đọc qua `PlaybookRepository` đã ghim revision.

| Tool | Input | Output |
|---|---|---|
| `playbook_query_devices` | `space_type: str`, `query: str \| None` | `list[DeviceSuggestion]` |
| `playbook_get_load_class` | `space_type: str`, `device_category: str` | `LoadClass` |
| `playbook_get_terminal_class` | `load_class_id: str`, `connection_requirements: dict` | `TerminalClass` |
| `playbook_get_object_rules` | `space_type: str \| None`, `ifc_class: str \| None` | `list[ObjectRule]` |

```python
# contracts/playbook.py (phần Phase 1)
class DeviceSuggestion(Contract):
    load_class_id: str
    name: str
    typical_count_rule: str | None
    placement_rule: str | None
    mounting_height_m: float | None
    verification_status: str


class LoadClass(Contract):
    load_class_id: str  # lop_phu_tai.ma_lop_phu_tai
    name: str
    load_group: str
    p_min_w: float | None
    p_max_w: float | None
    demand_factor: float | None  # None → phải lấy từ quy_tac_phan_mach / kỹ sư
    power_factor: float | None
    source: str | None
    verification_status: str


class TerminalClass(Contract):
    terminal_class_id: str  # lop_dau_cuoi.ma_lop_dau_cuoi
    name: str
    load_class_id: str
    supply_type: str
    circuit_group: str  # khóa nối sang quy_tac_phan_mach
    connection_point: str
    applicable_spaces: str | None
    voltage_drop_limit_pct: float | None
    verification_status: str


class ObjectRule(Contract):
    rule_id: str
    name: str
    ifc_field: str
    keywords: list[str]
    match_method: str
    terminal_class_id: str | None
    extra_condition: str | None
    warning_action: str | None
```

#### `ifc_get_placement_context` — agent

```python
class PlacementContextInput(Contract):
    space_id: GlobalId


class PlacementContext(Contract):
    space: Space
    geometry: SpaceGeometry
    openings: list[Opening]
    candidate_hosts: list[WallFace]
    existing_devices: list[PlacedDevice]  # đã có trong draft/approved
    furniture_hints: list[ElementRef]  # IfcFurniture nếu có
```

Tool MCP cùng tên có thêm `compact` (chỉ tường, cửa, nội thất) và chạy được khi `devices` `in_review`: `docs/mcp-architecture.md` §5.

#### `ifc_list_placed_devices` — agent

Input: `storey_id: GlobalId | None`, `space_id: GlobalId | None`, `offset`, `limit`. Output: `list[PlacedDevice]` + `Page` (từ approved layer hoặc draft hiện tại, có trường `source: "draft" | "approved"`).

#### `placement_validate` — agent (đổi tên từ `engine_validate_placements`)

```python
class PlacementValidateInput(Contract):
    proposals: list["PlacementProposal"] = Field(max_length=2000)
    rules: dict[str, JsonValue] = Field(default_factory=dict)  # ví dụ {"min_separation_m": 0.15}


class PlacementProposal(Contract):
    proposed_id: str
    device_type: DeviceType
    space_id: GlobalId
    host_id: GlobalId
    position: Point3
    orientation: Orientation | None = None
    load_class_id: str | None = None
    terminal_class_id: str | None = None
    requirement_id: str | None = None
    controls: list[str] = Field(default_factory=list)  # proposed_id của đèn mà công tắc điều khiển
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)
```

Output: `ValidationReport`. Kiểm tra: điểm nằm trong phòng, gắn đúng mặt host, không trùng cửa/cửa sổ, khoảng cách tối thiểu, cao độ theo `quy_tac_phong`, mọi yêu cầu questionnaire đã có thiết bị.

#### `placement_save_draft` — agent

Input: `proposals: list[PlacementProposal]` (**toàn bộ** phương án; thiết bị cũ bị bỏ ra nghĩa là xóa), `request_id: str`. Output: `SaveDraftOutput`. Backend tự kiểm tra lại, gán `device_id` (giữ nguyên theo `proposed_id`), tính `meta`.

#### `placement_get_draft` / `placement_modify_draft` — agent + API

Theo mẫu §8.3, §8.4 (`section="devices"`).

#### `calc_preliminary_load` — agent

```python
class PreliminaryLoadInput(Contract):
    scope_type: Literal["room", "floor", "zone", "building"]
    scope_id: str | None = None


class PreliminaryLoadOutput(Contract):
    scope_type: str
    scope_id: str | None
    p_installed_w: float | None
    p_demand_w: float | None
    s_demand_va: float | None
    by_load_class: list[dict[str, JsonValue]]
    unknown_loads: list[MissingData]
```

Đọc lớp phụ tải từ playbook Supabase (bỏ `PLAYBOOK_PATH`).

#### `placement_apply` — system

Gọi khi duyệt: sinh `layer_devices` (`ifc_engine/writers/devices.py`), kiểm tra từng thiết bị (`verify_device`), upload, gọi `design_finalize_done`, làm mới working model. Idempotent.

```python
class ApplyOutput(Contract):
    stage: Stage
    plan_id: str
    version: int
    layer_file_id: str | None
    working_model_file_id: str | None
    created: int
    updated: int
    removed: int
    issues: list[Issue]
```

---

### 10.4 Hiện thực (F010, F011)

- **Cao độ lắp đặt theo loại thiết bị** (quyết định người dùng 2026-12-01): bảng playbook `quy_tac_cao_do_lap_dat` (migration `20261202000003_mounting_heights.sql`) → `PlaybookSnapshot.mounting_rules: list[MountingHeightRule]`. Chọn quy tắc cụ thể nhất (loại thiết bị + lớp đầu cuối + loại phòng) bằng `engines/validation/placements.py::select_mounting_rule`. `vi_tri_lap`: `tuong` (z = sàn + `cao_do_lap_dat_m`), `tran` (z = mặt che ngay phía trên thiết bị, M19; không có vùng trần thì `ceiling_z_m`, rồi `slab_above_bottom_z_m`), `san`. Dung sai và kích thước khối biểu diễn IFC cũng lấy từ bảng này. `quy_tac_phong.cao_do_lap_dat_m` chỉ còn là dữ liệu tham khảo. Tool agent mới `playbook_get_mounting_rule` (có trong `TOOLSETS[devices]`).
- Contract `contracts/placement.py`: bổ sung so với §10.2 — `Orientation.yaw_deg` mặc định 0; `PlacementContext.ceiling_host_ids` (trần/sàn trên làm host cho thiết bị gắn trần); `ListedDevice{source, device}` cho `ifc_list_placed_devices`; `DEVICE_IFC_CLASS`, `EDITABLE_DEVICE_FIELDS`.
- Tool: `tools/phase1/playbook_tools.py` (`PlaybookPhase1Tools`), `placement_context.py`, `placement_drafts.py` (`PlacementService`: `placement_validate`, `placement_save_draft(proposals, request_id)`, `placement_get_draft`, `placement_modify_draft`, `calc_preliminary_load`), `placement_apply.py` (system). Engine thuần `engines/validation/placements.py`, `engines/load/preliminary.py`.
- `device_id = uuid5(project_id, "devices", proposed_id)` (ổn định giữa các lần lưu); `ifc_global_id = deterministic_global_id(project_id, "devices", device_id, "element")`. `p_w`, `power_factor`, `phases_required` lấy từ yêu cầu bảng hỏi (`requirement_id`), không có thì từ `LoadClass`.
- Khóa trường: kỹ sư `set` qua `POST /projects/{id}/stages/{stage}/draft/operations` (§8.3) → `meta.locked_fields += path`, `origin="engineer"`; Agent `set`/`remove`/lưu toàn bộ làm đổi trường khóa hoặc xóa thiết bị có trường khóa → `LOCK_CONFLICT`; `lock` chỉ kỹ sư, Agent chỉ `unlock` khóa của mình (M25).
- Kiểm tra (`placement_validate` và mỗi lần lưu): trong phòng (dung sai hình học 0,05 m), host là tường bao (điểm trong bề dày tường) hoặc trần/sàn trên, cao độ ± dung sai quy tắc, không trùng hộp bao cửa đi/cửa sổ, công tắc chỉ điều khiển đèn, `requirement_id` tồn tại → `PLACEMENT_INVALID` (error); khoảng cách tối thiểu (khi có `rules.min_separation_m`) → `PLACEMENT_INVALID` (warning); yêu cầu chưa đủ thiết bị → `REQUIREMENT_UNPLACED` (warning); quy tắc playbook chưa phê duyệt → `PLAYBOOK_UNVERIFIED`; thiếu quy tắc → `PLAYBOOK_MISSING_DATA`.
- Apply (`DevicesApplier` → `placement_apply`): `ifc_engine/layers.py::build_layer` → `ifc-files/{project_id}/layers/devices/{plan_id}-v{version}.ifc` (`project_files.file_kind = layer_devices`), `ifc_engine/merger.py::merge_layers` → working model `{project_id}/working/devices-{plan_id}-v{version}.ifc` (`working_model`), `ifc_engine/validator.py::validate_model`; `file_id = uuid5(project, kind, plan, version)`; RPC `design_finalize_done` nhận artifact `ifc_layer`. `GET /projects/{id}/ifc` trả working model mới nhất.
- Đã xóa code Phase 1 cũ: `tools/{ifc_write,validation,calculation,playbook,ifcmcp_read}.py`, cầu nối `phien_ban_phuong_an_bo_tri`/`legacy_plan_id`. Còn lại vì code Phase 2/3 cũ import: `tools/ifc_read.py` (bởi `tools/panel_calc.py`), `tools/calc_preliminary_load.py` (bởi `tools/panel_*`), `ifc_engine/writer.py` (bởi `tools/routing.py`) — dọn ở F017/F032.

### 10.5 Tính toán chiếu sáng (F038)

- Playbook (migration `20261210000000_lighting_design.sql`, giả định MVP `Cần xác minh`, `docs/playbook-assumptions.md`): `tieu_chuan_chieu_sang` (độ rọi `do_roi_lux`, độ cao mặt làm việc, hệ số suy giảm MF, LPD tối đa, đèn mặc định; nhận diện phòng bằng từ khóa không dấu khớp theo **từ** trên Name/LongName `IfcSpace`, theo `uu_tien`; một dòng `mac_dinh`), `den_chieu_sang` (P, Φ, kiểu phân bố, SHR), `he_so_su_dung_den` (U theo kiểu phân bố và chỉ số phòng K). Snapshot: `lighting_standards`, `luminaires`, `utilization_factors` (thuộc `OPTIONAL_SNAPSHOT_FIELDS`: snapshot cũ giữ nguyên hash).
- Engine `engines/lighting/lumen.py::compute_room_lighting()` (thuần, tất định): a, b = cạnh hình chữ nhật bao nhỏ nhất của mặt bằng; h = trần (hoặc đáy sàn trên) − sàn − mặt làm việc; K = a·b/(h·(a+b)); U nội suy tuyến tính (ngoài bảng → giá trị biên + cảnh báo `PLAYBOOK_MISSING_DATA`); N = ⌈E·A/(U·MF·Φ)⌉ (A = diện tích đa giác); lưới n_a×n_b cân bằng độ lệch khoảng cách và số đèn thừa (`grid_shape`), tâm đèn trên trần, bỏ điểm rơi ngoài phòng (phòng chữ L). Kết quả `contracts/lighting.py::RoomLighting` (E đạt, W, W/m², khoảng cách, điểm). Cảnh báo `LIGHTING_BELOW_TARGET`, `LIGHTING_LPD_EXCEEDED`, `LIGHTING_SPACING_EXCEEDED`, `PLAYBOOK_UNVERIFIED`; thiếu bảng/đèn/hệ số → `PLAYBOOK_MISSING_DATA` (tool trả `blocked`).
- Tool `tools/phase1/lighting_tools.py::LightingTools.lighting_calculate_room` (đăng ký trong registry devices, không nằm trong toolset gọn; kết quả cũng có trong brief §10.7). Đèn đặt theo slot `L*` = điểm lưới, host = trần/sàn trên đầu tiên.
- (M19) **Thông tầng:** engine chỉ tính và đặt đèn trên phần có trần của tầng (`engines/ceiling.py::mounting_area`), cao độ và host lấy theo vùng trần ngay phía trên từng đèn, tâm đèn cách mép thông tầng `BO_TRI_DEN_CACH_VACH_M`. Phần thông tầng/hở trời để trống kèm `LIGHTING_VOID_UNLIT`; `RoomLighting.area_m2` là phần được tính, `void_area_m2` là phần để trống. Máy gắn trần (quạt hút…) và điểm chờ gắn trần cũng chỉ đặt theo vùng trần. `placement_validate` báo lỗi `placement.ceiling` khi thiết bị gắn trần nằm trong thông tầng mà không chạm mặt che thật, kể cả thiết bị kỹ sư tự thêm. Đèn hắt tường và đèn thả cho thông tầng chưa có (chờ người dùng chốt số liệu).
- (F041) Đèn mang kết quả tính: `den_chieu_sang.ma_lop_dau_cuoi` (migration `20261211000000`, snapshot `Luminaire.terminal_class_id`; trường thêm sau, None ở mọi đèn thì bỏ khỏi hash — `OPTIONAL_ITEM_FIELDS`). Mọi item `type="light"` của `placement_upsert_room` nhận `terminal_class_id` (nếu Agent không ghi `tc`), `rule_ids` = `RoomLighting.rule_ids`, `properties.luminaire = {id, name, power_w, flux_lm, standard_id, required_lux}`. `PlacementService.build_device()`: đèn không có yêu cầu bảng hỏi lấy `p_w` = `den_chieu_sang.cong_suat_w` theo `properties.luminaire.id` (tra snapshot, không tin giá trị trong properties), `load_class_id` = `lop_dau_cuoi.lop_phu_tai_ma` của lớp đầu cuối. Đèn chưa nối lớp đầu cuối → `notes` của brief có `PLAYBOOK_MISSING_DATA`.

### 10.6 Điểm chờ (F039)

- Điểm chờ = `PlacedDevice` `device_type="junction_box"` (`IfcJunctionBox`) mang `properties.terminal_point = {serves, source: "ifc"|"agent"}`, `proposed_id = "tp-<id thiết bị>"` (id thiết bị tất định), `meta.origin="rule"`. Điểm chờ mang lớp tải của lớp đầu cuối (`requires_supply=True`); `appliance` có `terminal_class_id` được cấp qua điểm chờ nên `requires_supply=False` (`placement_drafts.requires_supply()`) — tải không bị tính hai lần.
- Thiết bị cần điểm chờ: phần tử IFC kiến trúc khớp `quy_tac_doi_tuong` (từ khóa trên Name/ObjectType/tên kiểu, `ifc_engine/inventory.py::positioned_elements` cho điểm đặt) **có quy tắc cao độ riêng cho junction_box** theo lớp đầu cuối (migration `20261210000001_terminal_points.sql`: ĐIỂM-006..013); đèn/công tắc/ổ cắm không có dòng nên không sinh. Và mọi `appliance` Agent/kỹ sư đặt (U6).
- `engines/terminals/points.py`: `match_ifc_equipment`, `agent_equipment`, `place_terminal_points` (tường bao gần nhất, điểm chiếu vuông góc, cao độ theo quy tắc), `check_terminal_points` (mỗi thiết bị đúng một điểm chờ, `TERMINAL_POINT_MISSING`). `PlacementService._save()` luôn sinh lại điểm chờ (`with_terminal_points`, tất định, giữ điểm chờ có trường kỹ sư đã khóa); `validation()` thêm kiểm tra điểm chờ.

### 10.7 Tool Phase 1 tiết kiệm token (F040)

> **Đã gỡ ở M12** (§10.14): `devices_get_room_brief`, `placement_upsert_room`, `RoomBrief`, `RoomItem`, `PlacementService.upsert_room()`, `RoomTools.save_room()` không còn trong code. `TOOLSETS[devices]` còn `placement_get_draft`, `placement_modify_draft`, `ifc_get_placement_context` + 2 tool pipeline. Các câu nhắc tới chúng ở §10.5–§10.13 chỉ là lịch sử.

- `TOOLSETS[devices]` = `devices_get_room_brief`, `placement_upsert_room`, `placement_get_draft`, `placement_modify_draft`, `ifc_get_placement_context` + `pipeline_get_status`, `pipeline_propose_change` (7 tool; trước F040 là 22 tool). Hướng dẫn: `plugin/skills/design-devices/SKILL.md`; ngữ cảnh `workflow/briefs.py::device_brief()` với `room_index(service)` chỉ có danh sách phòng gọn `[space_id, tên, tầng, m², số yêu cầu]`.
- `tools/phase1/room_tools.py::RoomTools.devices_get_room_brief(space_id)` → `RoomBrief`: tường `W1..` [dài, ngoài nhà], cửa `D*`/cửa sổ `N*` dạng `"W2@a-b"`, chiếu sáng (§10.5), slot `S*` (công tắc hai bên cửa đi), `O*` (ổ cắm dọc tường, bước/khoảng cách góc từ `tham_so_thiet_ke` nhóm `bo_tri`, migration `20261210000002`), `L*` (đèn), yêu cầu bảng hỏi của phòng (gợi ý `tc`), thiết bị kiến trúc có điểm chờ, thiết bị đang có (trường khóa). Slot do `engines/devices/slots.py` sinh: chỉ đoạn tường giáp phòng (`faces_room`), vị trí chiếu lên mặt tường trong phòng (`wall_point`).
- `placement_upsert_room(space_id, items, request_id)`: item `RoomItem` {type, slot | wall "W2@1.25" | host+pos, id?, tc?, req?, load?, ctl?}; cao độ từ `quy_tac_cao_do_lap_dat`; công tắc mặc định điều khiển mọi đèn trong lần lưu. `PlacementService.upsert_room()` thay thiết bị của phòng, **giữ phòng khác**, kiểm tra khóa trên thiết bị của phòng (`LOCK_CONFLICT`), sinh lại điểm chờ, lưu version mới qua `design_save_revision` (idempotent theo `request_id`). Kết quả `RoomSaveOutput` chỉ có issue của phòng; `PLAYBOOK_UNVERIFIED` chỉ đếm.

### 10.8 Tên thiết bị (F042)

- `PlacedDevice.name` (tùy chọn, draft cũ `None`; nằm trong `EDITABLE_DEVICE_FIELDS`, kỹ sư sửa → khóa `name`). `PlacementProposal.name`/`RoomItem.name`: tên gốc ngắn do Agent/API ghi (lưu ở `properties.name_base`), không ghi số thứ tự.
- `engines/devices/names.py::assign_names()` chạy trong mọi lần lưu (`PlacementService.with_names()`, sau `with_terminal_points()`): tên gốc = `properties.name_base` → (đèn) `den_chieu_sang.ten` theo `properties.luminaire.id` → `lop_phu_tai.ten` / `lop_dau_cuoi.ten` → nhãn loại; điểm chờ = "Điểm chờ – <tên thiết bị được cấp>" (thiết bị Agent đặt hoặc Name phần tử IFC). Trùng tên gốc trong cùng phòng → thêm số 1, 2, … theo `proposed_id` (sắp tự nhiên); chỉ một → không số. Tên kỹ sư đã khóa giữ nguyên (`_carry_meta` mang tên cũ sang).
- IFC layer: `Name` = `device.name` (`ifc_engine/writers/devices.py`); mặt bằng: `api/static/ui.js::deviceName()` (draft cũ → nhãn loại).

### 10.9 Ứng viên ổ cắm (F044)

Nguyên tắc: **engine sinh vị trí hợp lệ, LLM chọn** (từ F045, ổ theo nội thất do engine đặt — §10.10; ứng viên `O*` dùng để bù). Engine không đoán ý đồ (đầu giường, TV...), chỉ đảm bảo mọi ứng viên đặt được và gắn tag mô tả để LLM chọn theo ngữ cảnh phòng.

- Engine `engines/devices/outlet_candidates.py::outlet_candidates()` (thuần, tất định) → `contracts/placement.py::OutletCandidates` gồm `kept: list[OutletCandidate]` (nhãn `O*`, `wall_ref` "W2@1.20", x/y, `tags`) và `rejected: list[RejectedCandidate]` (vị trí + `reason`).
  1. Điểm thử trên đoạn tường giáp phòng (`room_segment`: hình chiếu các đỉnh mặt bằng sát tường; tường dài chạy qua nhiều phòng chỉ lấy đoạn của phòng): lưới bước `BO_TRI_O_CAM_LUOI_M` + điểm neo (sát hai góc, giữa đoạn, hai bên mỗi cửa đi/cửa sổ thấp ngay ngoài vùng chặn, giữa cửa sổ cao, hai bên thiết bị cố định IFC gần tường). Điểm không giáp phòng (`faces_room`) bỏ qua, không tính là bị loại.
  2. Lọc cứng, lý do loại: `goc` (cách đầu đoạn giáp phòng < `BO_TRI_CACH_GOC_M`), `cua_di` (trong khuôn cửa ± `BO_TRI_O_CAM_CACH_MEP_CUA_M`), `canh_cua` (vùng cánh cửa: mỗi phía cửa đi một đoạn bằng bề rộng cửa — reader chưa đọc hướng mở nên chặn **cả hai phía**), `cua_so` (cửa sổ có đáy thấp hơn đỉnh ổ cắm, ± mép), `gan_thiet_bi` (cách thiết bị cố định IFC < `BO_TRI_O_CAM_CACH_THIET_BI_M`).
  3. Gộp điểm giữ cách nhau < một bước lưới (ưu tiên điểm neo), trong từng tường rồi theo khoảng cách thực giữa mọi tường (IFC có thể tách một tường thành nhiều đoạn thẳng hàng/chồng nhau); mỗi tường tối đa `BO_TRI_O_CAM_TOI_DA_MOI_TUONG` ứng viên (giữ điểm neo, rải đều điểm lưới); phần vượt → `vuot_so_luong`.
  4. Tag (ngắn, cho LLM; không có vector số): `ngoai`/`trong` (tường ngoài nhà), `goc` (gần góc), `giua` (giữa tường), `canh_D1`/`canh_N1` (cách hộp bao cửa < `BO_TRI_O_CAM_GAN_M`), `duoi_N1` (dưới cửa sổ cao cùng tường), `doi_N1` (tường song song đối diện cửa sổ N1, hình chiếu rơi vào cửa sổ), `canh_<tên thiết bị>`.
- Tham số giả định nhóm `bo_tri` (migration `20261212000000_outlet_candidate_params.sql`, `Cần xác minh`; chưa có IFC điện mẫu để đo độ phủ). Thiếu tham số → `notes` có `PLAYBOOK_MISSING_DATA`, không sinh `O*`. Phòng không đọc được tường → `notes` ghi `GEOMETRY_MISSING` (không im lặng).
- Brief (§10.7): `slots` giữ vị trí `"W2@1.20"` (để `placement_upsert_room` dùng), thêm `slot_tags` `{"O3": "trong|goc|canh_D1"}` (prompt `phase_devices.py` giải thích tag). `RoomTools.outlet_candidates()` cache theo phòng, dùng chung cho brief, lưu và chế độ dev. `BO_TRI_O_CAM_BUOC_M` không còn dùng cho ổ cắm (giữ trong playbook).
- Chế độ dev xem ứng viên (`/dev/devices/*`) và script vẽ SVG đã xóa khi chuyển sang MCP (2026-12-16).
- Còn lại (giai đoạn sau): reader đọc hướng mở/bản lề cửa (`IfcDoor.OperationType`, hướng đặt), thiếu thì log `warning` (GlobalId, trường thiếu); đo độ phủ khi có IFC điện mẫu và chọn lại tham số.

### 10.10 Ổ cắm theo nội thất và quy tắc phòng (F045)

Nguyên tắc (thay §10.9 cho ổ cắm): **engine quyết định, LLM xử lý ngoại lệ**. Engine đặt ổ theo nội thất đọc từ IFC và quy tắc loại phòng; ứng viên `O*` của F044 dùng để bù cho đủ số ổ và là lựa chọn của LLM khi engine không đặt được.

- Playbook (migration `20261213000000_outlet_furniture_rules.sql`, `Cần xác minh` trừ khi ghi khác):
  - `nhan_dien_noi_that` → `FurnitureRule`: loại nội thất theo từ khóa (bỏ dấu, nguyên từ, tách CamelCase), `uu_tien`, tham số khoảng cách (chậu rửa/bếp nấu), `vung_tam` (`bon_tam`, `sen_khong_khay`), `cao_chan_tuong` (tủ lạnh, tủ quần áo che kín tường).
  - `quy_tac_o_cam_phong` → `OutletRoomRule`: loại phòng theo từ khóa, số ổ tối thiểu/mục tiêu, lớp đầu cuối, chống nước, `cao_do_o_chung_m` (cao độ ổ bổ sung; WC/ban công/gara 1,2 m).
  - `quy_tac_o_cam` → `OutletRule`: theo loại nội thất (+ loại phòng tuỳ chọn): `bo_tri` (`hai_ben`/`mot_ben`/`giua`), `canh_tua` (`ngan`/`dai`/`gan_nhat`), `lech_m`, `cao_do_m`, ổ đơn/đôi, chống nước, mạch riêng, `bo_qua_khoang_cach` (ổ hút mùi trên cao).
  - Tham số `BO_TRI_O_CAM_CACH_CHAU_RUA_M` 0,6, `_CACH_BEP_NAU_M` 0,5, `_VUNG_2_M` 0,6 (QCVN 12:2014/BXD), `_VUNG_1_SEN_M` 1,2 (TCVN 7447-7-701), `_MAN_CHE_DUOI_M` 1,5, `_SAT_TUONG_M` 0,4, `_DICH_TOI_DA_M` 1,0.
- Đọc IFC: `ifc_engine/furniture.py::read_furniture()` → `FurnitureItem` (dấu chân = hình chữ nhật xoay nhỏ nhất, phòng chứa). Chỉ dựng hình học cho phần tử khớp quy tắc hoặc thuộc `IfcFurniture`/`IfcFurnishingElement`/`IfcSystemFurnitureElement` (`engines/devices/furniture.py::accepts()`).
- Engine `engines/devices/outlet_plan.py::plan_room_outlets()` (thuần, tất định) → `OutletPlan` (`outlets: PlannedOutlet` nhãn `A*`, `unplaced: UnplacedOutlet` + lý do, `notes`):
  1. Khớp quy tắc phòng (`match_room_rule`, mặc định khi không khớp); `OCP-KHONG` → 0 ổ.
  2. Mỗi nội thất có quy tắc: tìm cạnh tựa tường (`against_wall`, cách ≤ dày tường + `SAT_TUONG`), điểm neo theo `bo_tri`, dò ra hai phía tới `DICH_TOI_DA`; không được thì dò mọi tường của phòng trong bán kính `DICH_TOI_DA` (`solve_any`).
  3. Vị trí hợp lệ = lọc F044 (`site_reason`: góc, cửa, cửa sổ, thiết bị) + vùng ướt (`vung_tam`: bồn tắm 0,6 m, sen không khay 1,2 m) + khoảng cách chậu rửa/bếp nấu + không sau nội thất cao (`sau_noi_that`) + không trùng ổ đã đặt. Lý do không đặt: `khong_sat_tuong`, `vung_tam`, `cach_chau_rua`, `cach_bep`, `sau_noi_that`, `goc`...
  4. Bù tới `so_o_muc_tieu` bằng ứng viên F044 (ưu tiên tag cửa, rồi điểm xa ổ đã có nhất), không đặt sau bất kỳ nội thất nào sát tường; dưới `so_o_toi_thieu` → note `OUTLET_MIN_COUNT`.
  5. `shutter` = cao độ < `MAN_CHE_DUOI` (QCVN 12). Thiếu quy tắc/tham số → `notes` `PLAYBOOK_MISSING_DATA`, không sinh `A*`.
- Tool (`tools/phase1/room_tools.py`): `RoomTools.outlet_plan()` cache theo phòng; brief thêm `outlets_auto` (`{"A1": "W2@1.20 h0.65 dau_giuong doi"}`) và `outlets_missing`; `placement_upsert_room(..., auto_outlets=True, skip_outlets=[...])` tự thêm ổ `A*` (`proposed_id = "{space_id}:A*"`, `properties.outlet` = rule, room_rule, purpose, socket, waterproof, shutter, dedicated, furniture; `rule_ids` = [rule, room_rule]); ổ khóa được giữ. Prompt `phase_devices.py`: LLM không thêm lại `A*`, chỉ bù `outlets_missing`/`req`.
- Validator (`engines/validation/placements.py`): cao độ kỳ vọng của ổ có `properties.outlet.rule` = `cao_do_m` của quy tắc; ổ bổ sung = `cao_do_o_chung_m` của quy tắc phòng (nếu có).
- Còn lại: hướng mở cửa (§10.9), kệ TV kê cách tường (ctr.ifc: `khong_sat_tuong`; F046 nới bằng `CACH_TUONG_TOI_DA` 1,2 m), sen tắm trong WC nhỏ chiếm cả phòng (`vung_tam` → `OUTLET_MIN_COUNT`, kỹ sư quyết định), thời gian đọc cửa của reader (~10 s/phòng trên ctr.ifc, `BuildingReader.openings()`).

### 10.11 Ổ cắm không qua LLM; kỹ sư thêm ổ trên mặt bằng (F046)

Quyết định người dùng 2026-12-15 (thay phần "LLM xử lý ngoại lệ" của §10.10): **Agent không đặt, sửa hay xóa ổ cắm** (M25 thay từ 2026-12-23: Agent sửa được mọi thiết bị trên bản nháp engine, §5.2). Ổ cắm = ổ engine đặt (`A*`, §10.10) + ổ kỹ sư thêm/sửa trên mặt bằng. Lý do: LLM thiếu vị trí nội thất và không biết ổ nào trong draft đã phục vụ mục thiếu → đặt lặp/sai chỗ (ctr.ifc test4: 4 ổ `O*` cho cùng kệ TV qua hai lần chạy, `O12` trùng `A2`).

- **Seed trước Agent**: `DevicesRunner` gọi `RoomTools.seed_devices()` → `PlacementService.replace_engine_devices()` (một version, từ F051 gồm cả thiết bị §10.13, revision `created_by=system`, ổ engine `meta.origin="rule"`): thay toàn bộ ổ cắm của draft bằng ổ `A*` của mọi phòng + ổ kỹ sư đã thêm/khóa (`RoomTools.kept_outlets()`); ổ Agent đặt theo slot `O*` ở draft cũ bị bỏ. Ổ khóa không được đổi/xóa (`LOCK_CONFLICT`).
- **Agent**: skill `design-devices` cấm ổ cắm. Brief (`devices_get_room_brief`) không còn slot `O*`, `slot_tags`, `outlets_auto`, `outlets_missing`, yêu cầu loại ổ cắm, ổ cắm trong `existing`. `placement_upsert_room(space_id, items, request_id)` từ chối item `type="outlet"`, luôn giữ ổ `A*` + ổ kỹ sư của phòng (`RoomTools.save_room()`), không trả issue của ổ cắm/yêu cầu loại ổ cắm. `placement_modify_draft` của Agent không được `add`/`set`/`remove` ổ cắm (`NO_AGENT_DEVICES`; kiểm tra khóa vẫn báo `LOCK_CONFLICT` trước). `room_index` không đếm yêu cầu loại ổ cắm.
- **Yêu cầu loại ổ cắm** (`RoomTools.outlet_requirement_ids()`): mọi `lop_dau_cuoi` của lớp tải có `diem_dau_noi` bắt đầu "Ổ cắm" (ổ chung, ổ bếp, máy giặt/máy sấy "Ổ cắm hoặc đấu cố định", nguồn mạng "Ổ cắm hoặc adapter"). Thiếu thiết bị → `REQUIREMENT_UNPLACED` cho kỹ sư; ổ nội thất không đặt được (`OutletPlan.unplaced`) để kỹ sư thêm tay (không có engine tự lấp — quyết định người dùng).
- **Kỹ sư thêm ổ** (`POST /projects/{id}/stages/devices/draft/operations`): `op="add"` dạng gọn `value={"device_type":"outlet","space_id":…,"point":{"x","y"}}`. `DevicesEditor.modify()` gọi `RoomTools.engineer_operations()` → `engineer_outlet()`: bắt vào mặt tường giáp phòng gần nhất (`engines/devices/slots.py::nearest_wall_ref`), cao độ `cao_do_o_chung_m` của quy tắc phòng (không có → quy tắc cao độ lắp đặt), lớp đầu cuối/chống nước theo quy tắc phòng, `properties.outlet = {purpose:"ky_su", room_rule, wall_ref, shutter…}`, id `<space_id>:K<n>`. Thiết bị kỹ sư `add` được khóa `position_m` (`origin="engineer"`). Kéo ổ cắm (`set position_m`) cũng bắt vào mặt tường gần nhất (giữ cao độ) và đổi `host_id` nếu sang tường khác. Validator vẫn chạy (ví dụ trùng cửa → `PLACEMENT_INVALID` cho kỹ sư thấy).
- **UI** (`api/static/plan.js`, `ui.js::spaceAt()/addOutletOperation()`): nút "Thêm ổ cắm" (bật khi "Kéo thả"), bấm lên mặt bằng → tìm `IfcSpace` chứa điểm (bỏ lỗ) → bảng xác nhận (phòng, điểm, lý do) → `draft/operations`.
- **Khe hở nội thất – tường**: tham số mới `BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M` = 1,2 m (migration `20261215000000_outlet_wall_reach.sql`, `Cần xác minh`) chỉ dùng trong `against_wall` (`outlet_plan.py::wall_reach`); `BO_TRI_O_CAM_SAT_TUONG_M` 0,4 m giữ cho việc chặn ổ sau nội thất. Tham số tuỳ chọn: thiếu → dùng `SAT_TUONG` + note `PLAYBOOK_MISSING_DATA`.
- Nút "Thêm ổ cắm" được F047 (§10.12) thay bằng "Thêm thiết bị"; ổ `A*` kỹ sư xóa được ghi nhớ, không đặt lại.
- Còn lại: ổ đã gắn yêu cầu bảng hỏi theo lớp tải vẫn thô như §10.10.

### 10.12 Kỹ sư thêm, sửa, xóa thiết bị (F047)

- **Form** (`tools/phase1/device_form.py::DeviceForms`): loại, tên, phòng, x, y, cao độ so với sàn, tường/trần gắn, góc quay, yêu cầu bảng hỏi, lớp đầu cuối, lớp phụ tải, công suất, cosφ, số pha, mạch riêng, ghi chú; thêm loại đèn (đèn), đèn điều khiển (công tắc), kiểu ổ/chống nước/màn che (ổ cắm). Giá trị điền sẵn và lựa chọn lấy từ snapshot playbook, bảng hỏi, IFC. Chọn yêu cầu/lớp đầu cuối/loại đèn điền theo các trường liên quan (`EditOption.fill`).
- **Vị trí**: kéo hoặc bấm trên mặt bằng, hoặc gõ x, y; hai chiều đồng bộ, chỉ ghi khi bấm Lưu. Loại lắp `tuong` bắt vào mặt tường giáp phòng gần nhất (hoặc tường kỹ sư chọn); `tran` gắn trần/sàn trên. Chỉ đổi cao độ → giữ nguyên x, y, host. Chỉ trường thật sự đổi mới bị khóa.
- **Cao độ khác playbook** do kỹ sư nhập (`position_m` bị khóa) → `WARNING`, vẫn duyệt được. Lỗi hình học (ngoài phòng, trùng cửa, không nằm trên tường…) vẫn là `ERROR`.
- **Xóa**: `PlacementPayload.removed_ids` ghi `proposed_id` đã xóa; engine/Agent chạy lại không đặt lại. Không ghi với thiết bị kỹ sư tự thêm (`<space_id>:K<n>`). Xóa đèn → gỡ khỏi `controls_device_ids` của công tắc. Xóa điểm chờ của thiết bị còn tồn tại → `TERMINAL_POINT_MISSING` mức `WARNING`. Khôi phục: `op="add", value={"restore": proposed_id}` (điểm chờ sinh lại ngay, thiết bị khác ở lượt chạy sau).
- **Chạy lại engine/Agent**: thiết bị có trường khóa được giữ dù lượt chạy không gửi lại; trường đã khóa mà proposal không diễn đạt (công suất, tên, ghi chú…) lấy từ bản trước; vị trí/host/loại khác bản khóa → `LOCK_CONFLICT`.
- **Hiệu năng**: `DevicesEditor` giữ tối đa 3 `PlacementService` theo nguồn đã ghim (cache hình học tái tạo được; draft luôn đọc lại từ Supabase), có khóa vì ifcopenshell không an toàn đa luồng. Cửa đọc khi cần (`PlacementService.openings()`); mở form lần đầu thì đọc trước ở nền. `ctr.ifc`: hình học phòng ~2,4 s, cửa ~168 s cho 11 phòng (một lần mỗi tiến trình server).
- **UI**: `api/static/entity_form.js` (dựng form từ `EntityForm`), `plan.js` (Sửa/Xóa ở bảng thông tin, "Thêm thiết bị", kéo thiết bị mở form), `app.js` (Hoàn tác/Làm lại + Ctrl+Z/Ctrl+Y, Sửa/Xóa ở bảng Review, "Kỹ sư đã xóa"), logic thuần trong `ui.js`. Stage đã duyệt → nút "Mở lại để sửa".

### 10.13 Điều hòa, bình nóng lạnh, quạt hút không qua LLM (F051)

Quyết định người dùng 2026-12-15: ba loại này do **engine thuần** đặt theo quy tắc hình học. Máy bơm và thiết bị cố định khác giữ nguyên (Agent đặt, §10.7).

- **Playbook** (migration `20261216000000_appliance_placement_rules.sql`): bảng `quy_tac_dat_thiet_bi` → `ApplianceRule` (`PlaybookSnapshot.appliance_rules`, trường tùy chọn trong hash; snapshot cũ rỗng → Agent đặt như trước). Nhiều quy tắc cùng lớp đầu cuối thử theo `uu_tien`; `ma_cau_hoi`/`gia_tri_cho_phep` chọn quy tắc theo kiểu máy trong phiếu khảo sát (trả lời của phòng trước, rồi của công trình). Kèm: `BO_TRI_VUNG_AM_CAO_M` 2,25 m, nhận diện nội thất `bon_cau`, lớp đầu cuối ĐIỂM-015 "Cấp điện quạt hút" (TẢI-017, nhóm mạch "Chiếu sáng"), nhận diện IFC NHẬN-018, quy tắc cao độ `CDL-FAN`/`CDL-TP-FAN`.
- **Engine** `engines/devices/appliance_plan.py::plan_room_appliances()` (tất định):
  - Gắn tường: dò dọc mọi tường giáp phòng. Loại vị trí khi: thân máy + khoảng cách hai bên + điểm chờ ra ngoài phòng; đè cửa (bình nóng lạnh: cấm mọi vị trí trên cửa đi); trần thấp; trong vùng khu tắm mà đáy máy < 2,25 m; phía trước không đủ trống hoặc bị nội thất cao chắn; quá gần thiết bị khác; đè vách ngăn nằm bên trong phòng (`PlacementService.storey_walls()`: IfcSpace gộp WC với sảnh đệm vẫn có vách/cửa bên trong không thuộc tường bao). Nội thất mốc ở ngăn bên kia vách xếp sau.
  - Gắn trần (quạt): lưới trong mặt bằng, cách tường, đèn, thiết bị khác.
  - Chọn theo thứ tự (không trọng số). Điều hòa: ít thổi vào giường/bàn thờ/bếp nấu → xa máy cùng loại → tường ngoài → thổi dọc phòng → giữa tường. Bình nóng lạnh: không ở trên bồn cầu → gần sen/bồn tắm/lavabo/chậu rửa → xa cửa → tường ngoài. Quạt: gần sen/bồn tắm/bồn cầu/bếp → xa cửa đi.
  - Tường ngoài xác định bằng hình học (phía sau tường không còn tường nào của tầng); `IsExternal` chỉ tin khi `False` vì Revit thường xuất `True` cho mọi tường.
  - Không có vị trí hợp lệ → `unplaced` kèm lý do, **không đặt ép**. Điều hòa cassette/âm trần nối ống gió, heat pump, NLMT chưa có quy tắc → kỹ sư đặt.
- **Số lượng** (`RoomTools.appliance_proposals()`): yêu cầu bảng hỏi − máy có sẵn trong IFC kiến trúc (`PlacementService._with_requirements` gắn yêu cầu vào máy IFC) − máy kỹ sư tự thêm/khóa. Id `<space_id>:DH<n>`, `NL<n>`, `QH<n>`; `properties.appliance = {rule, kind, wall_ref, terminal_offset_m, terminal_direction}`. Máy kỹ sư xóa không đặt lại và vẫn giữ chỗ để máy còn lại không nhảy.
- **Luồng**: `RoomTools.seed_devices()` lưu cùng ổ cắm trước khi Agent chạy. Agent không thấy các yêu cầu này (`engine_requirement_ids()`), không được gửi/sửa/xóa các thiết bị này; lưu phòng giữ nguyên chúng. Lý do không đặt được lưu ở `PlacementPayload.unplaced` và hiện trong `REQUIREMENT_UNPLACED`.
- **Điểm chờ**: cạnh máy, cùng cao độ (trước đây nằm đúng sau thân máy), đi theo khi kỹ sư dời máy. Điểm chờ gắn trần cho quạt hút có sẵn trong IFC.
- **Validator**: thiết bị mang `properties.appliance.rule` (và điểm chờ mang `terminal_point.rule`) kiểm theo cách lắp/cao độ của quy tắc đó. Điểm chờ của thiết bị đã đặt không còn được đếm là một thiết bị khi so với số lượng bảng hỏi.

### 10.14 Bốn engine trong một lượt chạy (M12–M15)

Quyết định người dùng 2026-12-16, **thay** phần phân công ở §10.1, §10.7, §10.11, §10.13: AI không đặt đèn, công tắc, thiết bị nữa. Một lượt `RoomTools.seed_devices()` chạy 4 engine thuần cho cả nhà và lưu **một** version. Thứ tự **3 → 2 → 1 → 4** vì engine sau cần vị trí của engine trước.

| Engine | Module | Kết quả |
|---|---|---|
| 3. Chiếu sáng | `engines/lighting/lumen.py`, `groups.py` | đèn `L<n>`, nhóm đèn |
| 2. Thiết bị điện | `engines/devices/supply_plan.py`, `appliance_plan.py`, `outdoor_plan.py` | ổ/đầu chờ theo từng thiết bị; khối máy cho điều hòa, dàn nóng, bình nóng lạnh, quạt hút, đèn sưởi |
| 1. Ổ cắm chung | `engines/devices/outlet_plan.py` (§10.10) | ổ `A<n>`; ổ của engine 2 **tính vào** số mục tiêu |
| 4. Công tắc | `engines/devices/switch_plan.py` | `CT<n>`, công tắc bình nóng lạnh `CTNL<n>` |

**Quy tắc chung**
- Engine sở hữu mọi thiết bị trong draft trừ thiết bị kỹ sư thêm/khóa (giữ nguyên) và `removed_ids` (không đặt lại). Từ M25, sửa của AI cũng khóa trường nên được giữ ở lượt chạy sau.
- Lỗi một phòng/engine ghi vào ghi chú lượt chạy; phần còn lại vẫn chạy. Không đặt được → `PlacementPayload.unplaced` + cảnh báo, không đoán.
- Snapshot playbook cũ (thiếu bảng mới) vẫn chạy: thiết bị theo §10.13, TV/tủ lạnh/hút mùi theo §10.10, không có công tắc (`PLAYBOOK_MISSING_DATA`).

**Engine 2 — danh mục `thiet_bi_cap_dien` → `SupplyRule`** (`PlaybookSnapshot.supply_rules`)
- Mỗi thiết bị một hay nhiều điểm cấp (TV: 2). Cột chính: `kieu_dau_noi` (`o_cam` → `outlet`, `dau_cho` → `junction_box`), `cach_tim`, nội thất mốc, cao độ, chống nước, mạch riêng, từ khóa IFC, nguồn yêu cầu trong bảng hỏi.
- Số cần đặt = bảng hỏi − có trong IFC − kỹ sư đã thêm. Ghép theo **mã thiết bị** qua `LoadRequirement.source_ref` (ví dụ `P.thiet_bi_khac:bom_tang_ap`) vì nhiều thiết bị dùng chung lớp phụ tải.
- `cach_tim`: `do_vi_tri` (dò tường/trần, §10.13), `canh_moc`, `do_tuong`, `canh_cua`, `chi_ifc`, `theo_dan_lanh`. Thiết bị IFC ngoài mọi phòng → phòng gần nhất cùng tầng trong `BO_TRI_GAN_PHONG_TOI_DA_M`. Máy nằm bên kia tường so với phòng đó (máy giặt ngoài hiên) → điểm cấp điện đặt ở mặt tường phía máy, `supply.outside=true`, ổ chống nước.

**Dàn nóng điều hòa** (bổ sung của người dùng 2026-12-16)
- Là thiết bị điện có khối máy và điểm chờ riêng (lớp đầu cuối "Cấp điện dàn nóng"). `PlacedDevice.linked_device_ids` nối hai chiều dàn nóng ↔ dàn lạnh (device_id, hoặc GlobalId nếu máy có sẵn trong IFC); tên mang tên phòng của dàn lạnh.
- Số lượng: một dàn nóng mỗi dàn lạnh; bảng hỏi chỉ chọn `multi` → một dàn nóng cho cả nhà. Dàn nóng có trong IFC được ghép với dàn lạnh gần nhất.
- Vị trí theo `KS.2_3.vi_tri_dan_nong`: phòng ban công/logia/sân thượng (từ khóa của lựa chọn) gần dàn lạnh nhất, hoặc mặt ngoài tường ngoài của phòng có dàn lạnh (`outside=true`, được phép nằm ngoài mặt bằng phòng). Chưa trả lời → chỉ thử ban công/logia/sân thượng; không có → báo kỹ sư.
- Công suất bảng hỏi là của cả bộ: chia `DIEU_HOA_TY_LE_CS_DAN_LANH_PCT` cho dàn lạnh, phần còn lại cho dàn nóng; **không cộng hai lần**. Không có dàn nóng → dàn lạnh giữ toàn bộ.
- Phase 2: cả bộ đi **một mạch** (`LoadDevice.circuit_with_device_id`), ở tủ của máy dẫn mạch, kể cả khi dàn nóng ở tầng khác.

**Engine 3** — đèn chọn theo `P.loai_tran` (`den_theo_loai_tran`); phòng không vuông: tăng lưới tới khi số đèn **trong phòng** đủ; dời đèn khỏi vách và khỏi mép phòng (`BO_TRI_DEN_CACH_VACH_M`; phòng quá hẹp thì giữ tâm ô); quá `CHIEU_SANG_DEN_TOI_DA_MOI_NHOM` đèn → chia nhóm theo hàng song song tường có cửa sổ.

**Engine 4** — loại công tắc ở `loai_cong_tac` → `SwitchType`; vai trò phòng ở `quy_tac_cong_tac_phong` → `SwitchRoomRule`.
- Cửa chính: bỏ cửa dẫn sang phòng phụ/WC, ưu tiên lối đi chung, rồi cửa rộng nhất. Bên cửa: phía tay nắm (`Opening.handle_dir`, đọc từ `OperationType` + hướng đặt cửa); IFC không ghi → bên còn chỗ. Không có cửa → đầu tường cạnh **lối mở** (đoạn biên phòng không có tường).
- WC: đặt ở phòng ngoài, cạnh tay nắm; bên ngoài không có `IfcSpace` hoặc hết chỗ → trong WC, ngoài vùng tắm.
- Một mặt công tắc nhiều nút: `properties.switch = {type, two_way, gangs: [{name, ids}]}`; `controls_device_ids` = hợp của mọi nút. Quạt hút theo `KS.2_4.dieu_khien_quat_hut`.
- **Bình nóng lạnh có loại công tắc riêng** (2 cực, có đèn báo, dòng định mức theo playbook): một mặt riêng cho mỗi bình, không chung mặt với đèn, đi theo mạch của bình. Công tắc thường không được điều khiển bình và ngược lại (validator).
- Cầu thang: hai công tắc đảo chiều ở chân và đầu thang.

---

## 11. Phase 2 — Phân nhóm tải vào tủ và SLD sơ bộ

> Phase 2 **không** chọn MCB/MCCB/RCCB, không chọn tủ, không chọn cáp. Kết quả là cấu trúc điện (cây tủ, mạch, pha, nhóm RCD logic, vị trí tủ) và **SLD sơ bộ**.

### 11.1 Quy trình (M20: engine chạy hết, không có LLM)

Kỹ sư đặt tủ tổng trên mặt bằng, chọn kiểu tủ rồi bấm chạy. `PanelsRunner.run()` gọi `build_panel_plan()` (`engines/panels/plan.py`) và lưu **một** bản nháp `origin="rule"`. Nguyên tắc: chia mạch trong từng tầng trước, đếm số mạch, rồi mới dựng cây tủ. Mạch chung không trải hai tầng. Cùng đầu vào cho cùng kết quả.

| Bước | Hàm | File |
|---|---|---|
| 1. Kiểm tra điểm đặt tủ tổng kỹ sư vừa bấm | `check_main_panel` | `engines/panels/main_panel.py` |
| 2. Lấy thiết bị cần cấp điện; tách phần kỹ sư đã thêm hoặc khóa | `load_pool` | `engines/panels/pool.py` |
| 3. Mạch riêng hay mạch chung | `classify_devices` | `engines/circuits/split.py` |
| 4. Xếp thứ tự phòng | `order_rooms` | `engines/circuits/split.py` |
| 5. Cắt mạch chung | `split_shared` | `engines/circuits/split.py` |
| 6. Dựng cây tủ | `plan_panel_tree` | `engines/topology/tree.py` |
| 7. Gán mạch vào tủ, công tắc, dự phòng, đánh số | `assign_circuits` | `engines/panels/assign.py` |
| 8. Ptt, Ib | `calc_currents` | `engines/circuits/currents.py` |
| 9. Cân pha | `balance_phases` | `engines/circuits/phase_balance.py` |
| 10. Nhóm RCD | `group_rcd` | `engines/circuits/rcd_groups.py` |
| 11. Đặt tủ tầng, kiểm tra lại tủ tổng | `locate_panels` | `engines/panels/locate.py` |
| 12. Kiểm tra cả phương án | `validate_panel_plan` | `engines/validation/panels.py` |
| 13. Lưu bản nháp, render SLD | `PanelDraftService.save_built` | `tools/phase2/panel_drafts.py` |
| Kỹ sư xem, sửa, duyệt; sinh `layer_panels` | API, `panel_apply` | |

**Tủ tổng.**
- Trước lần chạy đầu, vị trí tủ tổng nằm trong một bản nháp chỉ có tủ tổng (trường `location` bị khóa, `origin="engineer"`), nên dùng lại được phiên bản, khóa và hoàn tác. Bản này luôn không hợp lệ (`data.check="not_run"`) nên không duyệt được.
- Đặt hoặc dời: `POST /projects/{id}/stages/panels/main-panel`; `dry_run=true` chỉ kiểm tra, không lưu. Stage chuyển sang `in_review`.
- Cỡ tủ khi đặt lấy từ `kich_thuoc_tu_du_kien`, vì chưa biết số mạch. Sau khi chia mạch, engine ước tính số mô đun từ catalog rồi kiểm tra lại.
- Engine **không bao giờ dời tủ tổng**. Không vừa thì giữ nguyên vị trí và báo thiếu bao nhiêu cm.
- Chưa có tủ tổng do kỹ sư đặt: từ chối chạy với `main_panel_missing`, không đổi trạng thái stage.
- Dời tủ tổng sau khi đã chạy: bản nháp có lỗi `STALE_SOURCE` (`data.check="main_panel_moved"`), cần chạy lại. So với `payload.basis.main_location`.
- Workbench (`api/static/plan.js`, `app.js`, logic trong `ui.js`): ở stage `panels`, nút "Đặt tủ tổng" ("Dời tủ tổng" khi đã có) trên thanh công cụ mặt bằng, chọn Lắp âm / Lắp nổi. Mỗi lần bấm gọi `dry_run`, hình tủ hiện đúng chỗ engine chiếu lên tường, xanh nếu vừa, đỏ kèm lý do và số cm thiếu. "Lưu vị trí" gọi một lần với `expected_version` (vị trí đỏ vẫn lưu được). Cạnh nút Chạy có ô "Kiểu tủ" (Tự động / Một tủ / Mỗi tầng một tủ); chưa có tủ tổng thì nút Chạy bị khóa kèm lời nhắc. Sau lượt chạy, khung dưới các nút hiện kiểu tủ, `rationale` và số ghi chú engine; tủ tổng bị dời thì báo bản nháp đã cũ. Stage `panels` không còn ô feedback cho AI.

**Chia mạch.**
- Mạch riêng khi quy tắc playbook yêu cầu, thiết bị có cờ mạch riêng, hoặc thiết bị 3 pha. Dàn nóng đi theo dàn lạnh (`circuit_with_device_id`), kể cả khi ở tầng khác.
- Mạch chung gom theo (tầng, nhóm mạch, yêu cầu RCD của phòng). Nhờ vậy đèn và ổ cắm WC có mạch riêng theo tầng, không kéo cả mạch của tầng sang RCBO. Loại phòng nhận theo tên IfcSpace bằng `quy_tac_doi_tuong` (`NHẬN-016`…`NHẬN-029`); phòng không khớp từ khóa nào thì không có yêu cầu riêng.
- Phòng xếp theo "phòng gần nhất chưa đi". Điểm bắt đầu: tủ tổng ở tầng có tủ tổng; tầng khác là hộp kỹ thuật, không có thì điểm thẳng trục với tủ tổng.
- Phòng tự vượt giới hạn thì cắt trước. Sau đó xét mọi cách cắt chuỗi phòng liền kề: ít mạch nhất, rồi tải đều nhất. Các phòng 4, 4, 4, 1 đèn với giới hạn 12 cho 8 + 5.
- Công suất: thiết bị chưa có công suất lấy công suất của lựa chọn bảng hỏi cùng thiết bị (`lua_chon_khao_sat.cong_suat_w` qua `thiet_bi_cap_dien.nguon_yeu_cau`), rồi `CONG_SUAT_O_CAM_DON_W`/`CONG_SUAT_O_CAM_DOI_W` theo loại ổ (`device_power()`, `tools/phase2/panel_context.py`). Nguồn ghi ở `LoadDevice.p_w_source`. Không có nguồn nào thì để trống.
- Cân pha: mạch chưa biết công suất được rải đều theo số mạch, không dồn vào pha đang nhẹ nhất.
- Thiết bị thiếu nhóm mạch hoặc nhóm không có quy tắc: để "chưa gán" và báo lỗi, không đoán.

**Cây tủ.** Số mạch không tính dự phòng; các ngưỡng là giả định, ở §14.4.

| Kiểu kỹ sư chọn | Kết quả |
|---|---|
| `auto` (mặc định) | Một tủ khi có tối đa `TU_DON_SO_TANG_TOI_DA` tầng có tải **và** tối đa `TU_DON_SO_MACH_TOI_DA` mạch. Ngược lại, tầng có từ `TU_TANG_SO_MACH_TOI_THIEU` mạch có tủ riêng |
| `single` | Một tủ |
| `per_storey` | Mỗi tầng có tải một tủ, không gộp |

- Tủ tổng luôn kiêm tủ của tầng nó đứng (không đọc `TU_TONG_KIEM_TU_TANG`).
- `auto` đi từ tầng xa nhất về phía tủ tổng: tầng ít mạch hơn ngưỡng gộp vào tầng kế tiếp, số mạch cộng dồn.
- Tủ có trường khóa, do kỹ sư thêm, hoặc chứa mạch khóa thì luôn giữ, kể cả khi chọn `single`.
- Không tự tạo tủ riêng cho bơm, thang máy, sạc xe; chỉ có khi kỹ sư thêm tủ `sub`.
- Lý do kèm số nằm ở `payload.rationale`.

**Chạy lại.** Giữ nguyên tủ, feeder, mạch, nhóm RCD mà kỹ sư đã thêm hoặc khóa; chỉ chia lại phần còn lại. Thiết bị đã bị xóa được rút khỏi mạch khóa kèm ghi chú, nên không sinh `LOCK_CONFLICT`.

**Vị trí tủ tầng.** Thử lần lượt:

1. Sát hộp kỹ thuật (người dùng chốt 2026-12-23): mặt ngoài tường hộp, mép tủ cách lòng hộp không quá một bề rộng tủ; ưu tiên lắp âm, không có chỗ mới lắp nổi, cùng kiểu lắp thì lấy chỗ gần tâm hộp nhất; chỉ ở nơi không bị playbook phạt điểm. Hành lang không có `IfcSpace` cũng được: `storey_geometry()` thêm vùng `inferred_areas()` (§12.3) giáp tường hộp vào `StoreyGeometry.inferred_space_ids`; vùng này chỉ dùng cho bước 1 và cho tủ kỹ sư đặt tay. Vùng bao trọn quanh hộp chưa hỗ trợ.
2. Phòng gần hộp nhất; không có hộp thì thẳng trục với tủ tổng. Thử lắp âm rồi lắp nổi.

Không bao giờ nằm trong hộp (quy tắc `VTT-HKT` cấm). Tủ đã đặt, nội thất áp tường, cột và dầm (`StoreyGeometry.structure`) là vật cản. Không đặt được thì `location=None` kèm lỗi.

**Lỗi.** Thiếu tham số → `PLAYBOOK_MISSING_DATA`, không lưu. Phương án có lỗi khác vẫn được lưu kèm danh sách lỗi để kỹ sư xử lý; việc engine phải báo nằm ở `payload.engine_notes`.

**Thiết bị mới khi đối soát.** `attach_new_devices()` (`engines/panels/attach.py`) đưa thiết bị mới vào mạch cùng tầng, cùng nhóm, cùng yêu cầu RCD, còn chỗ và gần nhất; không có thì mở mạch mới. Mạch có trường khóa không nhận thêm.

Giới hạn hiện tại: tủ tầng lấy điện trực tiếp từ tủ tổng (hình sao), không nối chuỗi.

### 11.2 Ngữ cảnh thiết kế (system)

Khi vào stage `panels`, orchestrator dựng và ghim `PanelDesignContext` (bảng `design_contexts`, stage `panels`) từ approved `devices`, questionnaire và playbook. Agent không gọi trực tiếp; các tool Phase 2 được bind với context này.

```python
# contracts/panels.py (SupplyProfile hiện thực ở contracts/playbook.py, xem §14.7)
class SupplyProfile(Contract):
    supply_profile_id: str  # nguon_cap.ma_nguon
    phases: Literal[1, 3]
    u0_v: float  # điện áp pha-trung tính
    un_v: float  # điện áp dây (= u0_v với 1 pha)
    frequency_hz: float
    earthing_system: Literal["TT", "TN-C-S", "TN-S"]
    max_demand_kw: float | None  # công suất đăng ký/cho phép
    entry_point_hint: str | None  # gợi ý vị trí điểm đấu nối (mặt tiền, tầng 1)


class LoadDevice(Contract):
    device_id: str
    ifc_global_id: GlobalId
    space_id: GlobalId
    space_type: str | None
    storey_id: GlobalId
    position_m: Point3
    requires_supply: bool = True  # F012: False với công tắc (context chứa cả công tắc)
    load_class_id: str | None  # None với công tắc
    terminal_class_id: str | None
    circuit_group: str | None  # từ lop_dau_cuoi.nhom_mach; None với công tắc
    p_w: float | None
    power_factor: float | None
    phases_required: Literal[1, 3]
    dedicated_circuit: bool | None
    controls_device_ids: list[str]


class PanelDesignContext(Contract):
    schema_version: Literal[3] = 3
    context_id: str
    source_refs: SourceRefs
    supply: SupplyProfile
    devices: list[LoadDevice]  # chỉ thiết bị requires_supply=True + công tắc (để biết điều khiển)
    storeys: list[Storey]
    circuit_rules: list["CircuitRule"]  # quy_tac_phan_mach (§14.5)
    rcd_rules: list["RcdRule"]  # quy_tac_bao_ve_dong_ro
    panel_location_rules: list["PanelLocationRule"]
    # M20: nhãn loại phòng của hai bảng trên được chuẩn hóa như Space.space_type ("nha_ve_sinh")
    space_labels: dict[str, str]  # space_type → tên hiển thị
    panel_envelopes: list["PanelEnvelope"]  # kích thước dự kiến theo vai trò tủ
    parameters: list[DesignParameter]
    missing_data: list[MissingData]
```

### 11.3 Payload

```python
class PanelLocation(Contract):
    space_id: GlobalId
    host_id: GlobalId  # tường gắn tủ
    position_m: Point3  # tâm mặt sau tủ
    orientation: Orientation
    mounting: Literal["recessed", "surface"]
    candidate_id: str | None = None
    score: float | None = None


class Panel(Contract):
    panel_id: str
    name: str  # ví dụ "TĐ-T1"
    role: Literal["main", "storey", "sub"]
    storey_id: GlobalId
    served_storey_ids: list[GlobalId]
    phases: list[PhaseName]
    envelope_m: Dimensions  # kích thước DỰ KIẾN (Phase 3 thay bằng tủ thật)
    location: PanelLocation | None
    meta: EntityMeta


class Feeder(Contract):
    feeder_id: str
    name: str
    upstream_panel_id: str | None  # None = từ điểm đấu nối nguồn tới tủ tổng
    downstream_panel_id: str
    phases: list[PhaseName]
    p_installed_w: float
    simultaneity_factor: float | None
    p_demand_w: float | None
    power_factor: float | None
    ib_a: float | None
    meta: EntityMeta


CircuitKind = Literal["lighting", "socket", "dedicated", "spare"]


class Circuit(Contract):
    circuit_id: str
    panel_id: str
    name: str  # ví dụ "C1 – Chiếu sáng T1"
    number: int  # số thứ tự trong tủ
    kind: CircuitKind
    circuit_group: str  # khóa quy_tac_phan_mach
    device_ids: list[str]  # thiết bị tiêu thụ + công tắc
    phases: list[PhaseName]  # 1 phần tử với mạch 1 pha
    p_installed_w: float | None
    demand_factor: float | None
    p_demand_w: float | None
    power_factor: float | None
    ib_a: float | None
    rcd_group_id: str | None
    dedicated: bool
    meta: EntityMeta


class RcdGroup(Contract):
    rcd_group_id: str
    panel_id: str
    name: str  # ví dụ "RCD1 – Ổ cắm khu ướt"
    circuit_ids: list[str] = Field(min_length=1)
    implementation: Literal["shared_rccb", "per_circuit_rcbo"]
    required_idn_ma: int | None  # từ quy tắc; Phase 3 chọn thiết bị
    required_type: Literal["AC", "A", "F", "B"] | None
    reason: str
    rule_ids: list[str]
    meta: EntityMeta


class PhaseLoad(Contract):
    panel_id: str
    l1_w: float
    l2_w: float
    l3_w: float
    unbalance_pct: float  # (max - min) / trung bình × 100


class PanelPlanPayload(Contract):
    schema_version: Literal[3] = 3
    context_id: str
    topology_mode: Literal["centralized", "per_storey", "service_groups"]
    supply_profile_id: str
    panels: list[Panel] = Field(min_length=1, max_length=50)
    feeders: list[Feeder] = Field(max_length=50)
    circuits: list[Circuit] = Field(max_length=500)
    rcd_groups: list[RcdGroup] = Field(max_length=200)
    phase_loads: list[PhaseLoad]
    unassigned_device_ids: list[str] = Field(default_factory=list)
```

**Bất biến:** mỗi device `requires_supply=True` thuộc **đúng một** circuit; mỗi circuit thuộc đúng một panel; cây tủ (theo feeders) liên thông, có đúng một gốc `role="main"`; mỗi circuit thuộc tối đa một rcd group, và rcd group cùng panel với circuit.

### 11.4 Tool

#### `panel_get_load_summary` — agent · Rule · `tools/phase2/load_summary.py` → `engines/load/summary.py`

```python
class LoadSummaryInput(Contract):
    group_by: list[Literal["storey", "space", "circuit_group", "load_class"]] = [
        "storey",
        "circuit_group",
    ]


class LoadBucket(Contract):
    key: dict[str, str]  # ví dụ {"storey_id": "...", "circuit_group": "Chiếu sáng"}
    device_count: int
    p_installed_w: float | None
    p_demand_w: float | None  # dùng demand_factor của quy_tac_phan_mach
    s_demand_va: float | None
    unknown_device_ids: list[str]


class LoadCenter(Contract):
    scope: Literal["building", "storey"]
    scope_id: str | None
    point_m: Point3  # trọng tâm có trọng số Ptt (Pb nếu thiếu Ptt)
    weight_w: float


class LoadSummaryOutput(Contract):
    total_p_installed_w: float | None
    total_p_demand_w: float | None
    total_ib_a: float | None
    buckets: list[LoadBucket]
    load_centers: list[LoadCenter]
    exceeds_supply_max_demand: bool | None
```

Thiếu `p_w` hoặc `demand_factor` → `status="partial"` + `missing_data`; **không** gán 1,0 mặc định.

#### `panel_suggest_topology` — agent · Rule + Agent chọn mode · `engines/topology/suggest.py`

```python
class SuggestTopologyInput(Contract):
    mode: Literal["centralized", "per_storey", "service_groups"]
    service_groups: list["ServiceGroupSpec"] = Field(
        default_factory=list
    )  # chỉ với mode service_groups


class ServiceGroupSpec(Contract):
    name: str
    circuit_groups: list[str]  # ví dụ ["Bơm nước", "Thang máy"]


class TopologyOption(Contract):
    mode: str
    panels: list[Panel]  # location=None ở bước này
    feeders: list[Feeder]
    storey_to_panel: dict[str, str]
    rationale: list[str]
    metrics: dict[str, float]  # ví dụ tổng chiều dài ước lượng theo đường thẳng tới tâm tải


class SuggestTopologyOutput(Contract):
    option: TopologyOption
    alternatives_hint: list[str]
```

Quy tắc: `centralized` = 1 tủ tổng; `per_storey` = tủ tổng + tủ tầng cho mỗi tầng có tải (tầng đặt tủ tổng có thể dùng chung tủ tổng theo tham số `TU_TONG_KIEM_TU_TANG`); `service_groups` = như `per_storey` + tủ riêng cho nhóm dịch vụ. Agent **gọi nhiều mode, so sánh `metrics`, chọn một**, ghi lý do vào `design_reasons`.

Hiện thực F012 (`contracts/panels.py`, `engines/load/summary.py`, `engines/topology/suggest.py`, tool bind context `PanelTopologyTools` trong `tools/phase2/load_summary.py`):

- `demand_factor` lấy từ `CircuitRule` theo `circuit_group`; `power_factor` của thiết bị, thiếu thì `CircuitRule.default_power_factor`. `total_ib_a` = S/U0 (1 pha) hoặc S/(√3·Un) (3 pha) theo `supply`.
- Tủ tổng đặt ở tầng có cao độ gần ±0,00 nhất (hòa → tầng thấp hơn). Mọi tủ theo số pha của nguồn. `envelope_m` khớp `(panel_role, phases)` của `panel_envelopes`; nhiều kiểu lắp thì lấy kích thước lớn nhất.
- `TU_TONG_KIEM_TU_TANG` chỉ đọc khi mode khác `centralized` và tầng tủ tổng có tải; thiếu tham số / thiếu envelope / không có tầng → `status="blocked"` + `PLAYBOOK_MISSING_DATA` (nguồn playbook). Thiếu `p_w`/`demand_factor` → `partial`.
- `panel_id`/`feeder_id` = UUID5 tất định từ `(project_id, khóa tủ)`; khóa `main`, `storey:<GlobalId>`, `sub:<tên nhóm>` → tủ tổng cùng id ở mọi mode. Feeder `simultaneity_factor=None` (để bước tính dòng F013); `p_installed_w` là tổng các `p_w` đã biết.
- `metrics`: `panel_count`, `feeder_count`, `feeder_length_est_m`, `final_circuit_length_est_m`, `total_length_est_m` (đường thẳng tới tâm tải của tủ), `max_sub_feeder_p_demand_w`.
- Hạn chế: `storey_to_panel` không biểu diễn thiết bị thuộc tủ dịch vụ (`service_groups`); F013 cần thêm cách gán theo `circuit_group` cho tủ `sub`.

#### `panel_propose_circuits` — agent · Rule · `engines/circuits/proposer.py`

```python
class ProposeCircuitsInput(Contract):
    panels: list[Panel]  # từ topology đã chọn
    storey_to_panel: dict[str, str]
    device_ids: list[str] | None = None  # None = tất cả; dùng khi đối soát chỉ gán device mới


class ProposeCircuitsOutput(Contract):
    circuits: list[Circuit]
    unassigned_device_ids: list[str]
    applied_rules: list[str]
```

Thuật toán nền (tất định):

1. Tách thiết bị có `dedicated_circuit=True` hoặc `circuit_rule.dedicated=True` (điều hòa, nóng lạnh, bếp từ, bơm…) → mỗi thiết bị một mạch `kind="dedicated"`.
2. Còn lại gom theo `(panel, circuit_group)`; trong mỗi nhóm sắp xếp theo `(storey, space, khoảng cách tới tủ)`.
3. Cắt nhóm thành mạch sao cho không vượt `max_points` và `max_p_w` của `CircuitRule`; ưu tiên không tách thiết bị cùng phòng.
4. Công tắc đi theo mạch của đèn mà nó điều khiển.
5. Thêm mạch dự phòng `kind="spare"` theo `SO_MACH_DU_PHONG_MOI_TU`.

Lượt chạy stage không dùng tool này mà dùng chuỗi ở §11.1; bước 3 dùng chung `split_shared()`.

#### `panel_calc_currents` — agent · Rule · `engines/circuits/currents.py`

```python
class CalcCurrentsInput(Contract):
    circuits: list[Circuit]
    feeders: list[Feeder]
    panels: list[Panel]


class CalcCurrentsOutput(Contract):
    circuits: list[Circuit]  # đã điền p_installed_w, p_demand_w, power_factor, ib_a
    feeders: list[Feeder]  # đã điền p_demand_w, ib_a (cộng dồn từ dưới lên)
```

Công thức ở [§13.1](#131-dòng-thiết-kế-ib).

#### `panel_balance_phases` — agent · Rule · `engines/circuits/phase_balance.py`

```python
class BalancePhasesInput(Contract):
    circuits: list[Circuit]
    panels: list[Panel]
    feeders: list[Feeder]


class BalancePhasesOutput(Contract):
    circuits: list[Circuit]  # phases đã gán
    feeders: list[Feeder]
    phase_loads: list[PhaseLoad]
```

- Nguồn 1 pha: mọi mạch `["L1"]`, `unbalance_pct=0`.
- Nguồn 3 pha: mạch 3 pha nhận `["L1","L2","L3"]`; mạch 1 pha gán theo **thuật toán tham lam giảm dần**: sắp xếp mạch theo Ptt giảm dần, gán vào pha đang nhẹ nhất của tủ. Mạch có trường `phases` bị khóa giữ nguyên. Tủ con 1 pha (nếu có) được coi như một tải 1 pha ở tủ cha. Lệch pha > `LECH_PHA_MAX_PCT` → `PHASE_UNBALANCED`.

#### `panel_group_rcd` — agent · Rule · `engines/circuits/rcd_groups.py`

```python
class GroupRcdInput(Contract):
    circuits: list[Circuit]
    panels: list[Panel]


class GroupRcdOutput(Contract):
    rcd_groups: list[RcdGroup]
    circuits: list[Circuit]  # đã điền rcd_group_id
```

Thuật toán: với mỗi mạch, tra `RcdRule` theo `(circuit_group, space_type)` → `required` (bắt buộc/khuyến nghị/không), `idn_ma`, `rcd_type`, `implementation`. Mạch bắt buộc RCD được gom theo `(panel, idn_ma, rcd_type)`; mỗi nhóm `shared_rccb` tối đa `SO_MACH_TOI_DA_MOI_RCCB` mạch; mạch có quy tắc `per_circuit_rcbo` thành nhóm riêng.

Hiện thực F013 (`engines/circuits/{proposer,currents,phase_balance,rcd_groups,common}.py`, tool bind context `PanelCircuitTools` trong `tools/phase2/circuits.py`):

- `ProposeCircuitsInput` **bổ sung** `circuit_group_to_panel: dict[str, str] = {}` (nhóm mạch → tủ dịch vụ, ưu tiên hơn `storey_to_panel`) để khắc phục hạn chế của F012 với mode `service_groups`.
- Proposer: thiết bị `phases_required=3` cũng thành mạch `dedicated` 3 pha; trên tủ 1 pha → `unassigned` + `DEVICE_UNASSIGNED`. Thiếu `CircuitRule` cho nhóm mạch → `unassigned` + `PLAYBOOK_MISSING_DATA` (không đoán giới hạn). `max_points`/`max_p_w` = NULL nghĩa là không giới hạn. Tủ chưa có `location` → khoảng cách đo tới trọng tâm (theo Pb) thiết bị của tủ. Đánh số mạch: chung (chiếu sáng → ổ cắm, theo tên nhóm) rồi riêng rồi dự phòng (`circuit_group="Dự phòng"`, không thêm khi gọi với `device_ids`). `circuit_id`/`rcd_group_id` = UUID5 tất định từ `(project_id, tủ, nhóm, danh sách thiết bị/mạch)`.
- Dòng: tôn trọng `locked_fields` `demand_factor` (mạch) và `simultaneity_factor` (feeder). `kđt` = `HE_SO_DONG_THOI_TU_TONG` với feeder vào tủ `main`, `HE_SO_DONG_THOI_TU_TANG` với tủ `storey`/`sub`; thiếu → feeder `p_demand_w/ib_a = None` + `missing_data`. Mạch dự phòng: P = 0, Ib = 0. `PhaseLoad` của tủ = tải trực tiếp (mạch + feeder con đã nhân kđt), chưa nhân kđt của chính tủ.
- Cân pha: tủ 1 pha ép mọi mạch về pha của tủ (mạch khóa pha khác → `LOCK_CONFLICT` cảnh báo). Hòa tải → L1 < L2 < L3; thứ tự hòa theo số mạch. Feeder 1 pha tới tủ con được xếp như tải 1 pha (chỉ đổi `feeder.phases`, `panel.phases` của tủ con không đổi ở bước này). Thiếu `LECH_PHA_MAX_PCT` → `missing_data`, không kiểm tra lệch.
- RCD: quy tắc cho từng loại phòng của thiết bị trong mạch chọn theo `priority` lớn nhất (hòa → `rule_id`); nhiều quy tắc bắt buộc → chọn IΔn nhỏ nhất, loại B > F > A > AC, rồi `per_circuit_rcbo`. `khuyen_nghi` chỉ ghi vào `assumptions`. Có mạch cần RCCB chung mà thiếu `SO_MACH_TOI_DA_MOI_RCCB` → `status="blocked"` + `PLAYBOOK_MISSING_DATA`.

#### `panel_suggest_location` — agent · Rule (hình học) · `engines/location/panel_location.py`

```python
class SuggestLocationInput(Contract):
    panel_id: str
    panel_role: Literal["main", "storey", "sub"]
    storey_id: GlobalId
    load_center_m: Point3
    envelope_m: Dimensions
    max_candidates: int = Field(default=5, ge=1, le=20)
    preferred_space_ids: list[GlobalId] = Field(default_factory=list)


class LocationCandidate(Contract):
    candidate_id: str
    location: PanelLocation
    score: float  # nhỏ hơn là tốt hơn
    score_breakdown: dict[
        str, float
    ]  # distance_to_load_center, distance_to_riser, access, rule_penalty
    issues: list[Issue]


class SuggestLocationOutput(Contract):
    candidates: list[LocationCandidate]
    geometry_revision: str
```

Thuật toán:

1. Lấy các mặt tường trong tầng (working model đã có thiết bị).
2. Loại phòng cấm theo `PanelLocationRule` (WC, bếp gần nguồn nước, phòng ngủ với tủ tổng…).
3. Trên mỗi mặt tường, quét vị trí theo bước `BUOC_QUET_VI_TRI_TU_M`, đặt hộp `envelope_m` ở cao độ `CAO_DO_DAY_TU_M`.
4. Loại vị trí va chạm cửa/cửa sổ (kể cả vùng mở cánh), thiết bị đã đặt, cạnh tường quá gần góc; với tủ âm tường kiểm tra độ dày tường ≥ chiều sâu tủ + `LOP_TRAT_TOI_THIEU_M`.
5. Chấm điểm: khoảng cách tới tâm tải + khoảng cách tới hộp kỹ thuật/trục dự kiến + phạt quy tắc; trả `max_candidates` vị trí tốt nhất.

Agent chọn một ứng viên và gán vào `panel.location`.

Hiện thực F014 (`engines/location/panel_location.py` `suggest_location()`, tool bind context `PanelLocationTools` trong `tools/phase2/panel_location.py`):

- `SuggestLocationInput` **bổ sung** `mounting: Literal["recessed", "surface"] = "recessed"` (kiểu lắp quyết định kiểm tra độ dày tường; lấy từ `PanelEnvelope` đã chọn).
- Hình học tầng (`StoreyGeometry`) dựng từ `BuildingReader`: `spaces(storey)`, `space_geometry()`, `openings()` mỗi phòng; điểm trục = trọng tâm footprint phòng `hop_ky_thuat`. Reader khác `model_revision` của context → `status="error"` `STALE_SOURCE`. Phòng không đọc được hình học → cảnh báo `GEOMETRY_MISSING`.
- Quy tắc: `PanelLocationRule` khớp `space_type` và `panel_role` (hoặc `all`); có quy tắc `allowed=false` → loại cả phòng; phạt = max `penalty`, khoảng cách cửa = max `min_door_clearance_m` (không có → 0). Phòng không có quy tắc → được phép, phạt 0, ghi `assumptions`.
- Mặt tường: phía pháp tuyến có nhiều điểm thăm dò trong footprint; tủ phải nằm trọn trong cạnh phòng (thay cho "quá gần góc", chưa có tham số khoảng cách góc). Tủ âm: `thickness_m ≥ depth_m + LOP_TRAT_TOI_THIEU_M`; tủ không được vượt chiều cao tường/trần.
- Va chạm: cửa đi trên cùng tường (theo phương dọc tường, nới `min_door_clearance_m`), cửa sổ cùng tường (dọc + cao độ), vùng mở cánh cửa đi trên tường khác của phòng (đĩa bán kính = bề rộng cửa + khoảng cách cửa quanh tâm cửa), thiết bị đã đặt (cùng host hoặc nằm trên mặt tường, tủ nổi tính cả chiều sâu).
- `position_m` = tâm mặt sau tủ (tủ âm lùi `depth_m` vào tường), z = sàn + `CAO_DO_DAY_TU_M` + h/2; `yaw_deg` = hướng pháp tuyến vào phòng. `score_breakdown`: khoảng cách mặt bằng tới tâm tải, tới điểm trục (0 nếu không có trục, ghi `assumptions`), `access` = khoảng cách tới cửa đi gần nhất của phòng, `rule_penalty`. Chọn tham lam theo score, bỏ ứng viên cùng tường cách < bề rộng tủ. `candidate_id` = `loc-` + 16 ký tự đầu `canonical_hash`. Không còn ứng viên → issue `PANEL_LOCATION_INVALID` (error, `data.rejected` đếm lý do). Thiếu `CAO_DO_DAY_TU_M`/`BUOC_QUET_VI_TRI_TU_M` (hoặc `LOP_TRAT_TOI_THIEU_M` với tủ âm) → `status="blocked"` + `PLAYBOOK_MISSING_DATA`.

#### `panel_validate` — agent · Rule · `engines/validation/panels.py`

Input: `payload: PanelPlanPayload`. Output: `ValidationReport`. Các nhóm kiểm tra:

| Nhóm | Kiểm tra |
|---|---|
| Topology | Một gốc `main`; cây liên thông; không chu trình; feeder trỏ tới panel tồn tại |
| Gán thiết bị | Mọi device cần cấp điện thuộc đúng một mạch (`DEVICE_UNASSIGNED`); không device lạ |
| Quy tắc mạch | Số điểm, Pb, loại thiết bị trộn lẫn theo `CircuitRule` (`CIRCUIT_OVERLOADED`) |
| Pha | Mạch 3 pha chỉ ở tủ 3 pha; `PHASE_UNBALANCED` |
| RCD | Mạch bắt buộc RCD có `rcd_group_id`; nhóm cùng tủ |
| Dòng | Ib đã tính đủ; tổng Ptt ≤ `supply.max_demand_kw` (nếu có) |
| Hình học | Mỗi panel có `location`; không va chạm (kiểm tra lại với working model hiện tại) |
| Khóa | Không còn `LOCK_CONFLICT` |

#### `panel_save_draft` — agent · `tools/phase2/panel_drafts.py`

Input: `payload: PanelPlanPayload`, `request_id: str`. Output: `SaveDraftOutput` (kèm `ArtifactRef` SLD). Backend chạy lại `panel_calc_currents`, `panel_validate`, gán `meta`, lưu, rồi gọi `panel_render_sld`.

#### `panel_get_draft` / `panel_modify_draft` — agent + API

Theo §8.3–8.4. `section` ∈ `panels`, `feeders`, `circuits`, `rcd_groups`, `phase_loads`. Sau mỗi `modify`, backend tự chạy lại 2.5–2.7 cho phần bị ảnh hưởng (không đụng trường khóa), validation và render SLD.

**Hiện thực F015.** Engine `validate_panel_plan()` (`engines/validation/panels.py`), service `PanelDraftService` (`tools/phase2/panel_drafts.py`), contract `PanelPlanPayload` (`contracts/panels.py`, `schema_version=3`).

- Lỗi cấu trúc dùng mã mới `PANEL_PLAN_INVALID` (§8.5) với `data.check`: `single_main`, `feeder_reference`, `source_feeder_not_main`, `main_has_parent`, `panel_feed_count`, `panel_disconnected`, `circuit_reference`, `duplicate_id`, `unknown_device`, `spare_not_empty`, `phase_mismatch`, `rcd_reference`, `rcd_panel_mismatch`, `rcbo_shared`, `rccb_too_many_circuits`, `rcd_multi_group`, `rcd_required`, `rcd_insufficient`, `currents_incomplete`, `supply_exceeded`. `context_id`/`supply_profile_id` khác ngữ cảnh ghim → `STALE_SOURCE`.
- Gán thiết bị: thiếu hoặc thuộc > 1 mạch → `DEVICE_UNASSIGNED` (`data.check` = `unassigned` / `multiple_circuits`). Quy tắc mạch → `CIRCUIT_OVERLOADED` (`max_points`, `max_p_w`, `mixed_groups` theo `mixable_with`, `dedicated_shared`); nhóm không có `CircuitRule` → `PLAYBOOK_MISSING_DATA`.
- Pha: `PHASE_UNBALANCED` (warning) chỉ xét tủ 3 pha, tính lại bằng `feeder_loads()`; thiếu `LECH_PHA_MAX_PCT` → `PLAYBOOK_MISSING_DATA`.
- Dòng: tổng Ptt so với `supply.max_demand_kw` lấy từ feeder nguồn (`upstream_panel_id=None`).
- Hình học: `verify_location()` (`engines/location/panel_location.py`) kiểm lại phòng cấm, tường chủ thuộc phòng, độ dày tường (tủ âm), tủ nằm trọn trên tường, va chạm cửa/cửa sổ/vùng mở cánh/thiết bị — cùng phép kiểm của F014. Không có hình học tầng → `GEOMETRY_MISSING` (warning).
- Khóa: so với payload revision trước (`lock_conflicts()`); `panel_validate` báo `LOCK_CONFLICT`, còn `panel_save_draft`/`panel_modify_draft` của Agent raise `LOCK_CONFLICT` và không lưu.
- `panel_save_draft` chỉ tính lại 2.5 (Ptt/Ib mạch + feeder + `phase_loads`, `unassigned_device_ids`) rồi validation; SLD gọi qua renderer tiêm vào (F016), lỗi render trả `ArtifactRef(status="failed")`, revision vẫn còn.
- `modify` — "phần bị ảnh hưởng" = tủ có mạch/tủ/feeder/nhóm RCD thay đổi. 2.5 chỉ chạy cho mạch của các tủ đó; 2.6 cân pha cho các tủ đó **cộng tủ cấp trên** (mạch/feeder ngoài phạm vi được khóa tạm `phases`); 2.7 gom lại RCD chỉ cho tủ bị ảnh hưởng, giữ nhóm có trường khóa. Thao tác: `set`, `add`, `remove` (xóa mạch thì gỡ khỏi nhóm RCD), `move_to` (device → `circuit_id`; circuit → `panel_id`, số mạch = max + 1), `lock`/`unlock` (chỉ kỹ sư). Kỹ sư `set` → tự khóa `path`.

### 11.4.1 Tool cho host AI

Host có `panel_get_draft`, `panel_modify_draft`, `draft_get_form` và `panel_place_main` (M25). Tool gộp `panel_get_overview`, `panel_build_plan` (F043) đã bị xóa ở M20 vì engine tự dựng phương án. `panel_get_draft(compact=True)` mặc định bỏ `meta` (giữ `locked_fields` khi có) và rút `device_ids` thành `device_count`, trừ khi lọc `entity_ids`.

#### `panel_render_sld` — system · `sld/renderer.py`

```python
class RenderSldInput(Contract):
    stage: Literal["panels", "sizing"]
    plan_id: str
    version: int


class RenderSldOutput(Contract):
    artifacts: list[ArtifactRef]  # một SVG cho mỗi tủ + một SVG tổng (cây tủ)
```

Nội dung SLD sơ bộ được quy định ở [§15.2](#152-sld).

**Hiện thực F016 (SLD sơ bộ).** `render_preliminary_sld(payload, unverified=...)` (`sld/renderer.py`) trả `list[SldPage]` (bổ sung `contracts/sld.py`: `page_id`, `panel_id`, `page_no`, `page_count`, `svg`): trang `tree` rồi các tủ theo tên; tủ vượt `MAX_CIRCUITS_PER_PAGE` mạch → `page_id="{panel_id}-p{n}"`; nhóm RCD gom liền nhau, không bị cắt nếu vừa một trang (lớn hơn thì cắt, ghi "(tiếp)"). `PanelSldRenderer` (`tools/phase2/panel_sld.py`) là `render_sld` tiêm vào `PanelDraftService`: mỗi trang một object `artifacts/{project_id}/panels/{plan_id}-v{version}/sld/{page_id}.svg`, một dòng `project_files` (`sld_svg`, `file_id` uuid5 tất định) và một dòng `artifacts` (`sld_preliminary`) qua RPC `artifact_set`; chạy lại không tạo dòng trùng; lỗi → dòng `failed` có `error`. `stage="sizing"` → `INVALID_TOOL_CALL` (Phase 3).

#### `panel_apply` — system

Sinh `layer_panels`: mỗi panel một `IfcElectricDistributionBoard` hình hộp theo `envelope_m` tại `location`, `Pset_MVP_Design.Status="preliminary"`. Không có `IfcProtectiveDevice` ở bước này. Output: `ApplyOutput`.

**Hiện thực (F017):**

- Context §11.2: `tools/phase2/panel_context.py::build_panel_design_context()` (hàm thuần) từ approved `devices`, tầng/loại phòng của IFC kiến trúc, `project_state.supply_profile_id` và snapshot playbook; `source_refs.upstream` = revision `devices` đã duyệt; `context_id = "ctx-panels-" + canonical_hash(nội dung)[:32]`; ghim qua RPC `context_register` (`ContextStore.register`, thêm `ContextStore.get` theo `context_id`). `circuit_group` = `lop_dau_cuoi.nhom_mach` của `terminal_class_id`; không có thì lấy lớp đầu cuối **duy nhất** của `load_class_id`; không xác định → `missing_data(field="circuit_group", source="playbook")`. Không có nguồn cấp trong snapshot → `PLAYBOOK_MISSING_DATA` (409).
- Runtime `workflow/runtime_panels.py`: `PanelBackend` (dùng chung store của `PlacementBackend`), `PanelsRunner` (chạy chuỗi §11.1 hoặc đối soát), `PanelsEditor` (sửa draft với context ghim theo `payload.context_id`), `PanelsApplier`. `panel_save_draft` render SLD sơ bộ qua `PanelSldRenderer`.
- `tools/phase2/panel_apply.py::panel_apply()`: tủ chưa có `location` → `PANEL_LOCATION_INVALID`; `ifc_engine/writers/panels.py::write_panels()` — `position_m` là tâm mặt sau, `yaw_deg` là pháp tuyến ra phòng, hộp đùn theo chiều cao; `PredefinedType` `SWITCHBOARD` (main) / `DISTRIBUTIONBOARD`; `Pset_MVP_Link`, `Pset_MVP_Design`; GlobalId `deterministic_global_id("{project_id}:panels", panel_id, "element")`. Layer → `ifc-files/{project_id}/layers/panels/{plan_id}-v{version}.ifc` (`layer_panels`); working model = base + `layer_devices` đã duyệt + `layer_panels` → `{project_id}/working/panels-{plan_id}-v{version}.ifc`; `design_finalize_done` nhận artifact `ifc_layer`. Idempotent như `placement_apply`.
- API: `/projects/{id}/stages/panels/run|draft|draft/operations|approve` (§16.1).

---

## 12. Phase 3 — Đi tuyến, chọn cáp và thiết bị đóng cắt, xuất hồ sơ

### 12.1 Quy trình

| Bước | Nội dung | Stage | Tool | Ai làm |
|---|---|---|---|---|
| 3.1 | Đi tuyến trục: tủ tổng → tủ tầng qua hộp kỹ thuật/trục đứng | `routing` | `routing_list_riser_candidates`, `routing_route_feeders` | Rule (hình học); engine chọn trục (M22) |
| 3.2 | Đi tuyến mạch nhánh: tủ → thiết bị (đi nối tiếp), chọn âm tường/âm trần/trên máng; ra chiều dài + dự phòng | `routing` | `routing_route_circuits` | Rule (hình học) |
| — | Kiểm tra tuyến, lưu, kỹ sư duyệt tuyến | `routing` | `routing_validate`, `routing_save_draft`, `routing_modify_draft` | Rule + Kỹ sư |
| 3.3 | Phương pháp lắp đặt + hệ số giảm dòng | `sizing` | `sizing_assign_installation` | Rule |
| 3.4 | Chọn sơ bộ In và tiết diện cáp: Ib ≤ In ≤ Iz' | `sizing` | `sizing_select_cable_protection` | Rule |
| 3.5 | Kiểm tra sụt áp cộng dồn; không đạt → tăng tiết diện, quay lại 3.4 | `sizing` | `sizing_check_voltage_drop` | Rule (vòng lặp) |
| 3.6 | Ngắn mạch: Ik max → Icu; Ik min → cắt tức thời; nhiệt k²S²; không đạt → quay lại 3.4 | `sizing` | `sizing_check_short_circuit` | Rule (vòng lặp) |
| 3.7 | Chọn RCCB/RCBO, CB tổng/feeder, chọn tủ theo module | `sizing` | `sizing_select_rcd_and_cabinets` | Rule |
| 3.8 | Kích thước ống luồn/máng cáp theo hệ số lấp đầy | `sizing` | `sizing_size_containment` | Rule |
| 3.9 | Kiểm tra tổng thể, SLD hoàn chỉnh, lưu draft, kỹ sư review và sửa | `sizing` | `sizing_validate`, `sld render`, `sizing_modify_draft`, `sizing_explain_entity` | Agent + Kỹ sư |
| 3.10 | Ghi IFC (cáp, ống/máng, CB, mạch), xuất IFC cuối + CSV | `sizing` apply → `export` | `design_apply`, `export_build` | Rule (system) |

Bước 3.3–3.8 chạy bằng **một engine tất định** `engines/sizing/runner.py::run_sizing()` khi stage `sizing` bắt đầu (system gọi `sizing_run`). Các tool 3.3–3.8 vẫn được đăng ký riêng để test, để Agent gọi lại khi giải thích, và để chạy lại một phần.

### 12.2 Payload routing

```python
# contracts/routing.py
SegmentZone = Literal[
    "ceiling",  # đi ngang trong không gian trần / dưới sàn trên
    "wall_chase",  # đi dọc âm tường (xuống/lên thiết bị)
    "wall_horizontal",  # đi ngang âm tường (khi không có trần)
    "floor_screed",  # đi trong lớp vữa sàn (dự phòng)
    "shaft",  # trong hộp kỹ thuật / trục đứng
    "panel_entry",  # đoạn vào tủ
    "device_entry",  # đoạn vào thiết bị
]


class RouteSegment(Contract):
    segment_id: str
    start: Point3
    end: Point3  # đoạn thẳng; luôn song song một trục X/Y/Z
    zone: SegmentZone
    storey_id: GlobalId
    space_id: GlobalId | None
    host_ids: list[GlobalId]  # tường/sàn/trần mà đoạn nằm trong hoặc xuyên qua
    containment_id: str | None
    length_m: float


class Route(Contract):
    route_id: str
    owner_type: Literal["circuit", "feeder"]
    owner_id: str  # circuit_id hoặc feeder_id
    from_panel_id: str | None  # None với feeder từ điểm đấu nối nguồn
    stops: list[str]  # thứ tự device_id (mạch nhánh) hoặc [downstream_panel_id]
    segments: list[RouteSegment]
    length_geometric_m: float
    length_allowance_m: float  # dự phòng đầu tủ + đầu thiết bị + % (từ playbook)
    length_total_m: float
    riser_id: str | None = None
    via_points: list[Point3] = []  # F023: điểm bắt buộc đi qua (đã bắt vào nút đồ thị gần nhất)
    meta: EntityMeta


class RiserCandidate(Contract):
    riser_id: str
    kind: Literal["shaft_space", "wall_chase", "stair_wall"]
    space_id: GlobalId | None
    host_id: GlobalId | None
    axis_point_m: Point3  # điểm trên mặt phẳng XY của trục đứng
    storey_ids: list[GlobalId]  # các tầng trục đi qua
    capacity_hint: str | None
    score: float
    score_breakdown: dict[str, float]


class ContainmentRun(Contract):
    containment_id: str
    kind: Literal["conduit", "tray", "trunking"]
    install: Literal[
        "embedded_wall",
        "embedded_ceiling",
        "embedded_floor",
        "surface",
        "in_shaft",
        "above_ceiling",
    ]
    path: list[Point3]  # polyline trục ống/máng
    storey_id: GlobalId
    route_ids: list[str]
    meta: EntityMeta


class RoutingPayload(Contract):
    schema_version: Literal[1] = 1
    routing_graph_revision: Sha256
    risers: list[RiserCandidate]  # trục đã chọn
    routes: list[Route]
    containments: list[ContainmentRun]
```

### 12.3 Đồ thị đi tuyến (`engines/routing/graph.py`)

Đồ thị 3D **trực giao** (mọi cạnh song song trục X, Y hoặc Z), dựng từ working model (kiến trúc + thiết bị + tủ) và tham số `quy_tac_tuyen_day`.

1. **Mặt phẳng đi ngang mỗi tầng:** `z_route = ceiling_z_m + KHOANG_HO_TRAN_M` (trong không gian trần). Không có trần → `z_route = slab_above_bottom_z_m − CACH_DAY_SAN_M`, issue `GEOMETRY_MISSING` (warning). **M23:** `z_route` nằm trong chiều cao một dầm (bbox nới `KHOANG_CACH_VAT_CAN_M`) → hạ xuống đáy dầm − `KHOANG_CACH_VAT_CAN_M` (lặp tới khi không còn dầm nào chứa `z_route`), không thấp hơn trần cao nhất của tầng (tầng không trần: không thấp hơn sàn); đã hạ → `GEOMETRY_MISSING` info; không hạ được → giữ nguyên, `GEOMETRY_MISSING` warning (dầm chặn).
2. **Nút lưới:** trong mỗi `IfcSpace`, lưới bước `BUOC_LUOI_TUYEN_M` cắt theo đa giác sàn, co vào cách tường `CACH_TUONG_M`; mép giáp thông tầng không có tường thì không co, để lối hẹp ven thông tầng không bị cắt đôi (2026-12-26). Thêm nút **dọc theo mặt tường** (đi sát tường được ưu tiên). **M23 – vùng không có IfcSpace** (hành lang, cầu thang, phòng thiếu): mỗi tầng, vùng = (hợp các phòng có che phía trên, đóng hình thái bán kính `UNMODELED_GAP_M/2` = 1,5 m, cắt theo bao lồi) ∪ (bao lồi các phòng ∩ phòng tầng dưới), trừ mọi phòng, mở hình thái bỏ khe hẹp hơn `max(bề dày tường/2 + GEOMETRY_TOL_M, UNMODELED_MIN_WIDTH_M/2)` (0,6 m). Mỗi mảnh thành một lưới suy ra (nút/cạnh `space_id = None`), mang các tường của tầng nằm sát biên; issue `GEOMETRY_MISSING` info. `UNMODELED_GAP_M`, `UNMODELED_MIN_WIDTH_M` là dung sai mô hình hóa kiến trúc (như `GEOMETRY_TOL_M`), không phải thông số kỹ thuật điện.
3. **Xuyên tường giữa phòng:** cạnh nối hai phòng kề nhau qua tường chung tại `z_route`; ưu tiên vị trí trên cửa đi. Tường thuộc nhóm cấm (playbook) → không tạo cạnh. **M23 (quyết định người dùng 2026-12-22):** không dựa vào cờ `IsExternal` của IFC (Revit hay xuất mọi tường `True`): `infer_internal_walls` đặt `is_external=False` cho tường có không gian cùng tầng ở **cả hai phía**; cạnh xuyên chỉ nối hai lưới nằm hai phía tường. **Tường kép** (hai tường song song, mỗi tường thuộc phòng một phía, khoảng cách trục ≤ tổng nửa bề dày + `GEOMETRY_TOL_M`) → một cạnh xuyên cả hai, `host_ids` gồm cả hai tường. **Biên mở** (hai vùng chạm nhau, đoạn biên chung không có tường, ví dụ phòng khách–bếp không gian mở) → cạnh `kind="open_boundary"`, `host_ids=[]`.
4. **Vật cản:** dầm (`IfcBeam`), cột (`IfcColumn`), lỗ mở: cạnh giao bbox vật cản (đã nới `KHOANG_CACH_VAT_CAN_M`) bị loại; xuyên dầm không được phép.
5. **Đoạn xuống thiết bị:** từ hình chiếu thiết bị trên `z_route` (trên mặt tường host) đi thẳng đứng trong tường tới `position_m` → zone `wall_chase`. Thiết bị gắn trần: nối trực tiếp tại `z_route`. **M23:** đoạn đứng bị vật cản chặn (ổ cắm dưới cửa sổ, công tắc cạnh cột) → thêm đường vòng: đi ngang âm tường host (cùng cao độ thiết bị) tới đường lưới gần nhất mỗi phía, thuộc lưới của bất kỳ vùng cùng tầng có tường host (tối đa `DETOUR_TRIES` đường), mà đoạn ngang và đoạn đứng đều thông (`kind="device_detour"`). Vật cản chứa chính điểm thiết bị (thiết bị gắn trên mặt cột/dầm) là kết cấu đỡ: được miễn cho đoạn của thiết bị đó (đoạn đứng từ đường vòng vẫn phải thông hoàn toàn). Đồ thị nêu các cạnh được miễn ở `RoutingGraph.exempt_spans`; `routing_validate` dùng đúng danh sách này.
6. **Đoạn vào tủ:** từ đỉnh tủ đi thẳng đứng lên `z_route` → `panel_entry`.
7. **Trục đứng:** với mỗi `RiserCandidate`, cạnh thẳng đứng nối `z_route` các tầng liên tiếp → zone `shaft` (hoặc `wall_chase` với trục âm tường).
8. **Trọng số cạnh:** `length_m × zone_cost[zone] × space_cost[space_type]`, các hệ số trong `quy_tac_tuyen_day` (ví dụ đi qua WC đắt hơn, hành lang rẻ hơn).
9. `routing_graph_revision` = hash(phiên bản thuật toán `GRAPH_ALGORITHM`, model_revision, hash các layer đầu vào, tham số tuyến).

Ứng viên trục âm tường (`engines/routing/risers.py`): điểm trục cạnh tường nằm trong hình chiếu dầm/cột (nới `KHOANG_CACH_VAT_CAN_M`) → dời dần ra xa tường / dọc tường theo bước `CACH_TUONG_M` (tối đa `RISER_NUDGE_STEPS` bước mỗi hướng) tới điểm thông; không có điểm thông → không thành ứng viên (M23).

**M24 – thông tầng (quyết định người dùng 2026-12-23):** đồ thị đọc `SpaceGeometry.ceiling_zones` (`kind="thong_tang"`, M19).
- Không cạnh nào băng qua khoảng thông tầng, từ sàn phòng tới mặt che thật (nên gồm cả cao độ tầng trên). Dây vòng qua phần có trần, hoặc đi ngang âm tường sát tường quanh nó (trong `CACH_TUONG_M`): cạnh đó mang zone `wall_horizontal` và tường host. Playbook thiếu hệ số `wall_horizontal` → `PLAYBOOK_MISSING_DATA`.
- `inferred_areas()` và ứng viên trục trừ phần thông tầng: không có sàn thì không có vùng đi tuyến hay trục.
- `routing_validate` dùng cùng `RoutingGraph.voids`: đoạn băng qua → `ROUTE_THROUGH_FORBIDDEN_ZONE` với `data.check = "void"`.
- Thiết bị treo giữa thông tầng (đèn thả) → không nối được, `NO_ROUTE`. Vùng `ho_troi` chưa xét.
- Lỗ sàn trong hộp kỹ thuật (`space_type = "hop_ky_thuat"`) không phải thông tầng: `shaft_area()` được trừ khỏi mọi vùng trên, nên trục đứng đi trong hộp được.

**M24:** vùng sàn không có `IfcSpace` do `inferred_areas()` (`engines/routing/graph.py`, đồ thị dùng chung) suy ra cũng tính là chỗ trục đi qua được. Tường IFC ghi là tường ngoài nhưng giữa tường có phòng hoặc vùng suy ra ở cả hai phía thì vẫn là ứng viên. Engine không gợi ý trục sát tường bao thật.

Đồ thị cache trong bộ nhớ process theo `routing_graph_revision` (networkx `Graph`).

### 12.4 Tool routing

#### `routing_list_riser_candidates` — agent · Rule · `engines/routing/risers.py`

```python
class ListRiserInput(Contract):
    max_candidates: int = Field(default=5, ge=1, le=20)


class ListRiserOutput(Contract):
    candidates: list[RiserCandidate]
```

Ứng viên: `IfcSpace` nhận diện là hộp kỹ thuật (theo `quy_tac_doi_tuong`), tường cạnh cầu thang, tường chung chồng thẳng hàng qua các tầng. Điểm = tổng khoảng cách từ trục tới các tủ + phạt quy tắc.

#### `routing_route_feeders` — agent · Rule + Agent chọn trục · `engines/routing/router.py`

```python
class RouteFeedersInput(Contract):
    riser_id: str  # Agent chọn từ candidates
    feeder_ids: list[str] | None = None  # None = tất cả


class RouteFeedersOutput(Contract):
    routes: list[Route]
    containments: list[ContainmentRun] = []  # F023: trunking chung trong trục + ống riêng từng đoạn
    issues: list[Issue]
```

Thuật toán: với mỗi feeder, đường ngắn nhất (A*, heuristic Manhattan) từ tủ cấp trên → chân trục → dọc trục → tủ cấp dưới. Các feeder cùng trục đi chung một `ContainmentRun` loại `tray`/`trunking` trong trục.

#### `routing_route_circuits` — agent · Rule · `engines/routing/router.py`

```python
class RouteCircuitsInput(Contract):
    circuit_ids: list[str] | None = None  # None = tất cả mạch chưa khóa


class RouteCircuitsOutput(Contract):
    routes: list[Route]
    containments: list[ContainmentRun]
    issues: list[Issue]
```

Thuật toán cho mỗi mạch:

1. **Thứ tự đi qua thiết bị (stops):** ma trận khoảng cách bằng đường ngắn nhất trên đồ thị giữa tủ và các thiết bị; lấy **láng giềng gần nhất** xuất phát từ tủ, cải thiện bằng **2-opt**; công tắc đứng ngay trước nhóm đèn nó điều khiển. Mạch `dedicated`: một stop.
2. **Ghép đường:** nối các đoạn đường ngắn nhất tủ→stop₁→stop₂…; gộp đoạn thẳng liền kề cùng zone; mỗi thiết bị có đoạn `device_entry` đi xuống/lên rồi quay lại `z_route` (đi vòng xuống-lên trong cùng rãnh tường được tính hai lần chiều dài).
3. **Chiều dài:** `length_geometric_m` = tổng đoạn; `length_allowance_m = DU_PHONG_DAU_TU_M + n_stops × DU_PHONG_DAU_THIET_BI_M + length_geometric_m × DU_PHONG_CHIEU_DAI_PCT/100`.
4. **Gán ống/máng** (`engines/routing/containment_paths.py`):
   - Mặc định mỗi mạch một ống luồn riêng (`conduit`) dọc tuyến, `install` theo zone.
   - Đoạn `ceiling` hoặc `shaft` có ≥ `SO_MACH_TOI_THIEU_DUNG_MANG` mạch đi chung → gom thành `tray`/`trunking` dùng chung; ống riêng chỉ còn ở phần tách khỏi máng.

#### `routing_validate` — agent · Rule · `engines/validation/routing.py`

Input: `payload: RoutingPayload`. Kiểm tra: mỗi mạch/feeder có đúng một route; route liên tục (đầu đoạn sau = cuối đoạn trước, sai số 1 mm); đoạn trực giao; không xuyên vật cản/vùng cấm (`ROUTE_THROUGH_FORBIDDEN_ZONE`; trừ phần đoạn nằm trọn trên cạnh nối thiết bị sát cột/dầm mà đồ thị đã miễn cho đúng vật cản đó, §12.3); mọi stop là device của mạch; mỗi đoạn có `containment_id`; containment chứa đúng route đi qua nó. Output: `ValidationReport`.

F023: lỗi cấu trúc dùng `ROUTE_INVALID` (`data.check`, §8.5); thiếu route của mạch (trừ `spare`/mạch rỗng) → `NO_ROUTE` error, feeder từ điểm đấu nối nguồn (ngoài đồ thị) → `NO_ROUTE` warning; `via_points` phải nằm trên tuyến; trường khóa → `LOCK_CONFLICT`. Vật cản = hộp dầm/cột/lỗ mở của đồ thị (`RoutingGraph.obstacles`), vùng cấm = zone `cho_phep=false` (`RoutingGraph.forbidden_zones`). `routing_graph_revision` của payload do backend gán.

#### `routing_save_draft` / `routing_get_draft` / `routing_modify_draft` — agent + API

Theo §8.3–8.4. `section` ∈ `routes`, `containments`, `risers`. Thao tác sửa tay MVP hỗ trợ: đổi `riser_id`, đổi thứ tự `stops`, đặt `via_points` (điểm bắt buộc đi qua) cho một route rồi tính lại đường; đổi `kind` của containment. Sửa trực tiếp tọa độ đoạn **không** hỗ trợ.

F023 (`tools/phase3/routing_drafts.py`): `DraftOperation(op="set", entity_type="route", path="riser_id"|"stops"|"via_points")` (`entity_id` = `route_id` hoặc `owner_id`), `entity_type="containment", path="kind"`. `via_points` và `stops` chỉ cho route mạch nhánh (MVP); điểm via bắt vào nút đồ thị gần nhất rồi chèn rẻ nhất vào chuỗi tủ→stops (giữ thứ tự via). Tính lại: mọi mạch nhánh đi lại với stops/via hiện có (tất định) để gom máng lại; mọi feeder đi lại theo trục của chúng. Agent lưu lại payload làm mất trường kỹ sư đã khóa → `LOCK_CONFLICT`.

#### Chạy stage routing bằng engine (M22)

`RoutingRunner` (`workflow/runtime_routing.py`) gọi `RoutingDraftService.routing_run()` (`tools/phase3/routing_drafts.py`), không gọi LLM. Kỹ sư bấm Chạy ở Workbench (`POST /projects/{id}/stages/routing/run`); đối soát tự động §5.4 cũng dùng runner này.

1. **Trục** (`engines/routing/run.py::assign_risers`): feeder nối hai tủ khác tầng đi qua ứng viên đứng đầu của `list_riser_candidates` (xếp theo số tầng có tủ không được phục vụ, điểm, `riser_id`). Feeder cùng tầng hoặc từ điểm đấu nối nguồn không cần trục. Feeder kỹ sư đã khóa `riser_id` giữ trục đó. **Mạch nhánh qua tầng (2026-12-26):** mạch có thiết bị ở tầng khác tầng đặt tủ (nhà một tủ) cũng được gán trục (`crossing_circuits`, `assign_circuit_risers`): trục đã khóa cho mạch → trục đặt tay → trục các tuyến khác đã khóa → ứng viên đứng đầu. Mạch chỉ được đi đúng trục đã gán, mạch cùng tầng không được qua trục; `Route.riser_id` của mạch ghi trục đã đi. Các tầng có thiết bị của mạch qua tầng được tính là tầng trục phải tới, cả khi xếp ứng viên lẫn khi kiểm tra điểm đặt tay. Khóa, `RISER_UNCONFIRMED`, chọn trục và đặt trục tay áp dụng như feeder; đặt trục tay khi có mạch qua tầng thì mọi mạch nhánh đi lại để gom máng. Trong trục, mạch đi ống/máng riêng, chưa gộp chung với run trục của feeder. Không có ứng viên thì mạch đó `NO_ROUTE`. Không có ứng viên mà có feeder khác tầng → feeder đó `NO_ROUTE` (error, chặn duyệt) kèm cảnh báo về trục; nhà không có feeder hay mạch khác tầng thì không báo gì về trục.
   **M23 – kỹ sư chọn và khóa trục:** payload lưu mọi ứng viên ở `RoutingPayload.riser_candidates` (section `riser_candidates` của `GET /stages/routing/draft`). Trục engine tự chọn chỉ là gợi ý: feeder đi qua trục chưa khóa `riser_id` → `RISER_UNCONFIRMED` (warning, không chặn duyệt). Trên mặt bằng, ứng viên hiện mờ, trục đang dùng hiện vàng (chưa khóa) hoặc có chấm khóa; bấm ứng viên → "Chọn trục này và khóa" gửi `POST /stages/routing/draft/operations` với `set route.riser_id` cho mọi feeder nối hai tủ khác tầng (`riserLockOps` trong `api/static/ui.js`), kỹ sư sửa nên trường được khóa; chạy lại giữ trục đó.
   **M24 – kỹ sư tự đặt trục (quyết định người dùng 2026-12-23):** nút "Đặt trục đứng" → bấm một điểm → `POST /projects/{id}/stages/routing/riser` (`PlaceRiserInput`; `dry_run=true` chỉ kiểm tra). `check_riser_point()` (`engines/routing/risers.py`) đòi mọi tầng từ tủ thấp nhất tới tủ cao nhất có phòng hoặc vùng suy ra tại điểm đó và tránh dầm/cột; điểm sát tường, trong tường hoặc dưới dầm được dời tối đa `RISER_NUDGE_STEPS` bước `CACH_TUONG_M`. Trong nhà vệ sinh hoặc không sát tường → cảnh báo, vẫn lưu được; tường bao vẫn đặt được. `RoutingDraftService.place_riser()` đi thử feeder và trả chiều dài mới so với hiện tại; lưu thì tạo version mới: trục `kind="engineer"` thay mọi trục cũ, mọi feeder khác tầng khóa `riser_id` (kể cả feeder trước đó `NO_ROUTE`). Chỉ làm được khi routing `in_review`; hoàn tác như mọi thao tác. Chạy lại giữ trục này cả khi lượt đó không đi được tuyến qua nó. Chọn một ứng viên của engine thì trục tự đặt bị thay. Không có tool MCP nào cho việc này. Điểm nằm trong khoảng thông tầng bị từ chối (`no_floor`).
   Lý do cụ thể từ đồ thị (thiết bị/tủ không nối được, phòng không trần, vùng suy ra, hạ mặt phẳng dưới dầm) được thêm vào kiểm tra của bản nháp.
2. **Feeder** đi theo từng nhóm trục bằng `route_feeders`; **mạch nhánh** (không phải `spare`, có thiết bị) đi một lượt bằng `route_circuits` để gom máng chung. Mạch kỹ sư đã khóa `stops`/`via_points` đi lại đúng thứ tự/điểm đó (`locked_orders`); `stops` khóa không còn khớp thiết bị của mạch thì engine tự xếp lại và kiểm tra báo `LOCK_CONFLICT`.
3. Ống/máng có `kind` kỹ sư đã khóa giữ `kind` cũ khi `containment_id` không đổi.
4. Lưu một revision `created_by="system"`, thực thể mới `origin="rule"`, thực thể kỹ sư đã khóa giữ `origin` và `locked_fields`. Kết quả trùng bản nháp mới nhất → không tạo version mới; `request_id` = `routing:run:` + hash(bản nền, payload).
5. Thiếu tham số → `PlaybookBlocked` → `TransitionError(code=PLAYBOOK_MISSING_DATA)`, không lưu.

Tool đi tuyến cũ vẫn đăng ký cho API/test; `TOOLSETS[routing]` chưa đổi (phần MCP làm sau).

#### Duyệt routing

Duyệt `routing` chỉ ghi DB (không ghi IFC). Orchestrator tự gọi `run_stage(sizing)`.

### 12.5 Payload sizing

```python
# contracts/sizing.py
InstallMethod = Literal[
    "A1", "A2", "B1", "B2", "C", "D1", "D2", "E", "F"
]  # TCVN 7447-5-52 / IEC 60364-5-52


class InstallationCondition(Contract):
    route_id: str
    governing_segment_id: str  # đoạn có điều kiện xấu nhất
    method: InstallMethod
    ambient_c: float
    k_temperature: float
    grouped_circuits: int  # số mạch mang tải đi chung tại đoạn xấu nhất
    k_grouping: float
    k_other: float = 1.0
    k_total: float
    # F024: cách điện dùng tra k_temperature (cách điện cho k_total nhỏ nhất trong các cách điện
    # có cả ở bảng Iz và catalog cáp); 3.4 chỉ chọn cáp cùng cách điện.
    insulation: Literal["PVC", "XLPE"] | None = None


class CableSpec(Contract):
    catalog_id: str
    material: Literal["Cu", "Al"]
    insulation: Literal["PVC", "XLPE"]
    cores: int
    phase_mm2: float
    neutral_mm2: float | None
    pe_mm2: float | None
    outer_diameter_mm: float
    r20_ohm_per_km: float
    x_ohm_per_km: float
    k_thermal: float  # hệ số k cho k²S² (ví dụ 115 Cu/PVC, 143 Cu/XLPE)
    designation: str  # ví dụ "Cu/PVC/PVC 3×2,5 mm²"


class ProtectionSpec(Contract):
    protective_device_id: str
    catalog_id: str
    kind: Literal["mcb", "mccb", "rccb", "rcbo", "isolator"]
    in_a: float
    poles: int
    curve: Literal["B", "C", "D"] | None
    breaking_capacity_ka: float | None  # Icn (MCB) hoặc Icu (MCCB)
    idn_ma: int | None
    rcd_type: Literal["AC", "A", "F", "B"] | None
    modules: float  # bề rộng tính theo module 17,5 mm
    i2t_a2s: float | None  # năng lượng cho qua (nếu catalog có)


class OverloadCheck(Contract):
    ib_a: float
    in_a: float
    iz_a: float
    i2_a: float
    ok: bool  # ib ≤ in ≤ iz và i2 ≤ 1,45 iz


class VoltageDropCheck(Contract):
    du_own_pct: float  # sụt áp riêng của tuyến này
    du_upstream_pct: float  # cộng dồn từ nguồn tới đầu tuyến
    du_total_pct: float
    limit_pct: float
    ok: bool


class ShortCircuitCheck(Contract):
    ik_max_origin_ka: float  # tại điểm đặt thiết bị bảo vệ (thanh cái)
    ik_min_end_ka: float  # cuối tuyến
    breaking_ok: bool  # Icn/Icu ≥ Ik max
    disconnection_ok: bool  # Ik min ≥ dòng cắt tức thời (TN) hoặc RA·IΔn ≤ 50 V (TT)
    thermal_ok: bool | None  # None khi thiếu i2t → warning
    loop_impedance_ohm: float


class LineSizing(Contract):
    sizing_id: str
    owner_type: Literal["circuit", "feeder"]
    owner_id: str
    route_id: str
    phases: list[PhaseName]
    length_m: float
    ib_a: float
    installation: InstallationCondition
    protection: ProtectionSpec
    cable: CableSpec
    overload: OverloadCheck
    voltage_drop: VoltageDropCheck
    short_circuit: ShortCircuitCheck
    iterations: int  # số lần tăng tiết diện/In
    meta: EntityMeta


class RcdSelection(Contract):
    rcd_group_id: str
    protection: (
        ProtectionSpec | None
    )  # RCCB; None khi implementation="per_circuit_rcbo" (RCBO nằm ở LineSizing.protection)
    upstream_in_a: float
    sum_downstream_in_a: float
    ok: bool
    meta: EntityMeta


class PanelSelection(Contract):
    panel_id: str
    main_protection: ProtectionSpec  # CB tổng của tủ (hoặc isolator)
    cabinet_catalog_id: str
    cabinet_dimensions_m: Dimensions
    modules_used: float
    modules_available: int
    spare_pct: float
    busbar_ik_max_ka: float
    meta: EntityMeta


class ContainmentSizing(Contract):
    containment_id: str
    catalog_id: str
    kind: Literal["conduit", "tray", "trunking"]
    size_label: str  # ví dụ "D20", "100×50"
    fill_pct: float
    fill_limit_pct: float
    cable_sizing_ids: list[str]
    meta: EntityMeta


class SizingPayload(Contract):
    schema_version: Literal[1] = 1
    routing_ref: RevisionRef
    panels_ref: RevisionRef
    supply_profile_id: str
    lines: list[LineSizing]  # feeder + mạch nhánh
    rcd_selections: list[RcdSelection]
    panel_selections: list[PanelSelection]
    containment_sizings: list[ContainmentSizing]
    unresolved: list[Issue] = Field(default_factory=list)  # lỗi engine không tự giải được
```

### 12.6 Tool sizing

Mọi tool sizing nhận dữ liệu làm việc của engine (`SizingWorkspace`: panels payload, routing payload, catalog và tham số đã ghim) qua `bound`, Agent chỉ truyền id.

#### `sizing_assign_installation` (3.3) — system/agent · `engines/sizing/installation.py`

```python
class AssignInstallationInput(Contract):
    route_ids: list[str] | None = None


class AssignInstallationOutput(Contract):
    conditions: list[InstallationCondition]
```

Ánh xạ `(zone, containment.install, containment.kind)` → `InstallMethod` theo bảng `phuong_phap_lap_dat`. Với mỗi route: duyệt mọi đoạn, tính `k_temperature` (theo `ambient_c` của zone và cách điện), `k_grouping` (số mạch mang tải trong cùng containment tại đoạn đó, tra `he_so_nhom_mach`); **đoạn có `k_total` nhỏ nhất** là `governing_segment_id`.

Chi tiết F024 (`engines/sizing/installation.py`):

- Khớp `phuong_phap_lap_dat`: `zone ∈ vung_ap_dung`, `containment.kind ∈ kieu_ong_mang` (`'none'` khi đoạn không có ống/máng), `containment.install ∈ kieu_lap` (bỏ qua khi không có ống/máng); nhiều dòng khớp → phương pháp đứng trước theo thứ tự A1, A2, B1, B2, C, D1, D2, E, F.
- `ambient_c` = `quy_tac_tuyen_day.nhiet_do_moi_truong_c` của zone; `k_temperature` tra `he_so_hieu_chinh_nhiet_do` (`dat` với D1/D2, còn lại `khong_khi`) tại nhiệt độ bằng hoặc cao hơn gần nhất.
- Số mạch chung = số route có đoạn cùng `containment_id` **chồng hình học** lên đoạn đang xét; 1 mạch → `k_grouping = 1`; nhiều mạch → dòng `he_so_nhom_mach` có phương pháp trong `ma_phuong_phap`, `so_mach` nhỏ nhất ≥ n (vượt bảng → dòng lớn nhất), nhiều `kieu_bo_tri` → hệ số nhỏ nhất.
- Bảng rỗng (`phuong_phap_lap_dat`, `kha_nang_mang_dong_cap`, `he_so_hieu_chinh_nhiet_do`, `he_so_nhom_mach`, `quy_tac_tuyen_day`) → `status="blocked"` + `PLAYBOOK_MISSING_DATA`; thiếu dòng cho một route → issue `PLAYBOOK_MISSING_DATA` (`data.table`), bỏ route.

#### `sizing_select_cable_protection` (3.4) — system/agent · `engines/sizing/cable.py`, `protection.py`

```python
class SelectCableProtectionInput(Contract):
    owner_ids: list[str] | None = None
    min_phase_mm2_override: dict[str, float] = Field(
        default_factory=dict
    )  # do vòng lặp 3.5/3.6 đặt


class SelectCableProtectionOutput(Contract):
    lines: list[LineSizing]  # voltage_drop/short_circuit chưa tính (ok=False, giá trị 0)
```

Thuật toán ở [§13.2](#132-chọn-in-và-tiết-diện-34).

Chi tiết F024 (`engines/sizing/cable.py`, `protection.py`; tool `tools/phase3/sizing_tools.py::SizingTools`):

- Loại thiết bị: mạch thuộc nhóm RCD `per_circuit_rcbo` → `rcbo`; còn lại `mcb` rồi `mccb`. Số cực: 1 pha → 1 hoặc 2; 3 pha → 3 hoặc 4. Mục catalog không ghi đường cong được coi là có đường cong mặc định của `CircuitRule` (feeder không có `CircuitRule` nên cần đường cong ghi trong catalog; MCB ghi loại C từ migration `20261223000001`); mục thiếu `so_mo_dun` bị loại.
- Cáp: cùng vật liệu của dòng Iz, cùng cách điện của `InstallationCondition.insulation`, 1 lõi hoặc ≥ số lõi mang tải, đủ `duong_kinh_ngoai_mm`, `r20_ohm_km`, `he_so_k` (`x_ohm_km` NULL → `LAMBDA_MAC_DINH_OHM_M`). Hòa tiết diện → Iz bảng lớn hơn, rồi `catalog_id`.
- Không có dòng Iz cho (cách điện, lõi mang tải, phương pháp) hoặc không có cáp catalog đủ số liệu → `PLAYBOOK_MISSING_DATA`; thiếu `CircuitRule` → `PLAYBOOK_MISSING_DATA`; MCCB thiếu `i2_a` → `PLAYBOOK_MISSING_DATA`; không có In/tiết diện đủ lớn hoặc thiếu Ib → `OVERLOAD_COORDINATION_FAILED`; tuyến chưa có route → `NO_ROUTE` (warning). Tuyến lỗi không có `LineSizing`.
- `sizing_id`, `protective_device_id` = UUID5 theo `(owner_type, owner_id)`.

#### `sizing_check_voltage_drop` (3.5) — system/agent · `engines/sizing/voltage_drop.py`

```python
class CheckVoltageDropInput(Contract):
    owner_ids: list[str] | None = None


class CheckVoltageDropOutput(Contract):
    results: list["VoltageDropResult"]


class VoltageDropResult(Contract):
    owner_id: str
    check: VoltageDropCheck
    suggested_phase_mm2: float | None  # tiết diện nhỏ nhất đạt, None nếu không có
```

Chi tiết F025 (`engines/sizing/voltage_drop.py`, tool `SizingTools.sizing_check_voltage_drop`):

- Tool kiểm tra trên kết quả 3.4 mới của mọi tuyến (cần feeder để cộng dồn), chưa qua vòng lặp.
- `R` = `r20_ohm_per_km` catalog × `RHO_<VL>_LAM_VIEC_OHM_MM2_M / RHO_<VL>_20_OHM_MM2_M`; `cosφ` của mạch/feeder (mạch thiếu → `CircuitRule.default_power_factor`; thiếu hẳn → `PLAYBOOK_MISSING_DATA`, bỏ tuyến). `U0` = `nguon_cap` của `panels.supply_profile_id`.
- `du_upstream` = tổng `du_own` của chuỗi feeder từ điểm đấu nối tới tủ đầu tuyến; feeder không có sizing → cảnh báo `NO_ROUTE`, không cộng.
- Giới hạn mạch nhánh: min `lop_dau_cuoi.gioi_han_sut_ap_pct` của các lớp đầu cuối cùng `circuit_group` → `CircuitRule.voltage_drop_limit_pct` → `SUT_AP_MAX_CHIEU_SANG_PCT`/`SUT_AP_MAX_KHAC_PCT`. Feeder: giới hạn nhỏ nhất của các mạch phía sau.
- `suggested_phase_mm2`: đạt → tiết diện hiện tại; không đạt → tiết diện nhỏ nhất (cáp 3.4 chọn được, cùng vật liệu/cách điện/phương pháp) đạt và ≤ `TIET_DIEN_TOI_DA_MACH_NHANH_MM2`/`TIET_DIEN_TOI_DA_FEEDER_MM2` (issue `VOLTAGE_DROP_EXCEEDED`); không có → `None` + `VOLTAGE_DROP_UNRESOLVABLE`. Cáp bị khóa → `VOLTAGE_DROP_EXCEEDED` kèm `data.locked_fields`.

#### `sizing_check_short_circuit` (3.6) — system/agent · `engines/sizing/short_circuit.py`

```python
class CheckShortCircuitInput(Contract):
    owner_ids: list[str] | None = None


class CheckShortCircuitOutput(Contract):
    results: list["ShortCircuitResult"]
    busbars: list["BusbarFault"]


class ShortCircuitResult(Contract):
    owner_id: str
    check: ShortCircuitCheck
    suggested_action: (
        Literal["none", "increase_section", "change_curve", "increase_breaking_capacity", "add_rcd"]
        | None
    )


class BusbarFault(Contract):
    panel_id: str
    ik_max_ka: float
    ik_min_ka: float
```

Chi tiết F025 (`engines/sizing/short_circuit.py`, tool `SizingTools.sizing_check_short_circuit`):

- `Zs` mỗi pha: `r_source_mohm` + `x_source_mohm`; hoặc `ik3_ka` (3 pha `c_max·Un/(√3·Ik3)`, 1 pha `c_max·U0/(2·Ik)`); hoặc `transformer_kva` + `uk_pct` (`uk·Un²/S`). Chỉ biết `|Zs|` → Ik max coi thuần kháng, Ik min coi thuần trở (phía an toàn). `Zs_loop = 2·Zs`. Thiếu cả ba → `blocked` + `PLAYBOOK_MISSING_DATA`.
- R cáp lấy `r20_ohm_per_km` catalog; Ik min × `HE_SO_RHO_NGAN_MACH`; PE quy đổi theo tỉ lệ tiết diện pha/PE. Ik max tại tủ đặt thiết bị (feeder từ nguồn: tại điểm đấu nối); 3 pha theo pha của feeder cấp vào tủ.
- TN: đạt khi `Ik_min ≥ HE_SO_CAT_TUC_THOI_<đường cong> × In` hoặc tuyến có RCD (RCBO, nhóm RCCB chung qua `required_idn_ma`) và `Ik_min ≥ IΔn`; thiết bị không có đường cong và không RCD → `PLAYBOOK_MISSING_DATA`. TT: bắt buộc RCD, `RA·IΔn ≤ 50 V` (50 V là hằng tiêu chuẩn trong code), `RA` = `nguon_cap.dien_tro_noi_dat_ra_ohm`, thiếu → tham số `DIEN_TRO_NOI_DAT_RA_OHM`, thiếu cả hai → `blocked`.
- Thiếu Icn → `PLAYBOOK_MISSING_DATA` (`breaking_ok=False`). Thứ tự `suggested_action`: `increase_breaking_capacity` → (cắt không đạt) TT `add_rcd`; TN `increase_section` (còn tiết diện ≤ tối đa) → `change_curve` (có đường cong cho phép thấp hơn) → `add_rcd` → (nhiệt fail) `increase_section`.

#### `sizing_select_rcd_and_cabinets` (3.7) — system/agent · `engines/sizing/protection.py`, `cabinet.py`

```python
class SelectRcdCabinetsInput(Contract):
    panel_ids: list[str] | None = None


class SelectRcdCabinetsOutput(Contract):
    rcd_selections: list[RcdSelection]
    panel_selections: list[PanelSelection]
    feeder_protection_updates: list[LineSizing]  # CB đầu feeder cập nhật theo chọn lọc
```

#### `sizing_size_containment` (3.8) — system/agent · `engines/sizing/containment.py`

```python
class SizeContainmentInput(Contract):
    containment_ids: list[str] | None = None


class SizeContainmentOutput(Contract):
    sizings: list[ContainmentSizing]
```

#### `sizing_run` — system · `engines/sizing/runner.py`

Chạy 3.3 → 3.8 với vòng lặp; dùng khi vào stage và khi đối soát.

```python
class SizingRunInput(Contract):
    mode: Literal["full", "affected_only"] = "full"
    affected_owner_ids: list[str] = Field(default_factory=list)


class SizingRunOutput(Contract):
    payload: SizingPayload
    iterations_total: int
    unresolved: list[Issue]
```

```python
# giả mã runner
def run_sizing(ws: SizingWorkspace, mode, affected) -> SizingPayload:
    conds = assign_installation(ws)  # 3.3
    lines = select_cable_protection(ws, conds)  # 3.4
    for _ in range(ws.params["SO_VONG_LAP_TOI_DA"]):  # mặc định 10
        changed = False
        for vd in check_voltage_drop(ws, lines):  # 3.5 (từ gốc xuống lá)
            if not vd.check.ok:
                changed |= upsize(lines, vd.owner_id, vd.suggested_phase_mm2)
        for sc in check_short_circuit(ws, lines):  # 3.6
            if not sc.check.ok:
                changed |= apply_sc_action(lines, sc)
        if not changed:
            break
        lines = select_cable_protection(ws, conds, overrides=lines)  # 3.4 lại với tiết diện mới
    rcd, panels = select_rcd_and_cabinets(ws, lines)  # 3.7
    containment = size_containment(ws, lines)  # 3.8
    return build_payload(lines, rcd, panels, containment, unresolved=collect_failures(...))
```

- Thay đổi tiết diện **feeder** làm đổi tổng trở phía sau → vòng lặp xử lý từ gốc xuống lá trong mỗi lượt.
- Đã tới `TIET_DIEN_TOI_DA_MM2` mà vẫn không đạt → `VOLTAGE_DROP_UNRESOLVABLE` vào `unresolved`; Agent ở bước 3.9 phải giải thích; phương án sửa lấy từ `proposal_find` (M42).
- Trường bị khóa (ví dụ kỹ sư khóa `cable.phase_mm2`) không được tự đổi; nếu kiểm tra fail → issue error.

Chi tiết F025 (`engines/sizing/runner.py::run_sizing`, hiện chạy 3.3 → 3.6; 3.7/3.8 và contract `SizingRunInput/Output` nối ở F026/F027):

- `run_sizing(ws, mode, affected_owner_ids, previous)` trả `SizingLoopResult` (dataclass nội bộ engine: lines đã gắn `voltage_drop`/`short_circuit`/`iterations`, kết quả 3.5/3.6, `busbars`, `unresolved`, `iterations_total`).
- Mỗi lượt: chọn lại 3.4 với `min_phase_mm2_override` và Icn tối thiểu (`min_breaking_ka_override`, nội bộ engine); feeder không đạt sụt áp, hoặc mạch nhánh không đạt mà feeder trong chuỗi có `du_own > SUT_AP_PHAN_BO_TRUC_PCT` → tăng feeder (tiết diện nhỏ nhất để `du_own ≤` phân bổ, không có thì tối đa) và sang lượt mới; không đổi feeder → tăng mạch nhánh theo `suggested_phase_mm2`, xử lý `increase_section` (tiết diện kế tiếp) và `increase_breaking_capacity` (chỉ khi catalog có thiết bị Icn ≥ Ik max). `change_curve`/`add_rcd` không tự làm.
- `previous`: `locked_fields` bắt đầu bằng `cable`/`protection` → giữ nguyên cáp/thiết bị của bản trước, tính lại quá tải, không tăng; kiểm tra fail → issue error trong `unresolved`. `affected_only` giữ nguyên tuyến ngoài danh sách.

Chi tiết F026 (`engines/sizing/cabinet.py::select_rcd_and_cabinets`, `engines/sizing/containment.py::size_containment`; `run_sizing` nay chạy 3.3 → 3.8, `run_sizing_loop` chỉ 3.3 → 3.6):

- 3.7 xử lý tủ từ lá lên gốc. "In lớn nhất phía dưới" = CB/RCBO mạch nhánh + CB đầu các feeder ra khỏi tủ (RCCB không tính vì không bảo vệ quá tải). CB tổng tủ (`mcb`/`mccb`, số cực theo pha tủ) phải thêm `Icn/Icu ≥ Ik max` thanh cái; không đạt → `BREAKING_CAPACITY_INSUFFICIENT`. CB đầu feeder vào tủ chưa đủ chọn lọc → chọn lại qua `size_line(min_in_a=…)` (giữ tiết diện ≥ hiện tại, cáp tăng nếu cần Iz); khóa `protection`/`cable` hoặc catalog không đủ → `SELECTIVITY_NOT_MET` (warning), giữ nguyên.
- RCCB: `IΔn` bằng đúng `required_idn_ma`; loại theo thứ hạng AC < A < F < B (≥ yêu cầu). Không có RCCB đúng IΔn/loại, hoặc RCBO của nhóm `per_circuit_rcbo` sai IΔn/loại → `DISCONNECTION_NOT_ASSURED`; có loại nhưng In không đủ → `OVERLOAD_COORDINATION_FAILED`. Chỉ đòi `HE_SO_DONG_THOI_NHOM_RCD` khi có nhóm `shared_rccb`.
- `modules_used` = CB tổng + thiết bị mạch nhánh + RCCB + CB đầu feeder ra. `spare_pct = (modules_available / modules_used − 1) × 100`. Tủ chưa có `location` → không lọc kiểu lắp. Tủ thật vượt `envelope_m` → `PANEL_LOCATION_INVALID` (warning; kiểm tra va chạm cần hình học IFC, làm ở validate/apply).
- Sau 3.7, nếu CB đầu feeder đổi → tính lại 3.5/3.6 một lần (`attach_checks`), không lặp lại vòng 3.4–3.6.
- 3.8: cáp một lõi → `số pha + 2` sợi (pha, N, PE) cùng đường kính; cáp nhiều lõi → 1 sợi. Điểm nặng nhất tìm bằng trung điểm các đoạn con giữa đầu mút các đoạn route có `containment_id` của ống/máng. `tray` dùng catalog `mang_cap` loại `tray`/`ladder`, `trunking` dùng loại `trunking`; catalog không có mục đúng loại/kiểu lắp → `PLAYBOOK_MISSING_DATA`.

#### `sizing_validate` (3.9) — agent · `engines/validation/sizing.py`

Input: `payload: SizingPayload`. Kiểm tra mọi `LineSizing` đạt overload/ΔU/ngắn mạch; mọi RCD group có lựa chọn; mỗi tủ có cabinet và đủ module (kể cả dự phòng); mọi containment có kích thước và không vượt lấp đầy; chọn lọc trên/dưới (`SELECTIVITY_NOT_MET` – warning); cảnh báo `PLAYBOOK_UNVERIFIED` cho mọi giá trị catalog chưa phê duyệt. Output: `ValidationReport`.

#### `sizing_explain_entity` — agent

```python
class ExplainEntityInput(Contract):
    entity_type: Literal["line", "rcd_group", "panel", "containment"]
    entity_id: str


class ExplainEntityOutput(Contract):
    entity: dict[str, JsonValue]
    calculation_steps: list[str]  # các bước, công thức đã thế số
    parameters_used: list[DesignParameter]
    catalog_items_used: list[str]
```

#### `sizing_get_draft` / `sizing_modify_draft` / `sizing_rerun` — agent + API

- `section` ∈ `lines`, `rcd_selections`, `panel_selections`, `containment_sizings`, `unresolved`.
- Sửa tay hỗ trợ: đặt `cable.catalog_id`, `protection.catalog_id`, `cabinet_catalog_id`, `containment.catalog_id` (tự khóa trường). Sau sửa, backend chạy lại kiểm tra 3.5–3.8 cho phần liên quan (không đổi trường khóa).
- `sizing_rerun(mode="affected_only", owner_ids=[...])`: chạy lại runner cho các tuyến chỉ định.
- Lưu draft sizing tự render **SLD hoàn chỉnh** (`panel_render_sld(stage="sizing")`).

Chi tiết F027 (`engines/validation/sizing.py`, `engines/sizing/explain.py`, `tools/phase3/sizing_drafts.py::SizingDraftService`, `workflow/runtime_sizing.py`):

- Vào stage (`SizingRunner`, kể cả tự chạy sau khi duyệt routing): `sizing_run` (system, không có trong toolset Agent) chạy `run_sizing` trên draft mới nhất (giữ trường khóa) và lưu revision `created_by="system"`; kết quả trùng draft mới nhất → không tạo version mới. Playbook thiếu dữ liệu → `SizingBlocked` (`code=PLAYBOOK_MISSING_DATA`), không lưu draft; Orchestrator không hủy việc duyệt routing, `last_error` ghi mã lỗi. Sau đó Agent làm 3.9 với `TOOLSETS[sizing]`.
- `source_refs.upstream` = revision `panels` + `routing` đã duyệt; `routing_graph_revision` lấy từ payload routing.
- `sizing_validate`: nhóm `sizing.coverage` (tuyến có route mà thiếu `LineSizing` → `OVERLOAD_COORDINATION_FAILED`, không có route → `NO_ROUTE` warning), `overload`, `voltage_drop`, `short_circuit` (`BREAKING_CAPACITY_INSUFFICIENT`, `DISCONNECTION_NOT_ASSURED`, `THERMAL_WITHSTAND_FAILED`; `thermal_ok=None` không thành issue), `rcd_groups`, `cabinets` (`CABINET_NOT_FOUND`, kể cả thiếu mô đun dự phòng), `containments` (`CONTAINMENT_OVERFILL`), `selectivity` (warning; CB tổng tủ và CB đầu feeder vào tủ), `playbook_verification` (một `PLAYBOOK_UNVERIFIED` cho mỗi mục catalog chưa "Đã phê duyệt"), `locks`.
- Sửa tay: `set` line `cable.catalog_id` (cáp cùng cách điện với điều kiện lắp đặt) / `protection.catalog_id` (thiết bị thuộc `protection_candidates` của tuyến), panel `cabinet_catalog_id`, containment `catalog_id` (bí danh `containment.catalog_id`). Trường sửa **luôn tự khóa** (cả Agent, để engine giữ khi kiểm tra lại); Agent chỉ bị chặn (`LOCK_CONFLICT`) với trường khóa của thực thể `origin="engineer"`; lock/unlock chỉ kỹ sư. Sau sửa chạy `run_sizing(mode="affected_only")` cho tuyến bị sửa với `locked_cabinets`/`locked_containments`: vỏ tủ/ống đã khóa được giữ và kiểm tra lại; không đạt → `CABINET_NOT_FOUND`/`CONTAINMENT_OVERFILL` (error) nhưng vẫn giữ lựa chọn đã khóa; mục khóa không có trong catalog → `PLAYBOOK_MISSING_DATA`.
- `sizing_rerun(owner_ids, mode)` luôn lưu revision mới (`created_by="agent"`). `sizing_explain_entity` chỉ đọc draft mới nhất.
- SLD hoàn chỉnh: `render_final_sld` (`sld/renderer.py`), artifact `sld_final`, đường dẫn `{project}/sizing/{plan_id}-v{version}/sld/{page}.svg` (`PanelSldRenderer(stage="sizing")`).
- API: `/projects/{id}/stages/sizing/draft|draft/operations|approve` (§16.1); applier `SizingApplier` (F028).

#### `design_apply` (3.10) — system

Khi duyệt `sizing`:

1. Sinh lại `layer_panels` với kích thước tủ thật (`PanelSelection.cabinet_dimensions_m`) và `IfcProtectiveDevice` cho mọi CB/RCCB/RCBO (aggregate vào tủ), `Pset_MVP_Design.Status="final"`.
2. Sinh `layer_routing` (`ifc_engine/writers/routing.py`):
   - Mỗi `RouteSegment` → một `IfcCableSegment` (profile tròn đường kính `cable.outer_diameter_mm`; với nhiều cáp chung máng, mỗi cáp vẫn là thực thể riêng, đặt lệch nhau trong tiết diện máng).
   - Mỗi điểm đổi hướng → `IfcCableFitting(JUNCTION)` nhỏ.
   - Mỗi `ContainmentRun` → chuỗi `IfcCableCarrierSegment` theo `path` + `IfcCableCarrierFitting(BEND/TEE)` tại góc/nhánh, kích thước theo `ContainmentSizing`.
   - Mỗi circuit/feeder → `IfcDistributionCircuit`, gán thiết bị, cáp, CB qua `IfcRelAssignsToGroup`; port của CB ↔ cáp ↔ thiết bị nối bằng `IfcRelConnectsPorts`.
3. Kiểm tra từng layer (`ifc_engine/validator.py`), upload, `design_finalize_done`.

Chi tiết F028 (`tools/phase3/design_apply.py::design_apply`, `ifc_engine/layers.py::build_design_layers`, `ifc_engine/writers/panels.py`, `ifc_engine/writers/routing.py::write_routing`; applier `workflow/runtime_sizing.py::SizingApplier`):

- Nguồn: revision sizing đã duyệt + đúng revision panels/routing nó ghim (`source_refs.upstream`), revision devices mà panels ghim, catalog của `playbook_revision` đã ghim. Tủ thiếu `location` → `PANEL_LOCATION_INVALID`; tủ thiếu `PanelSelection` → `CABINET_NOT_FOUND`; mục catalog ống/máng thiếu `outer_diameter_mm` (ống) hoặc `width_mm`/`height_mm` (máng) → `PLAYBOOK_MISSING_DATA` (không ghi file).
- Thiết bị bảo vệ: CB tổng (`PanelSelection.main_protection`), CB mạch nhánh (tủ của mạch), CB đầu feeder (tủ phía trên; feeder từ điểm đấu nối nguồn → tủ phía dưới), RCCB của nhóm có `RcdSelection.protection`. Mỗi thiết bị cũng chứa trong tầng của tủ (quy tắc "đúng một tầng"); hình học là lát cắt hộp tủ theo bề rộng, tỉ lệ `modules` (không thêm kích thước nào ngoài catalog tủ). Port `in` (SINK) / `out` (SOURCE).
- Cáp: profile `IfcCircleProfileDef`; cáp chung ống/máng xếp cạnh nhau theo `route_id` (cụm cân giữa trục). Ống: `IfcCircleHollowProfileDef` (có `inner_diameter_mm`); máng/trunking: `IfcRectangleProfileDef`. Fitting (`IfcCableFitting(JUNCTION)` tại điểm đổi hướng giữa hai đoạn liên tiếp; `IfcCableCarrierFitting` BEND/TEE/CROSS theo số nhánh tại điểm nối) là khối lập phương `IfcTriangulatedFaceSet` cạnh bằng đường kính cáp / cạnh lớn của ống/máng.
- `IfcRelConnectsPorts`: CB(out) → đoạn đầu → (junction) → … → đoạn cuối → port thiết bị cuối `stops` (mạch) hoặc CB tổng tủ phía dưới (in, feeder). Thiết bị dừng giữa tuyến chỉ được gán vào mạch (port IFC nối 1–1). Tuyến không có `LineSizing` → bỏ qua, cảnh báo `NO_ROUTE`.
- File: `{project}/layers/panels/sizing-{plan}-v{ver}.ifc` (`layer_panels`), `{project}/layers/routing/sizing-{plan}-v{ver}.ifc` (`layer_routing`), working model `{project}/working/sizing-{plan}-v{ver}.ifc`; `design_finalize_done` nhận hai artifact `ifc_layer`. GlobalId của tủ/CB giữ nguyên khóa `{project}:panels` nên layer cuối thay thế bản sơ bộ khi export.

#### `export_build` — system · `exports/`

```python
class ExportManifest(Contract):
    export_id: str
    sources: list[RevisionRef]  # devices, panels, routing, sizing đã duyệt
    ifc: ArtifactRef  # model.ifc gộp
    sld: list[ArtifactRef]
    cable_schedule: ArtifactRef
    boq: ArtifactRef
    ifc_validation: ValidationReport
    created_at: str
```

Thực hiện `merge_layers(base, [layer_devices, layer_panels, layer_routing])`, kiểm tra IFC, sinh CSV (§15), lưu manifest làm payload của stage `export`.

Chi tiết F029 (`contracts/exports.py::ExportManifest`, `tools/phase3/export_build.py::export_build`, `exports/cable_schedule.py`, `exports/boq.py`, `ifc_engine/export_model.py::stamp_layer`; exporter `workflow/runtime_export.py::ProjectExporter`, API `POST /projects/{id}/export`):

- Nguồn: revision `sizing` đã duyệt + revision `panels`/`routing` nó ghim + revision `devices` mà panels ghim; layer là file do apply sinh (`layer_devices` của devices, `layer_panels`/`layer_routing` `sizing-{plan}-v{ver}`). Layer chưa có (apply chưa xong) → `TransitionError`.
- `export_id` = UUIDv5(project, 4 `RevisionRef` nguồn, `playbook_revision`); file `ifc-files/{project}/exports/{export_id}/model.ifc` (`file_kind=export_ifc`), `artifacts/{project}/exports/{export_id}/cable_schedule.csv|boq.csv` (`cable_schedule_csv`/`boq_csv`), `artifacts` (stage `export`, kind `ifc_export`/`cable_schedule`/`boq`). `manifest.sld` = artifact `sld_final` của revision sizing đã duyệt (thiếu thì render lại).
- Trước khi gộp, bản sao từng layer được đóng dấu `Pset_MVP_Design` §15.1 (chỉ thêm, không ghi đè): `ProjectId`, `ExportId`, `Stage` (`devices` cho layer thiết bị, `sizing` cho layer tủ/tuyến cuối), `EntityId`, và theo `OwnerId` → `DeviceId` → `PanelId`: `CircuitId`, `PanelName`, `CircuitName`, `Ib_A`, `In_A`, `Iz_A`, `CableDesignation`, `Length_m`, `VoltageDrop_pct`, `VerificationStatus`. Model lỗi ở phần tử hệ thống → `IFC_VALIDATION_FAILED`, không upload, export `FAILED`.
- Manifest lưu thành revision `export` (`created_by="system"`, `request_id="export:{export_id}"`, `validation.issues` = cảnh báo BOQ + cảnh báo base). Xuất lại cùng nguồn: cùng `export_id`, cùng byte, giữ `created_at` cũ → RPC trả revision đã có (không version mới, không file/artifact mới). Orchestrator trả state kèm `export` (manifest + `plan_id`/`version`/`issues`).

---

## 13. Quy tắc tính toán kỹ thuật

> Ký hiệu tham số dạng `TEN_THAM_SO` là mã trong bảng playbook `tham_so_thiet_ke` (§14.4). Giá trị trong ngoặc là **đề xuất ban đầu, cần kỹ sư điện xác nhận**.

### 13.0 Tiêu chuẩn áp dụng (đề xuất)

| Nội dung | Tiêu chuẩn |
|---|---|
| Yêu cầu chung hệ thống điện nhà ở | QCVN 12:2014/BXD |
| Thiết kế, lắp đặt đường dẫn điện trong nhà | TCVN 9207:2012 |
| Phụ tải, công suất tính toán | TCVN 9206:2012 |
| Chọn cáp, khả năng mang dòng, hệ số hiệu chỉnh, phương pháp lắp đặt, sụt áp | TCVN 7447-5-52:2010 (IEC 60364-5-52) |
| Bảo vệ quá dòng | TCVN 7447-4-43:2010 (IEC 60364-4-43) |
| Bảo vệ chống điện giật, tự động cắt nguồn, RCD | TCVN 7447-4-41:2010 (IEC 60364-4-41) |
| Tính dòng ngắn mạch | IEC 60909-0 (phương pháp tổng trở, đơn giản hóa cho lưới hạ áp) |
| MCB / RCCB / RCBO | IEC 60898-1 / IEC 61008-1 / IEC 61009-1 |
| Ống luồn dây / máng cáp | IEC 61386 / IEC 61537 |

### 13.1 Dòng thiết kế Ib

- Mạch: `Ptt = Σ(Pb_thiết_bị) × ks`, với `ks = CircuitRule.demand_factor`. Thiếu → `PLAYBOOK_MISSING_DATA`.
- `cosφ` của mạch = trung bình có trọng số theo Pb của các thiết bị (lấy từ `lop_phu_tai` / `lop_dau_cuoi`).
- 1 pha: `Ib = Ptt / (U0 × cosφ)`.
- 3 pha cân bằng: `Ib = Ptt / (√3 × Un × cosφ)`.
- Feeder: `Ptt_feeder = Σ Ptt_mạch_con × kđt`, `kđt = HE_SO_DONG_THOI_TU_TANG` (hoặc `..._TU_TONG`); Ib theo số pha của feeder; với feeder 3 pha dùng **pha tải nặng nhất**: `Ib = P_pha_max / (U0 × cosφ)`.

### 13.2 Chọn In và tiết diện (3.4)

1. `In` = định mức nhỏ nhất trong catalog `thiet_bi_dong_cat` (đúng loại, số cực, đường cong mặc định của `CircuitRule`) thỏa `In ≥ Ib` và `In ≥ CircuitRule.min_in_a`.
2. `Iz_yêu_cầu = In / k_total`.
3. Tiết diện = nhỏ nhất trong `kha_nang_mang_dong_cap` (cùng vật liệu, cách điện, số lõi mang tải, phương pháp lắp) thỏa `Iz_bảng ≥ Iz_yêu_cầu` **và** ≥ `CircuitRule.min_phase_mm2` (đề xuất: chiếu sáng 1,5; ổ cắm 2,5; theo playbook).
4. `Iz = Iz_bảng × k_total`; kiểm tra `Ib ≤ In ≤ Iz` và `I2 ≤ 1,45·Iz` (MCB: `I2 = 1,45·In` → tự thỏa khi In ≤ Iz; MCCB dùng `I2` từ catalog).
5. Dây trung tính: = tiết diện pha với mạch 1 pha và với 3 pha khi S ≤ 16 mm² Cu. Dây PE theo bảng `TIET_DIEN_PE` (S ≤ 16 → PE = S; 16 < S ≤ 35 → 16; S > 35 → S/2).

### 13.3 Sụt áp (3.5)

```
ΔU (V)  = b × (ρ × L / S × cosφ + λ × L × sinφ) × Ib
ΔU (%)  = 100 × ΔU / U0
```

- `b = 2` mạch 1 pha (đi và về), `b = 1` mạch 3 pha cân bằng (tính theo U0).
- `ρ` = điện trở suất ở nhiệt độ làm việc: `RHO_CU_LAM_VIEC_OHM_MM2_M` (0,0225) / `RHO_AL_...` (0,036). Ưu tiên `r20_ohm_per_km` từ catalog quy đổi nhiệt độ nếu có.
- `λ` = `cable.x_ohm_per_km / 1000` (thiếu → `LAMBDA_MAC_DINH_OHM_M` = 0,00008).
- `L` = `route.length_total_m`.
- **Cộng dồn:** `du_total = du_feeder_chain + du_mạch`.
- Giới hạn tính từ điểm đấu nối nguồn: `SUT_AP_MAX_CHIEU_SANG_PCT` (3), `SUT_AP_MAX_KHAC_PCT` (5). Giới hạn riêng của terminal class (`lop_dau_cuoi.gioi_han_sut_ap_pct`) nếu có thì ưu tiên.
- Không đạt → tiết diện kế tiếp đạt; tiết diện mới > `TIET_DIEN_TOI_DA_MM2` (mạch nhánh 10, feeder 35 — đề xuất) → `VOLTAGE_DROP_UNRESOLVABLE`.
- Thứ tự xử lý: feeder trước (nếu feeder chiếm > `SUT_AP_PHAN_BO_TRUC_PCT` (1,5) thì ưu tiên tăng feeder), rồi mạch nhánh.

### 13.4 Ngắn mạch (3.6)

Dữ liệu nguồn (bảng `nguon_cap`): hoặc `ik3_diem_dau_noi_ka` tại điểm đấu nối, hoặc `cong_suat_ba_kva` + `uk_pct` + `chieu_dai_cap_ha_the_m`/tiết diện cáp lưới. Quy về tổng trở nguồn `Zs = Rs + jXs`.

- Tổng trở cáp: `Rc = ρ_t × L / S`, `Xc = λ × L`. Với Ik max dùng `ρ` ở 20 °C; với Ik min dùng `ρ` ở nhiệt độ ngắn mạch (`HE_SO_RHO_NGAN_MACH` = 1,5 × ρ20).
- **Ik max tại thanh cái tủ** (3 pha): `Ik3 = c_max × Un / (√3 × |Zs + Σ Z_feeder|)`; 1 pha: `Ik1 = c_max × U0 / |Zs_loop + 2 × Σ Z_feeder|`. `c_max = HE_SO_C_MAX` (1,05).
- **Ik min cuối tuyến** (pha–trung tính/PE): `Ik_min = c_min × U0 / |Zs_loop + Σ Z_pha + Σ Z_PE|`. `c_min = HE_SO_C_MIN` (0,95).
- Kiểm tra:
  - `breaking_capacity_ka ≥ Ik max` tại vị trí đặt CB.
  - **TN:** `Ik_min ≥ Ia`, `Ia = k_curve × In` (`B = 5`, `C = 10`, `D = 20` — tham số `HE_SO_CAT_TUC_THOI_B/C/D`) → bảo đảm cắt trong 0,4 s (mạch nhánh ≤ 32 A) / 5 s (feeder).
  - **TT:** bắt buộc có RCD; kiểm tra `RA × IΔn ≤ 50 V` với `RA = DIEN_TRO_NOI_DAT_RA_OHM`.
  - **Nhiệt:** `k² × S² ≥ I²t` (I²t lấy từ catalog; thiếu → `thermal_ok=None` + `PLAYBOOK_MISSING_DATA` warning).
- Hành động khi fail: Icu thiếu → chọn thiết bị Icu cao hơn; cắt tức thời không đảm bảo → tăng tiết diện (giảm tổng trở) hoặc đổi đường cong C→B nếu tải cho phép (`CircuitRule.allowed_curves`) hoặc (TN) thêm RCD; nhiệt fail → tăng tiết diện.

### 13.5 RCD, CB tổng, tủ (3.7)

- **RCCB của nhóm:** `In_RCCB ≥ max(In của CB phía trên, Σ Ib của nhóm × HE_SO_DONG_THOI_NHOM_RCD)` và `In_RCCB ≥ In lớn nhất trong nhóm`; `IΔn`, loại theo `RcdGroup.required_*`; số cực theo pha của nhóm.
- **RCBO** (`per_circuit_rcbo`): thay MCB của mạch bằng RCBO cùng In/đường cong.
- **CB tổng tủ / CB đầu feeder:** `In ≥ Ib_feeder` và `In ≥ TI_LE_CHON_LOC × In lớn nhất phía dưới` (`TI_LE_CHON_LOC` = 1,6); không đạt → `SELECTIVITY_NOT_MET` (warning).
- **Tủ:** `modules_used = Σ modules thiết bị`; `modules_required = ceil(modules_used × (1 + DU_PHONG_MO_DUN_PCT/100))` (20 %); chọn tủ nhỏ nhất trong `tu_phan_phoi` có `so_mo_dun ≥ modules_required`, đúng số pha, `kieu_lap_dat` khớp `PanelLocation.mounting`, `dong_thanh_cai_a ≥ In CB tổng`. Không có → `CABINET_NOT_FOUND`. Kích thước tủ thật lớn hơn `envelope_m` → kiểm tra lại va chạm tại vị trí; va chạm → issue error, Agent đề xuất reopen `panels`.

### 13.6 Ống luồn và máng (3.8)

- Diện tích cáp: `A = π × D² / 4` (D = `outer_diameter_mm`).
- Ống: chọn ống nhỏ nhất trong `ong_luon_day` (đúng loại cho `install`) thỏa `Σ A ≤ HE_SO_LAP_DAY_ONG_PCT/100 × π × d_trong² / 4` (40 %) và `d_trong ≥ HE_SO_DUONG_KINH_ONG × D_max` (1,5).
- Máng: chọn máng nhỏ nhất trong `mang_cap` thỏa `Σ A ≤ HE_SO_LAP_DAY_MANG_PCT/100 × dien_tich_huu_ich_mm2` (50 %). Kích thước tính tại đoạn có nhiều cáp nhất; MVP dùng **một kích thước cho cả ContainmentRun**.
- Không có cỡ đủ → `CONTAINMENT_OVERFILL`.

---

## 14. Playbook trên Supabase

### 14.1 Hiện trạng và vấn đề

Repo đã có 17 bảng playbook (migration `20261111000000_playbook_schema.sql`), sinh từ workbook Excel, tên tiếng Việt không dấu, RLS chỉ cho đọc. Vấn đề:

1. Nhiều cột số đang là **text mô tả** (ví dụ `thiet_bi_dong_cat.kha_nang_cat_ngan_mach_ka = 'Theo hồ sơ tính ngắn mạch'`, `danh_muc_day_cap.dong_mang_tai_sau_hieu_chinh_a = NULL`). Engine rule-based không dùng được.
2. Thiếu dữ liệu Phase 3: bảng khả năng mang dòng, hệ số hiệu chỉnh, phương pháp lắp đặt, điện trở cáp, đường kính ngoài, catalog ống/máng, tham số nguồn, quy tắc tuyến.
3. Một phần code Phase 0/1 đọc **file Excel** qua `PLAYBOOK_PATH` (`read_load_catalog`, `read_checklist_catalog`), lệch với Supabase.
4. Không có khái niệm phiên bản playbook, nên không tái lập được kết quả cũ.

### 14.2 Nguyên tắc thiết kế

1. **Giữ quy ước hiện có:** bảng/cột tiếng Việt không dấu snake_case, `comment on` bằng tiếng Việt, RLS `select` cho `authenticated`, ghi **chỉ qua migration** trong `supabase/migrations/` (quyết định người dùng 2026-12-01).
2. **Hai lớp bảng:**
   - **Lớp tham khảo** (cho người đọc và Agent giải thích): `huong_dan`, `nguon_tieu_chuan`, `quy_tac_thiet_ke`, `kiem_tra_day_cap`, `tu_dien_du_lieu`, `cau_hinh_di_day`. Giữ nguyên, kiểu text.
   - **Lớp tính toán** (engine đọc): mọi cột số có kiểu số thật, đơn vị trong tên cột, khóa chính ổn định dạng mã (`text`), có `trang_thai_kiem_chung`.
3. **Mọi dòng tính toán có `trang_thai_kiem_chung`** với domain mở rộng: `'Tham khảo' | 'Cần xác minh' | 'Chờ phê duyệt' | 'Đã phê duyệt'`. Engine dùng giá trị chưa `'Đã phê duyệt'` vẫn chạy nhưng sinh `PLAYBOOK_UNVERIFIED` (warning) — hiển thị trên SLD và CSV.
4. **Phiên bản bằng snapshot nội dung:** không thêm cột version vào từng dòng. Khi một stage bắt đầu, `PlaybookRepository.snapshot()` đọc mọi bảng tính toán, sắp xếp theo khóa chính, tính `playbook_revision = sha256(canonical_json)`, lưu `playbook-snapshots/{playbook_revision}.json` (nếu chưa có) và ghim vào `SourceRefs`. Tool trong lượt chạy chỉ đọc từ snapshot đã ghim → kết quả tái lập được, sửa playbook không làm hỏng revision cũ (chỉ làm `STALE_SOURCE` khi duyệt nếu chính sách yêu cầu cùng playbook).
5. **Mở rộng theo project:** thiết bị tùy chỉnh (`project_custom_devices`) được trộn vào snapshot như các dòng `lop_phu_tai`/`lop_dau_cuoi` có tiền tố `CUSTOM-`. Snapshot của project = playbook chung + phần mở rộng của project; hash tính trên toàn bộ.
6. **Không dùng Excel:** dữ liệu playbook chỉ được thêm/sửa bằng migration mới (seed SQL), không có script import workbook (quyết định người dùng 2026-12-01). Runtime **không** đọc Excel; bỏ setting `PLAYBOOK_PATH` và dependency `openpyxl`. Giá trị giả định ở giai đoạn MVP nằm trong seed với `trang_thai_kiem_chung = 'Cần xác minh'`, ghi chú `'Giả định MVP'`, liệt kê trong `docs/playbook-assumptions.md`.
7. **Cột `ghi_chu_gia_dinh` (F006):** mọi bảng lớp tính toán có cột `ghi_chu_gia_dinh text`. `NULL` = dòng không chứa giá trị giả định; khác `NULL` phải bắt đầu bằng `'Giả định MVP:'` + cột + lý do, và CHECK ở DB buộc dòng đó ở trạng thái `'Cần xác minh'`. Cột trạng thái tên `tinh_trang_kiem_chung` (kiểu domain `trang_thai_kiem_chung`), riêng `cau_hinh_cong_trinh` giữ tên cũ `trang_thai_du_lieu`. Snapshot (F007) đưa `ghi_chu_gia_dinh` vào dữ liệu để Agent giải thích được.

### 14.3 Danh sách bảng đích

| Bảng | Lớp | Trạng thái | Dùng bởi |
|---|---|---|---|
| `huong_dan`, `tu_dien_du_lieu`, `nguon_tieu_chuan`, `quy_tac_thiet_ke`, `kiem_tra_day_cap`, `cau_hinh_di_day` | Tham khảo | Giữ nguyên | Agent giải thích |
| `cau_hinh_cong_trinh` | Tính toán | Giữ, thêm `ma_nguon_mac_dinh` FK → `nguon_cap` | Questionnaire |
| `lop_phu_tai` | Tính toán | Giữ, thêm `he_so_cong_suat`, `so_pha` | Phase 0/1/2 |
| `lop_dau_cuoi` | Tính toán | Giữ (`nhom_mach` là khóa nối sang `quy_tac_phan_mach`) | Phase 1/2 |
| `quy_tac_doi_tuong` | Tính toán | Giữ; thêm dòng nhận diện hộp kỹ thuật, cầu thang | Phase 0/1/3 |
| `quy_tac_phong` | Tính toán | Giữ; thêm `cao_do_lap_dat_m numeric` | Phase 1 |
| `may_bien_ap` | Tham khảo | Giữ; dữ liệu tính toán chuyển sang `nguon_cap` | — |
| `tu_phan_phoi` | Tính toán | **Cấu trúc lại** (§14.6) | Phase 2/3 |
| `thiet_bi_dong_cat` | Tính toán | **Cấu trúc lại**, gộp `mo_dun_thiet_bi` | Phase 3 |
| `mo_dun_thiet_bi` | — | **Xóa** (gộp vào `thiet_bi_dong_cat`) | — |
| `danh_muc_day_cap` | Tính toán | **Cấu trúc lại** | Phase 3 |
| `dau_noi_dien` | Tính toán | Giữ; dùng cho BOQ (đầu cosse, cầu đấu) | Export |
| `nguon_cap` | Tính toán | **Mới** | Phase 2/3 |
| `tham_so_thiet_ke` | Tính toán | **Mới** | Mọi phase |
| `quy_tac_phan_mach` | Tính toán | **Mới** | Phase 2/3 |
| `quy_tac_bao_ve_dong_ro` | Tính toán | **Mới** | Phase 2/3 |
| `quy_tac_vi_tri_tu` | Tính toán | **Mới** | Phase 2 |
| `kich_thuoc_tu_du_kien` | Tính toán | **Mới** | Phase 2 |
| `phuong_phap_lap_dat` | Tính toán | **Mới** | Phase 3 |
| `kha_nang_mang_dong_cap` | Tính toán | **Mới** | Phase 3 |
| `he_so_hieu_chinh_nhiet_do` | Tính toán | **Mới** | Phase 3 |
| `he_so_nhom_mach` | Tính toán | **Mới** | Phase 3 |
| `quy_tac_tuyen_day` | Tính toán | **Mới** | Phase 3 |
| `ong_luon_day` | Tính toán | **Mới** | Phase 3 |
| `mang_cap` | Tính toán | **Mới** | Phase 3 |
| `phu_kien_tuyen` | Tính toán | **Mới** | Export (BOQ) |
| `quy_tac_cao_do_lap_dat` | Tính toán | **Mới (F010)** — cao độ/vị trí lắp và kích thước biểu diễn theo loại thiết bị | Phase 1, layer IFC |
| `quy_tac_dat_thiet_bi` | Tính toán | **Mới (F051)** — cách engine đặt điều hòa, bình nóng lạnh, quạt hút | Phase 1 (§10.13) |
| `muc_khao_sat`, `cau_hoi_khao_sat`, `lua_chon_khao_sat`, `quy_tac_dien_san` | Tính toán | **Mới (F036)** — phiếu khảo sát: mục, câu hỏi, lựa chọn (công suất quy đổi), quy tắc điền sẵn từ IFC | Phase 0 (§9.4) |

Chi tiết đã áp ở migration `20261202000000_playbook_target_schema.sql` / `20261202000001_playbook_target_data.sql` (F006):

- `cau_hinh_cong_trinh.dien_ap_goi_y_v` (text mô tả "Theo đơn vị điện lực") đổi tên thành `dien_ap_goi_y` — cột có hậu tố đơn vị phải là số (§0.2). `ma_nguon_mac_dinh` để `NULL` (bảng hỏi bắt buộc kỹ sư chọn nguồn).
- `quy_tac_doi_tuong.lop_dau_cuoi_ma` cho phép `NULL`: dòng nhận diện không gian (`NHẬN-016` hộp kỹ thuật, `NHẬN-017` cầu thang) không gán lớp đầu cuối (`ObjectRule.terminal_class_id = None`); loại không gian nằm ở `khong_gian_thuong_gap` (`'Hộp kỹ thuật'`, `'Cầu thang'`). M20 thêm `NHẬN-021`…`NHẬN-029` (WC, khu giặt, sân thượng, giếng trời, phòng thờ, gara, bếp, phòng ngủ, phòng khách); trước đó quy tắc RCD và vị trí tủ theo phòng không bao giờ khớp.
- `quy_tac_phong` thêm `tinh_trang_kiem_chung`; `cao_do_lap_dat_m` = cao độ mặc định của thiết bị gắn tường trong phòng, tính từ sàn hoàn thiện.
- `dau_noi_dien.dong_dien_cho_phep_a` chuyển text → `numeric` (giá trị mô tả → `NULL`, dòng `'Cần xác minh'`, text gốc nối vào `luu_y`).

### 14.4 Bảng mới — tham số và quy tắc

```sql
create domain trang_thai_kiem_chung as text
  check (value in ('Tham khảo', 'Cần xác minh', 'Chờ phê duyệt', 'Đã phê duyệt'));
  -- migration: alter domain ... drop constraint / add constraint mới

create table nguon_cap (
  ma_nguon text primary key,                 -- 'LUOI-1P-TT', 'LUOI-3P-TNCS', ...
  ten text not null,
  so_pha int not null check (so_pha in (1, 3)),
  dien_ap_pha_v numeric not null,            -- U0, ví dụ 230
  dien_ap_day_v numeric not null,            -- Un, ví dụ 400 (bằng U0 với 1 pha)
  tan_so_hz numeric not null,
  he_thong_noi_dat text not null check (he_thong_noi_dat in ('TT', 'TN-C-S', 'TN-S')),
  ik3_diem_dau_noi_ka numeric,               -- nếu điện lực cung cấp
  cong_suat_ba_kva numeric,                  -- dùng khi không có ik3
  uk_pct numeric,
  r_nguon_mohm numeric,                      -- tổng trở nguồn quy về điểm đấu nối (tùy chọn)
  x_nguon_mohm numeric,
  dien_tro_noi_dat_ra_ohm numeric,           -- hệ TT
  cong_suat_toi_da_kw numeric,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  check (ik3_diem_dau_noi_ka is not null or cong_suat_ba_kva is not null
         or (r_nguon_mohm is not null and x_nguon_mohm is not null))
);

create table tham_so_thiet_ke (
  ma_tham_so text primary key,               -- 'SUT_AP_MAX_CHIEU_SANG_PCT'
  nhom text not null,                        -- 'sut_ap' | 'ngan_mach' | 'phan_mach' | 'tuyen_day' | 'du_phong' | 'vi_tri_tu' | 'lap_day' | 'vong_lap'
  gia_tri_so numeric,
  gia_tri_text text,
  don_vi text,
  mo_ta text not null,
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  check (gia_tri_so is not null or gia_tri_text is not null)
);

create table quy_tac_phan_mach (
  nhom_mach text primary key,                -- khớp lop_dau_cuoi.nhom_mach: 'Chiếu sáng', 'Ổ cắm chung', 'Ổ cắm bếp', 'Điều hòa', 'Nóng lạnh', 'Bơm nước', ...
  loai_mach text not null check (loai_mach in ('lighting', 'socket', 'dedicated')),
  mach_rieng boolean not null,               -- true: mỗi thiết bị một mạch
  so_diem_toi_da int,                        -- null khi mach_rieng
  cong_suat_toi_da_w numeric,
  he_so_nhu_cau numeric,                     -- ks của mạch
  he_so_cong_suat_mac_dinh numeric,
  tiet_dien_pha_toi_thieu_mm2 numeric not null,
  in_toi_thieu_a numeric,
  duong_cong_mac_dinh text check (duong_cong_mac_dinh in ('B', 'C', 'D')),
  duong_cong_cho_phep text[] not null,
  gioi_han_sut_ap_pct numeric,               -- null → dùng tham số chung
  cho_phep_tron_nhom text[],                 -- nhóm mạch được gom chung (vd ổ cắm phòng ngủ + hành lang)
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table quy_tac_bao_ve_dong_ro (
  ma_quy_tac text primary key,
  nhom_mach text references quy_tac_phan_mach(nhom_mach),   -- null = mọi nhóm
  loai_khong_gian text,                      -- null = mọi phòng; 'wc', 'bep', 'ngoai_troi', ...
  muc_yeu_cau text not null check (muc_yeu_cau in ('bat_buoc', 'khuyen_nghi', 'khong')),
  idn_ma int,
  loai_rcd text check (loai_rcd in ('AC', 'A', 'F', 'B')),
  cach_thuc_hien text not null check (cach_thuc_hien in ('shared_rccb', 'per_circuit_rcbo')),
  uu_tien int not null,                      -- quy tắc cụ thể hơn có ưu tiên cao hơn
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table quy_tac_vi_tri_tu (
  ma_quy_tac text primary key,
  vai_tro_tu text not null check (vai_tro_tu in ('main', 'storey', 'sub', 'all')),
  loai_khong_gian text not null,
  cho_phep boolean not null,
  diem_phat numeric not null default 0,
  khoang_cach_toi_thieu_cua_m numeric,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table kich_thuoc_tu_du_kien (
  vai_tro_tu text not null,
  so_pha int not null,
  kieu_lap_dat text not null check (kieu_lap_dat in ('recessed', 'surface')),
  rong_m numeric not null, cao_m numeric not null, sau_m numeric not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  primary key (vai_tro_tu, so_pha, kieu_lap_dat)
);

create table quy_tac_tuyen_day (
  vung text primary key,                     -- giá trị SegmentZone + 'space:<loai_khong_gian>'
  cho_phep boolean not null,
  he_so_chi_phi numeric not null,
  nhiet_do_moi_truong_c numeric,             -- dùng cho k_temperature
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);
```

**Bộ tham số `tham_so_thiet_ke` tối thiểu** (giá trị đề xuất, cần xác nhận):

| Mã | Nhóm | Giá trị đề xuất | Đơn vị |
|---|---|---|---|
| `SUT_AP_MAX_CHIEU_SANG_PCT` | sut_ap | 3 | % |
| `SUT_AP_MAX_KHAC_PCT` | sut_ap | 5 | % |
| `SUT_AP_PHAN_BO_TRUC_PCT` | sut_ap | 1,5 | % |
| `RHO_CU_LAM_VIEC_OHM_MM2_M` / `RHO_AL_LAM_VIEC_OHM_MM2_M` | sut_ap | 0,0225 / 0,036 | Ω·mm²/m |
| `RHO_CU_20_OHM_MM2_M` / `RHO_AL_20_OHM_MM2_M` | ngan_mach | 0,0178 / 0,0287 | Ω·mm²/m |
| `LAMBDA_MAC_DINH_OHM_M` | sut_ap | 0,00008 | Ω/m |
| `HE_SO_C_MAX` / `HE_SO_C_MIN` | ngan_mach | 1,05 / 0,95 | — |
| `HE_SO_RHO_NGAN_MACH` | ngan_mach | 1,5 | — |
| `HE_SO_CAT_TUC_THOI_B` / `_C` / `_D` | ngan_mach | 5 / 10 / 20 | × In |
| `TIET_DIEN_TOI_DA_MACH_NHANH_MM2` / `TIET_DIEN_TOI_DA_FEEDER_MM2` | sut_ap | 10 / 35 | mm² |
| `HE_SO_DONG_THOI_TU_TANG` / `HE_SO_DONG_THOI_TU_TONG` | phan_mach | (kỹ sư nhập) | — |
| `HE_SO_DONG_THOI_NHOM_RCD` | phan_mach | (kỹ sư nhập) | — |
| `LECH_PHA_MAX_PCT` | phan_mach | 15 | % |
| `SO_MACH_DU_PHONG_MOI_TU` | du_phong | 1 | mạch |
| `SO_MACH_TOI_DA_MOI_RCCB` | phan_mach | 6 | mạch |
| `TI_LE_CHON_LOC` | phan_mach | 1,6 | — |
| `DU_PHONG_MO_DUN_PCT` | du_phong | 20 | % |
| `DU_PHONG_DAU_TU_M` / `DU_PHONG_DAU_THIET_BI_M` | du_phong | 0,5 / 0,3 | m |
| `DU_PHONG_CHIEU_DAI_PCT` | du_phong | 5 | % |
| `CAO_DO_DAY_TU_M` | vi_tri_tu | 1,5 | m |
| `BUOC_QUET_VI_TRI_TU_M` | vi_tri_tu | 0,1 | m |
| `LOP_TRAT_TOI_THIEU_M` | vi_tri_tu | 0,03 | m |
| `KHOANG_HO_TRAN_M` / `CACH_DAY_SAN_M` | tuyen_day | 0,1 / 0,15 | m |
| `BUOC_LUOI_TUYEN_M` / `CACH_TUONG_M` | tuyen_day | 0,3 / 0,1 | m |
| `KHOANG_CACH_VAT_CAN_M` | tuyen_day | 0,05 | m |
| `SO_MACH_TOI_THIEU_DUNG_MANG` | tuyen_day | 4 | mạch |
| `HE_SO_LAP_DAY_ONG_PCT` / `HE_SO_LAP_DAY_MANG_PCT` | lap_day | 40 / 50 | % |
| `HE_SO_DUONG_KINH_ONG` | lap_day | 1,5 | — |
| `TU_TONG_KIEM_TU_TANG` | phan_mach | true | — |
| `TU_DON_SO_TANG_TOI_DA` / `TU_DON_SO_MACH_TOI_DA` | phan_mach | 2 / 18 | tầng / mạch |
| `TU_TANG_SO_MACH_TOI_THIEU` | phan_mach | 4 | mạch |
| `DE_XUAT_TI_SO_VONG_TUYEN` | de_xuat | 1,5 | lần |
| `DE_XUAT_SUT_AP_CANH_BAO_PCT` | de_xuat | 90 | % |
| `DE_XUAT_BAN_KINH_DOI_M` | de_xuat | 1,5 | m |
| `DE_XUAT_LOI_ICH_DAY_M` | de_xuat | 2 | m |
| `DE_XUAT_LOI_ICH_SUT_AP_PCT` | de_xuat | 0,3 | % |
| `SO_VONG_LAP_TOI_DA` | vong_lap | 10 | lần |

### 14.5 Bảng mới — cáp và lắp đặt

```sql
create table phuong_phap_lap_dat (
  ma_phuong_phap text primary key check (ma_phuong_phap in ('A1','A2','B1','B2','C','D1','D2','E','F')),
  mo_ta text not null,
  vung_ap_dung text[] not null,              -- SegmentZone
  kieu_ong_mang text[] not null,             -- 'conduit' | 'tray' | 'trunking' | 'none'
  kieu_lap text[] not null,                  -- ContainmentRun.install
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table kha_nang_mang_dong_cap (
  vat_lieu text not null check (vat_lieu in ('Cu', 'Al')),
  cach_dien text not null check (cach_dien in ('PVC', 'XLPE')),
  so_loi_mang_tai int not null check (so_loi_mang_tai in (2, 3)),
  ma_phuong_phap text not null references phuong_phap_lap_dat(ma_phuong_phap),
  tiet_dien_mm2 numeric not null,
  iz_a numeric not null,                     -- giá trị bảng ở nhiệt độ chuẩn (30 °C không khí)
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  primary key (vat_lieu, cach_dien, so_loi_mang_tai, ma_phuong_phap, tiet_dien_mm2)
);

create table he_so_hieu_chinh_nhiet_do (
  cach_dien text not null,
  moi_truong text not null check (moi_truong in ('khong_khi', 'dat')),
  nhiet_do_c numeric not null,
  he_so numeric not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  primary key (cach_dien, moi_truong, nhiet_do_c)
);

create table he_so_nhom_mach (
  kieu_bo_tri text not null,                 -- 'bo_chung_ong' | 'mot_lop_tren_tuong' | 'mot_lop_tren_mang' | ...
  so_mach int not null,
  he_so numeric not null,
  ma_phuong_phap text[] not null,            -- phương pháp áp dụng
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  primary key (kieu_bo_tri, so_mach)
);
```

**`danh_muc_day_cap` (cấu trúc lại):**

```sql
create table danh_muc_day_cap (
  ma_cap text primary key,                   -- 'CU-PVC-1C-2_5', 'CU-XLPE-3C-4', ...
  ten_hien_thi text not null,                -- 'Cu/PVC 1×2,5 mm²'
  vat_lieu text not null check (vat_lieu in ('Cu', 'Al')),
  cach_dien text not null check (cach_dien in ('PVC', 'XLPE')),
  so_loi int not null,
  tiet_dien_pha_mm2 numeric not null,
  tiet_dien_trung_tinh_mm2 numeric,
  tiet_dien_pe_mm2 numeric,
  duong_kinh_ngoai_mm numeric not null,
  r20_ohm_km numeric not null,
  x_ohm_km numeric,
  nhiet_do_lam_viec_max_c numeric not null,  -- 70 PVC, 90 XLPE
  he_so_k numeric not null,                  -- 115 Cu/PVC, 143 Cu/XLPE
  dien_ap_danh_dinh text not null,           -- '450/750 V', '0,6/1 kV'
  nha_san_xuat text,
  ma_san_pham text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);
```

### 14.6 Bảng cấu trúc lại — thiết bị đóng cắt, tủ, ống, máng, phụ kiện

```sql
create table thiet_bi_dong_cat (
  ma_thiet_bi text primary key,              -- 'MCB-1P-C-16-6KA'
  loai text not null check (loai in ('mcb', 'mccb', 'rccb', 'rcbo', 'isolator')),
  dong_dinh_muc_a numeric not null,
  so_cuc int not null check (so_cuc between 1 and 4),
  duong_cong text check (duong_cong in ('B', 'C', 'D')),
  kha_nang_cat_ka numeric,                   -- Icn (MCB/RCBO) hoặc Icu (MCCB); null với rccb/isolator
  i2_a numeric,                              -- MCCB; MCB tính 1,45·In
  dong_ro_ma int,                            -- rccb/rcbo
  loai_rcd text check (loai_rcd in ('AC', 'A', 'F', 'B')),
  so_mo_dun numeric not null,                -- bề rộng theo module 17,5 mm
  i2t_cho_qua_a2s numeric,
  dien_ap_dinh_muc_v numeric not null,
  tieu_chuan text not null,                  -- 'IEC 60898-1', 'IEC 61008-1', ...
  nha_san_xuat text,
  ma_san_pham text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table tu_phan_phoi (
  ma_tu text primary key,
  vai_tro text[] not null,                   -- {'main','storey','sub'}
  so_pha int not null check (so_pha in (1, 3)),
  so_mo_dun int not null,
  dong_thanh_cai_a numeric not null,
  kieu_lap_dat text not null check (kieu_lap_dat in ('recessed', 'surface')),
  rong_mm numeric not null, cao_mm numeric not null, sau_mm numeric not null,
  cap_bao_ve_ip text,
  nha_san_xuat text,
  ma_san_pham text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table ong_luon_day (
  ma_ong text primary key,                   -- 'ONG-PVC-D20'
  loai text not null,                        -- 'PVC cứng', 'ruột gà', 'HDPE xoắn'
  duong_kinh_ngoai_mm numeric not null,
  duong_kinh_trong_mm numeric not null,
  kieu_lap text[] not null,                  -- ContainmentRun.install áp dụng được
  ban_kinh_uon_min_mm numeric,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table mang_cap (
  ma_mang text primary key,                  -- 'MANG-100x50'
  loai text not null check (loai in ('tray', 'trunking', 'ladder')),
  rong_mm numeric not null,
  cao_mm numeric not null,
  dien_tich_huu_ich_mm2 numeric not null,
  vat_lieu text,
  kieu_lap text[] not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);

create table phu_kien_tuyen (
  ma_phu_kien text primary key,
  ap_dung_cho text not null check (ap_dung_cho in ('conduit', 'tray', 'trunking', 'cable', 'device')),
  loai text not null,                        -- 'co_90', 'te', 'hop_noi', 'kep_ong', 'dau_cosse', ...
  kich_thuoc_tham_chieu text not null,       -- khớp ma_ong / ma_mang / ma_cap
  don_vi text not null,                      -- 'cái', 'bộ', 'm'
  quy_tac_dinh_muc text,                     -- ví dụ '1 kẹp / 0,6 m ống'
  dinh_muc_so numeric,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null
);
```

Migration bảng cấu trúc lại: tạo bảng mới `*_v2`, chép dữ liệu cũ có thể chuyển đổi, đánh dấu dòng thiếu số là `'Cần xác minh'`, sau đó `drop` bảng cũ và `rename` bảng mới. Giá trị bảng tiêu chuẩn (Iz, hệ số) **phải** do kỹ sư nhập từ văn bản tiêu chuẩn có bản quyền mà dự án sở hữu.

**Lệch so với DDL trên (đã áp ở F006, vì dữ liệu cũ không có số):**

- Ở `thiet_bi_dong_cat`, `tu_phan_phoi`, `danh_muc_day_cap`, các cột kỹ thuật ghi `not null` ở DDL trên (trừ khóa, `loai`/`vat_lieu`/`cach_dien`/`so_cuc`/`so_pha`/`vai_tro`/`tiet_dien_pha_mm2`/`ten_hien_thi`) được phép `NULL`, nhưng CHECK `*_du_so_lieu` buộc chúng khác `NULL` khi dòng **không** ở `'Cần xác minh'`. Nghĩa là: dòng thiếu số không thể được phê duyệt. Engine phải coi `NULL` là `PLAYBOOK_MISSING_DATA`.
- `thiet_bi_dong_cat` và `tu_phan_phoi` thêm `ten_hien_thi` (nguồn cho `CatalogItem.display_name`) và `ghi_chu` (giữ text gốc của dữ liệu cũ). `danh_muc_day_cap` thêm `ghi_chu`; mã cáp giữ mã cũ (`DÂY-CU-2_5-NHỰA-ĐƠN`), mã tủ giữ `ma_tu_goi_y` cũ.
- `thiet_bi_dong_cat.loai` thêm `'spd'`, `'meter'` để gộp đủ `mo_dun_thiet_bi` (thiết bị chống sét lan truyền, đồng hồ đa năng) — không xóa ngầm. Mã thiết bị sinh dạng `MCB-1P-16A`, `RCCB-4P-80A`, `SPD-2P`; `so_mo_dun = round(bề rộng minh họa / 17,5)`. 79 thiết bị + 55 mô đun − 48 cặp trùng (loại, số cực, In) = 86 dòng.
- Ánh xạ `tu_phan_phoi`: `loai_tu` 'Tủ điện chính' → `{main}`, 'Tủ điện tầng' → `{storey}`; `dong_danh_dinh_goi_y_a` → `dong_thanh_cai_a`; `kieu_lap_dat` 'Âm tường hoặc nổi' (mơ hồ) → `NULL`.
- Cột `danh_muc_day_cap.dong_mang_tai_sau_hieu_chinh_a` cũ (toàn `NULL`) bị bỏ: Iz nằm ở `kha_nang_mang_dong_cap`. Migration báo lỗi nếu cột cũ có giá trị.

### 14.7 Truy cập playbook trong code

```python
# database/playbook_store.py
class PlaybookSnapshot(Contract):
    playbook_revision: Sha256
    created_at: str
    supply_profiles: list[SupplyProfile]
    parameters: dict[str, DesignParameter]
    load_classes: list[LoadClass]
    terminal_classes: list[TerminalClass]
    object_rules: list[ObjectRule]
    room_rules: list[dict[str, JsonValue]]
    circuit_rules: list["CircuitRule"]
    rcd_rules: list["RcdRule"]
    panel_location_rules: list["PanelLocationRule"]
    panel_envelopes: list["PanelEnvelope"]
    install_methods: list[dict[str, JsonValue]]
    ampacity: list[dict[str, JsonValue]]
    temperature_factors: list[dict[str, JsonValue]]
    grouping_factors: list[dict[str, JsonValue]]
    routing_rules: list[dict[str, JsonValue]]
    catalog: list["CatalogItem"]


class PlaybookRepository:
    def __init__(self, client, storage): ...
    def snapshot(self, project_id: str) -> PlaybookSnapshot:
        """Đọc toàn bộ bảng tính toán (phân trang 500), trộn thiết bị tùy chỉnh của project,
        tính revision, lưu vào bucket playbook-snapshots nếu chưa có."""

    def load(self, playbook_revision: str) -> PlaybookSnapshot:
        """Đọc snapshot đã ghim; cache LRU trong process."""
```

Contract catalog thống nhất cho `playbook_query_catalog` và engine:

```python
class CatalogItem(Contract):
    catalog_id: str
    category: Literal["cable", "protective_device", "cabinet", "conduit", "tray", "fitting"]
    display_name: str
    specs: dict[str, JsonValue]  # cột kỹ thuật của bảng nguồn, tên cột tiếng Anh
    manufacturer: str | None
    product_code: str | None
    verification_status: str


class CircuitRule(Contract):
    circuit_group: str
    kind: Literal["lighting", "socket", "dedicated"]
    dedicated: bool
    max_points: int | None
    max_p_w: float | None
    demand_factor: float | None
    default_power_factor: float | None
    min_phase_mm2: float
    min_in_a: float | None
    default_curve: Literal["B", "C", "D"] | None
    allowed_curves: list[Literal["B", "C", "D"]]
    voltage_drop_limit_pct: float | None
    mixable_with: list[str]
    verification_status: str


class RcdRule(Contract):
    rule_id: str
    circuit_group: str | None
    space_type: str | None
    requirement: Literal["bat_buoc", "khuyen_nghi", "khong"]
    idn_ma: int | None
    rcd_type: Literal["AC", "A", "F", "B"] | None
    implementation: Literal["shared_rccb", "per_circuit_rcbo"]
    priority: int
    verification_status: str


class PanelLocationRule(Contract):
    rule_id: str
    panel_role: Literal["main", "storey", "sub", "all"]
    space_type: str
    allowed: bool
    penalty: float
    min_door_clearance_m: float | None


class PanelEnvelope(Contract):
    panel_role: Literal["main", "storey", "sub"]
    phases: Literal[1, 3]
    mounting: Literal["recessed", "surface"]
    dimensions_m: Dimensions
```

**Hiện thực (F007)** — `contracts/playbook.py`, `database/playbook_store.py`, `tools/common/playbook_tools.py`:

- Mọi contract dòng playbook có thêm `verification_status` và `assumption_note` (cột `ghi_chu_gia_dinh`, §14.2.7). Bổ sung so với khung trên: `room_rules: list[RoomRule]` (có `mounting_height_m`); `LoadClass.phases`; `ObjectRule.common_spaces` (= `khong_gian_thuong_gap`, để nhận diện hộp kỹ thuật/cầu thang); `CircuitRule`/`RcdRule.standard_ref`; `PanelLocationRule.notes`. `SupplyProfile` đặt ở `contracts/playbook.py` (không ở `contracts/panels.py`, tránh trùng contract) và có thêm `name`, `ik3_ka`, `transformer_kva`, `uk_pct`, `r_source_mohm`, `x_source_mohm`, `earth_resistance_ohm`.
- Bảng đọc vào snapshot: `database/playbook_store.py::SNAPSHOT_TABLES` (22 bảng lớp tính toán, trừ `cau_hinh_cong_trinh`). Catalog gồm cả `dau_noi_dien` (category `fitting`); `CatalogItem.specs` dùng tên tiếng Anh và luôn có `source_table`.
- `playbook_revision = canonical_hash(snapshot không gồm playbook_revision, created_at)`; dòng sắp xếp theo khóa chính nên thứ tự đọc không ảnh hưởng. Bảng đọc song song (thread pool), phân trang 500.
- Lưu `playbook-snapshots/{revision}.json` với `upsert=false`; object đã có → tải bản đã lưu (giữ `created_at` gốc) và kiểm lại hash. `load()` kiểm hash, lệch → `PlaybookSnapshotError`.
- `Orchestrator(playbook_source=...)`: `run_stage()` gọi `snapshot(project_id)` trước khi chuyển `RUNNING`, ghim vào `RunContext.playbook_revision`; runner ghi vào `SourceRefs.playbook_revision`.
- Catalog bảng hỏi (tạm tới F009): `checklist_catalog_from_snapshot()` + `PlaybookStore.catalog()`; `revision` = `playbook_revision` của snapshot project.
- Quyền: migration `20261202000002_playbook_grants.sql` thu hồi mọi quyền trên bảng playbook rồi cấp `select` cho `service_role`, `authenticated` (project không tự cấp quyền mặc định cho bảng do migration tạo).

---

## 15. Đầu ra: IFC, SLD, bảng tính cáp, BOQ

### 15.1 IFC cuối

`exports/{export_id}/model.ifc` — IFC4, kiến trúc gốc + toàn bộ hệ điện, đáp ứng §6.3. `Pset_MVP_Design` trên từng phần tử chứa: `ProjectId`, `ExportId`, `Stage`, `EntityId`, `CircuitId`, `PanelName`, `CircuitName`, `Ib_A`, `In_A`, `Iz_A`, `CableDesignation`, `Length_m`, `VoltageDrop_pct`, `VerificationStatus`.

### 15.2 SLD

`sld/renderer.py` sinh SVG thuần, tất định (cùng payload → cùng byte), mỗi tủ một trang + một trang cây tủ.

| Nội dung | SLD sơ bộ (panels) | SLD hoàn chỉnh (sizing) |
|---|---|---|
| Cây tủ, feeder | ✓ | ✓ |
| Thanh cái, tên tủ, số pha | ✓ | ✓ |
| Mỗi mạch: số thứ tự, tên, Pb/Ptt (kW), Ib (A), pha | ✓ | ✓ |
| Nhóm RCD logic (khung bao các mạch, IΔn/loại yêu cầu) | ✓ | ✓ (kèm thiết bị thật) |
| CB: loại, In, số cực, đường cong, Icn | — | ✓ |
| RCCB/RCBO: In, IΔn, loại | — | ✓ |
| Cáp: ký hiệu, tiết diện, chiều dài, phương pháp lắp | — | ✓ |
| ΔU% cộng dồn, Ik max tại thanh cái | — | ✓ |
| Tủ: mã catalog, số module dùng/tổng | — | ✓ |
| Chú thích "giá trị chưa kiểm chứng" khi có `PLAYBOOK_UNVERIFIED` | ✓ | ✓ |

Bố cục: thanh cái ngang ở trên, mạch ra dọc xuống, nhóm RCD là thanh cái phụ; khổ A3 ngang (420 × 297 mm, `viewBox` theo mm); nhiều mạch hơn một trang thì chia trang. Workbench không hiển thị file này: tab "Sơ đồ SLD" vẽ lại cùng nội dung trên trình duyệt (§16.2 mục 7, M21).

**Định danh phần tử (M21):** mỗi tủ (thanh cái; ô tủ ở trang cây tủ), mạch, nhóm RCD, feeder được bọc trong `<g data-kind="panel|circuit|rcd|feeder" data-ref="{id thực thể}">` kèm một `<rect class="hit">` trong suốt (`fill="none" stroke="none"`) để bấm trúng nét mảnh; gốc `<svg>` có `data-page-id` (`tree`, `{panel_id}`, `{panel_id}-p{n}`) và `data-panel-id`. Không đổi hình in, vẫn tất định.

SLD hoàn chỉnh (F027, `render_final_sld`): cùng bố cục và chia trang; bảng dưới mỗi mạch thêm hàng CB (loại, đường cong, In, số cực), Icn (kA), cáp (vật liệu/cách điện, tiết diện), L (m), phương pháp lắp, ΔU cộng dồn (%), Ik max (tại thanh cái) và Ik min (cuối tuyến); tuyến chưa có `LineSizing` ghi "—". Tiêu đề tủ ghi mã vỏ tủ, mô đun dùng/tổng và dự phòng; nhãn thanh cái ghi CB tổng và Ik max; feeder vào (và cạnh cây tủ) ghi thiết bị, cáp, ΔU%; nhóm RCCB ghi thiết bị thật (In, IΔn, loại).

### 15.3 `cable_schedule.csv`

UTF-8 **có BOM** (để Excel hiển thị tiếng Việt), phân cách `,`, dấu thập phân `.`, một dòng cho mỗi `LineSizing`.

| Cột | Ví dụ |
|---|---|
| `line_id`, `owner_type`, `owner_id` | `…`, `circuit`, `…` |
| `panel_name`, `circuit_no`, `circuit_name` | `TĐ-T2`, `3`, `Ổ cắm phòng ngủ 1` |
| `from`, `to` | `TĐ-T2`, `OC-T2-05` (thiết bị cuối) hoặc tên tủ con |
| `phases` | `L2` |
| `p_demand_kw`, `power_factor`, `ib_a` | `1.8`, `0.9`, `8.7` |
| `protection` | `MCB 1P C16 6kA` |
| `in_a` | `16` |
| `cable_designation`, `material`, `insulation`, `cores`, `phase_mm2`, `neutral_mm2`, `pe_mm2` | `Cu/PVC 1×2,5`, `Cu`, `PVC`, `1`, `2.5`, `2.5`, `2.5` |
| `install_method`, `k_temperature`, `k_grouping`, `iz_a` | `B1`, `0.94`, `0.8`, `18.4` |
| `length_m` | `23.6` |
| `du_own_pct`, `du_total_pct`, `du_limit_pct` | `1.42`, `2.31`, `5` |
| `ik_max_ka`, `ik_min_ka` | `4.2`, `0.61` |
| `containment_ids` | `CT-0012;CT-0031` |
| `checks_ok` | `true` |
| `verification_status` | `unverified` |

### 15.4 `boq.csv`

Cùng định dạng CSV như trên. Một dòng cho mỗi `(category, catalog_id)`, có tổng theo tầng.

| Cột | Ý nghĩa |
|---|---|
| `item_no` | STT |
| `category` | `device` \| `cabinet` \| `protective_device` \| `cable` \| `conduit` \| `tray` \| `fitting` \| `accessory` |
| `catalog_id` | Mã playbook |
| `description` | Tên hiển thị |
| `unit` | `cái`, `bộ`, `m` |
| `quantity_total` | Tổng |
| `quantity_by_storey` | JSON gọn: `{"Tầng 1": 12.5, "Tầng 2": 30.1}` |
| `basis` | Cách tính, ví dụ `Σ length_total_m × số lõi đơn` |
| `verification_status` | Trạng thái dữ liệu catalog |

Quy tắc tính: cáp = Σ `length_total_m` (theo mã cáp; dây đơn nhân số ruột pha + N + PE); ống/máng = Σ chiều dài `path` (+ `DU_PHONG_CHIEU_DAI_PCT`); phụ kiện = số góc/nhánh của path + định mức `phu_kien_tuyen.dinh_muc_so`; thiết bị đóng cắt, tủ, thiết bị đầu cuối = đếm.

Hiện thực F029 (`exports/boq.py::build_boq`, `exports/cable_schedule.py::build_cable_schedule`): số làm tròn 3 chữ số, bỏ số 0 thừa; dòng sắp tất định. Cáp chia tầng theo tỉ lệ chiều dài đoạn tuyến; `quantity_by_storey` dùng tên `IfcBuildingStorey`. Thiết bị đầu cuối gom theo `terminal_class_id` (không có thì `device_type`). CB đầu feeder từ điểm đấu nối nguồn tính ở tầng tủ phía dưới (như `design_apply`). Góc/nhánh ống/máng dùng cùng thuật toán BEND/TEE/CROSS của `layer_routing`, kích thước tham chiếu = ống/máng có mã nhỏ nhất tại điểm đó; khớp mục `phu_kien_tuyen` theo `applies_to` = loại ống/máng, `loai` chứa từ khóa (co/cút/bend, tê/tee, thập/cross) và `kich_thuoc_tham_chieu` = mã hoặc nhãn kích thước ống/máng; không khớp → dòng `fitting` không mã (`verification_status=missing`) + issue `PLAYBOOK_MISSING_DATA` (warning). Mục `phu_kien_tuyen` khác có `dinh_muc_so` = định mức × lượng (m ống/máng/cáp hoặc số thiết bị) của vật tư có mã `kich_thuoc_tham_chieu`, đơn vị đếm làm tròn lên theo tầng. Thiếu `DU_PHONG_CHIEU_DAI_PCT` → `PLAYBOOK_MISSING_DATA`, không xuất. `cable_schedule.csv`: `from` của feeder từ nguồn ghi "Điểm đấu nối nguồn"; `to` của mạch = `proposed_id` thiết bị cuối; `phases` nối bằng `;`; `verification_status=verified` khi cáp và thiết bị bảo vệ đều "Đã phê duyệt".

---

## 16. API local và frontend tối giản

### 16.1 API

FastAPI, chạy `uv run python -m api` tại `127.0.0.1`. Token đơn giản `API_TOKEN` (tùy chọn) trong header `Authorization: Bearer`. Người duyệt lấy từ `settings.local_reviewer_id`.

| Method | Path | Mô tả |
|---|---|---|
| GET | `/health`, `/readiness` | Sức khỏe, kiểm tra Supabase (bảng, bucket) |
| POST | `/projects` (multipart: `name`, `file`) | `project_create` + `ifc_upload_architecture` |
| GET | `/projects` | Danh sách |
| GET | `/projects/{id}` | `ProjectState` + `stage_states` + phase |
| GET | `/projects/{id}/questionnaire/template` | Template |
| POST | `/projects/{id}/questionnaire/custom-devices` | Thiết bị tùy chỉnh |
| POST | `/projects/{id}/questionnaire/submit` | Nộp |
| GET | `/projects/{id}/questionnaire/load-context` | Ngữ cảnh tải |
| POST | `/projects/{id}/stages/{stage}/run` `{message, feedback}` | Chạy phần engine của stage (trả `run_id`, chạy nền); `panels`/`routing` do host AI làm qua MCP |
| POST | `/projects/{id}/stages/{stage}/cancel` | Huỷ lượt chạy |
| GET | `/projects/{id}/stages/{stage}/draft?section&offset&limit` | Đọc draft |
| POST | `/projects/{id}/stages/{stage}/draft/operations` `ModifyDraftInput` | Sửa |
| POST | `/projects/{id}/stages/{stage}/draft/form` `{entity_type?, entity_id?, values}` | Form thêm/sửa phần tử (§8.3.1, chỉ đọc) |
| POST | `/projects/{id}/stages/{stage}/draft/undo` \| `/draft/redo` `{expected_version}` | Hoàn tác / làm lại (§8.3.2) |
| GET | `/projects/{id}/changes?limit` | Các đợt thay đổi, mới nhất trước (M37) |
| POST | `/projects/{id}/recompute` | "Cập nhật": tính lại mọi stage đang cần cập nhật, chỉ phần bị ảnh hưởng (M37) |
| POST | `/projects/{id}/changes/{change_set_id}/undo` | Hoàn tác một đợt sửa của kỹ sư hoặc agent (M37) |
| POST | `/projects/{id}/finalize` `{request_id, bundle, acknowledged}` | Duyệt cuối bộ bốn version (M38). `409` kèm lý do khi chưa đủ điều kiện; bấm lại để chạy tiếp khi đứt giữa lúc ghi IFC |
| POST | `/projects/{id}/stages/{stage}/reconcile` `{mode: "partial"\|"full"}` | Đối soát stage stale |
| GET | `/projects/{id}/stages/{stage}/revisions` | Lịch sử |
| GET | `/projects/{id}/stages/{stage}/revisions/{version}` | Một revision |
| GET | `/projects/{id}/proposals` | Đề xuất đang chờ kỹ sư |
| POST | `/projects/{id}/proposals/find` | Tìm và hiện đề xuất (M42) |
| POST | `/projects/{id}/proposals/{pid}/accept` \| `/keep` \| `/alternative` `{x_m, y_m}` | Đồng ý, giữ nguyên, chọn vị trí khác. Trả `ProposalDecision` |
| GET | `/projects/{id}/agent` | Hội thoại gần nhất, đã cấu hình khóa hay chưa (M46) |
| POST | `/projects/{id}/agent/messages` `{text, new_conversation}` | Gửi tin, chạy nền; `409 AGENT_BUSY`, `503 LLM_NOT_CONFIGURED` |
| POST | `/projects/{id}/agent/events` `{kind}` \| `/resume` \| `/stop` \| `/limit` `{token_limit}` | Báo nút vừa bấm, tiếp tục, dừng, nâng trần |
| POST | `/projects/{id}/questionnaire/draft` `{model_revision, answers}` | Lưu nháp câu kỹ sư vừa tick (M46) |
| POST | `/projects/{id}/export` | Xuất |
| GET | `/projects/{id}/artifacts?stage&kind` | Danh sách artifact |
| GET | `/projects/{id}/artifacts/{artifact_id}/download` | Tải (stream từ Storage) |
| POST | `/projects/{id}/artifacts/{artifact_id}/retry` | Render lại SLD lỗi |
| GET | `/projects/{id}/floor-plan` | Mặt bằng 2D theo tầng của IFC kiến trúc (chỉ đọc, §16.2) |
| GET | `/projects/{id}/architecture-ifc` | File IFC kiến trúc gốc cho trình xem 3D (chỉ đọc, §16.2); khác `/ifc` là working model |
| GET | `/projects/{id}/device-shapes` | Hình, hướng và điểm neo thiết bị của bản nháp cho tab 3D (chỉ đọc, §6.5) |
| GET | `/projects/{id}/floor-plan/properties/{global_id}` | Property set một phần tử IFC (chỉ đọc) |
| WS | `/projects/{id}/events` | Sự kiện thời gian thực |

Mã lỗi HTTP: `400` input sai, `404` không có, `409` `VERSION_CONFLICT`/`STALE_SOURCE`/transition không hợp lệ, `422` validation, `500` lỗi hệ thống. Thân lỗi: `{"error": {"code", "message", "issues"}}`.

**Sự kiện WebSocket** (cũng lưu `pipeline_events`):

```python
class PipelineEvent(Contract):
    project_id: str
    run_id: str
    seq: int
    type: Literal[
        "phase",
        "stage_status",
        "message",
        "tool_start",
        "tool_result",
        "draft_saved",
        "artifact",
        "issue",
        "proposal",
        "error",
        "done",
    ]
    payload: dict[str, JsonValue]
    created_at: str
```

`tool_result` chỉ gửi bản tóm tắt (`status`, số issue, kích thước), không gửi toàn bộ dữ liệu.

Sự kiện của agent (M46) có `type="agent"`, `payload={run_id, type, payload}`; không lưu `pipeline_events`, không có `seq`. Tải lại trang thì đọc `GET /projects/{id}/agent`.

**Chi tiết triển khai (F030):**

- `POST .../run` và `.../reconcile` trả `202 {run_id}` sau khi kiểm tra chuyển trạng thái (lỗi → `409` ngay); lượt chạy chạy nền (`Orchestrator.start_stage`). `reconcile` `mode="partial"` = đối soát §5.4, `"full"` = chạy lại stage.
- `seq` tăng dần trong **một** `run_id` (bắt đầu từ 0), mọi sự kiện của lượt chạy (kể cả `message`/`tool_*` của Agent và lượt tự kích hoạt như sizing sau duyệt routing) đi qua `Orchestrator._event`: lưu `pipeline_events` trước, rồi phát qua `event_sink` (bus trong tiến trình) tới WebSocket.
- WS `/projects/{id}/events?run_id=&after_seq=`: khi kết nối gửi lại sự kiện đã lưu (`replayed: true`; không có `run_id` → tối đa 500 sự kiện gần nhất của project), rồi đẩy sự kiện mới, bỏ trùng theo `(run_id, seq)`. Client gửi `"ping"` → `{"type": "pong"}`. Token: `Authorization: Bearer` hoặc subprotocol `volt-token.<base64url(token)>` (trình duyệt).
- `GET .../draft`: không có `section` → metadata + `sections` (số phần tử mỗi danh sách trong payload) + phần payload không phải danh sách; có `section` → `items` phân trang `offset`/`limit` (`section` không tồn tại → `400`). `draft/operations` nhận `ModifyDraftInput` và sửa draft mới nhất.
- Lỗi request (Pydantic/FastAPI) → `400 INVALID_INPUT` với `issues[].path`; `KeyError`/`LookupError` → `404 NOT_FOUND`; `StoreConflict` (gồm `TransitionError`) → `409` với `code` §8.5 + `details`; `ValueError` khác → `422`; Storage từ chối object vì quá lớn (HTTP 413) → `413 STORAGE_OBJECT_TOO_LARGE`; lỗi Supabase/mạng/khác → `500` (mã `SUPABASE_DATABASE_ERROR`, `SUPABASE_STORAGE_UNAVAILABLE`, `BACKEND_NETWORK_ERROR`, `INTERNAL_ERROR`), không lộ thông điệp nội bộ.
- `POST .../artifacts/{id}/retry` chỉ cho SLD `failed` (khác → `409`); hàng lỗi cũ được ghi `error.replaced_by` và bị ẩn khỏi danh sách mặc định.
- `settings.local_reviewer_id` (env `LOCAL_REVIEWER_ID`, mặc định `00000000-0000-4000-8000-000000000001`).
- Đường cũ (`/projects/{id}/review`, `/agent/run`, `/agent/ws`, `/panels`) đã xóa ở F032; mọi client/test dùng `/stages` + WebSocket `/events`. Helper test: `tests/support/stage_api.py` (chạy nền rồi chờ `Orchestrator.background`).

### 16.2 Frontend

HTML + JS thuần, phục vụ tĩnh từ `api/static/` (chuyển từ `electrical_design/web/`). Không có bước build, trừ thư viện 3D đóng gói sẵn trong `api/static/vendor/thatopen/` (mục 6). Một trang, các khu vực:

1. **Danh sách project / tạo project:** tên + chọn file IFC.
2. **Thanh giai đoạn** (M39, đầu trang): 6 giai đoạn với trạng thái (màu: chưa làm, đang chạy, có bản nháp, đã duyệt cuối, cần cập nhật, lỗi), nút **Cập nhật** (chỉ hiện khi có phần cũ). Nút **Chạy**, **Hủy**, **Xuất** của giai đoạn đang chọn ở cột trái, kèm **Duyệt cuối** (M61, chỉ hiện khi bấm được, gồm cả "Ghi IFC tiếp"). Cột phải là chat (M46, `chat.js`): tin nhắn, các đợt **Thay đổi** với **Hoàn tác** (`flow.js`), thẻ bảng hỏi (`survey.js`), thẻ đề xuất, các nút trả lời do trợ lý đưa ra khi cần ý kiến (M63, `docs/agent-flow.md` §6.12).
3. **Nhật ký chạy** (thu gọn ở đáy cột phải từ M46): luồng sự kiện WebSocket (tin nhắn hệ thống, tool đang gọi, lỗi). Từ M07 không còn ô feedback: kỹ sư sửa bằng lời trong chat. Dải **phiên đang mở** (phiên host, nút **Hủy phiên**) và dải link review nằm dưới thanh tiến trình; khối **Kết nối Claude / ChatGPT** (lệnh chạy MCP server và `claude mcp add`) ở cột trái.
4. **Khu review** của stage đang chọn:
   - Bảng draft phân trang theo `section` (thiết bị / mạch / tuyến / sizing) với cột trạng thái thay đổi (`new`, `affected`, `removed`, `lock_conflict`) và biểu tượng khóa.
   - Danh sách issue theo mức độ.
   - Sửa thiết bị bằng form đầy đủ trên mặt bằng (§10.12); stage khác tạm dùng form tối giản: chọn thực thể → chọn trường cho phép → nhập giá trị + lý do → gửi `draft/operations`.
   - Nút **Hoàn tác** / **Làm lại** cho stage đang chọn (§8.3.2).
   - Duyệt cuối nằm ở cột trái, cạnh nút Xuất (M61), không còn duyệt từng stage. Nút **Yêu cầu sửa** đã bỏ ở M07 (phản hồi đi qua chat).
   - Hộp **Đề xuất thay đổi từ chat** (`api/static/proposals.js`, M43): số trước/sau, ba nút **Đồng ý**, **Giữ nguyên**, **Chọn vị trí khác**; vị trí cũ và mới trên mặt bằng.
   - Tải xuống artifact (SVG, CSV, IFC).

5. **Mặt bằng 2D theo tầng** (F034, quyết định người dùng 2026-12-07): tab tầng, bật/tắt lớp, zoom/kéo, chú giải ký hiệu.
   - Nền: phòng, tường, cửa, cầu thang… và **mọi thiết bị điện có trong IFC** (`IfcOutlet`, `IfcLightFixture`, `IfcSwitchingDevice`, `IfcElectricDistributionBoard`, `IfcJunctionBox`, `IfcCable*`…; không có hình học vẫn vẽ ký hiệu tại gốc placement).
   - Overlay từ draft mới nhất: thiết bị (`devices`), tủ (`panels`), tuyến cáp (nét đứt, M23) + ống/máng + trục đứng và ứng viên trục (`routing`; vẽ trên lớp thiết bị, bật tắt theo chip Tuyến cáp, M24) theo `storey_id`; tải lại khi WebSocket báo `tool_result` của `*_save_draft`/`*_modify_draft` hoặc `done`/`stage_status`. Thiết bị draft che thiết bị IFC trùng `ifc_global_id`.
   - Bấm phần tử bất kỳ → bảng thông tin (pset IFC tải lười; thiết bị/tủ/tuyến: trường draft + phòng, mạch, chiều dài…).
   - **Kéo thả** (bật công tắc "Kéo thả", luôn xác nhận + lý do trước khi ghi): thiết bị → `set position_m`, tủ → `set location.position_m` (giữ z), tuyến mạch nhánh → thêm một `via_points` (z theo đoạn bị kéo; backend đi lại tuyến). Tất cả qua `draft/operations` với `expected_version` của draft; backend quyết định trạng thái/khóa (`INVALID_TRANSITION`, `VERSION_CONFLICT`). Không sửa tọa độ đoạn tuyến trực tiếp, không sửa hình học kiến trúc.
   - **Lớp theo phần tử IFC** (F035, quyết định người dùng 2026-12-08): hiển thị **mọi `IfcElement`** của tầng (trừ lỗ mở, phần tử ảo; cụm `IfcElementAssembly` vẽ phần tử con), mỗi phần tử một `layer`: `space`, `wall` (tường/cột), `window`, `door`, `stair`, `rail`, `slab` (sàn/mái — tầng mái là một storey riêng, hiện sẵn), `covering` (trần/ốp, tắt sẵn), `structure` (dầm, mullion, tấm…), `furniture` (đồ rời: `IfcFurniture`, `IfcSystemFurnitureElement`), `sanitary`, `kitchen`, `plant` (nhận diện theo tên, M17), `equipment` (`IfcElectricAppliance`, `IfcFlowTerminal`; proxy có tên tủ lạnh/TV/máy giặt…), `other` (proxy và lớp chưa phân nhóm), `lighting` (`IfcLightFixture`/`IfcLamp` + đèn draft `device_type="light"`; công tắc, tuyến cáp giữ lớp cũ), `ifcelec` (thiết bị điện IFC còn lại), `grounding`, `lightning`. Chip lớp sinh theo tầng (kèm số lượng), trạng thái bật/tắt giữ khi đổi tầng.
   - **Nối đất / chống sét chỉ là lớp xem** dữ liệu có sẵn trong IFC (nhận diện theo tên: tiếp địa, cọc, earth… / thu sét, kim thu, lightning…), **không** thiết kế (vẫn ngoài phạm vi §1.2). Lớp nối đất luôn có chip ở tầng 1 (`role="ground"`: tên tầng 1/trệt/ground, nếu không thì tầng thấp nhất cao độ ≥ 0), chống sét ở tầng mái (`role="roof"`: tên mái/roof/tum, nếu không thì tầng cao nhất); không có dữ liệu → chip ghi "không có dữ liệu".
   - **Phần tử đi qua nhiều tầng** (quyết định người dùng 2026-12-08): tường, cột, cửa, lan can, kết cấu (lớp vẽ bằng mặt cắt) gán ở tầng **thấp hơn** trong IFC nhưng đi qua mặt cắt của tầng đang xem (ví dụ cột gán tầng sân cao tới mái) cũng được vẽ ở tầng này, kèm `host_storey` = tầng gán; không mượn ngược từ tầng trên xuống; không tính lại vào `summary`.
   - **Nội thất và chế độ hiển thị** (M17, quyết định người dùng 2026-12-17): nội thất, thiết bị vệ sinh, bếp, cây, đồ gia dụng vẽ bằng nét nhìn từ trên xuống. Mặc định là bản vẽ điện (nội thất xám nhạt); nút bật/tắt **Kiến trúc** cho nội thất đủ nét và ẩn hệ điện (quyết định người dùng 2026-12-23: bỏ nút "Thiết kế điện", "Chỉ điện"). Bật hoặc tắt nút sẽ đặt lại các chip lớp, sau đó vẫn bật tắt từng lớp. Món quá nhỏ trên màn hình chỉ còn đường bao. Bấm "Thêm thiết bị" khi đang bật Kiến trúc thì tự về bản vẽ điện. Chế độ lưu `localStorage` (`mvp.plan-mode.v1`). Nút "Thu gọn" cạnh "Vừa khung" ẩn công cụ và chip lớp, chỉ còn hàng chọn tầng (`mvp.plan-tools-collapsed.v1`); không đổi lớp đang bật.
   - **Lớp "Phân mạch"** (M21, quyết định người dùng 2026-12-19): sơ đồ, **không phải tuyến cáp**. Mỗi mạch có thiết bị ở tầng đang xem: cung cong (Bézier bậc 2, lệch 25 % độ dài đoạn, cùng một phía) nối thiết bị theo chuỗi láng giềng gần nhất bắt đầu từ thiết bị gần tủ nhất; cung nét đứt kèm mũi tên về tủ khi tủ cùng tầng, ngược lại nhãn có "↗"; vòng màu quanh thiết bị; nhãn `{tên tủ}/C{số mạch}`. Màu theo thứ tự mạch (tên tủ, số mạch), chỉ để phân biệt. Bấm mạch → mạch khác mờ đi, thiết bị của mạch nổi bật, cột phải hiện thông tin chỉ đọc (tủ, nhóm, kiểu, pha, Pb, hệ số nhu cầu, Ptt, cosφ, Ib, RCD, danh sách thiết bị; CB/cáp "—" tới stage Tiết diện). Thuộc nhóm lớp điện (ẩn ở chế độ Kiến trúc).
   - **Bố cục:** kéo thanh chia giữa các cột để đổi độ rộng hai cột bên: cột trái 180–640 px, ≤ 45% cửa sổ; cột phải (chat) từ 180 px, ≤ 70% cửa sổ, luôn chừa ít nhất 320 px cho mặt bằng (M61). Kéo hẹp hơn 120 px, bấm nút hoặc bấm đúp/Enter để thu gọn/mở; lưu `localStorage` (`mvp.layout.v1`, chỉ tùy chọn hiển thị). Cửa sổ nhỏ lại chỉ làm hẹp độ rộng hiển thị, không sửa độ rộng đã lưu. Chat phóng to được trong trang, không nhớ. Từ 801 px chat ở bên phải; ≤ 800 px xếp dọc. Khung thông tin phần tử chỉ hiện khi đang chọn phần tử hoặc mở form.

6. **Trình xem 3D** (M16, quyết định người dùng 2026-12-17): tab "3D", **chỉ xem**, dùng `@thatopen/components`.
   - Hiện IFC kiến trúc (trừ khối `IfcSpace`) và thiết bị, tủ của draft mới nhất tại `position_m`. Bấm thiết bị → tên, loại, cao độ.
   - Một mặt cắt ngang, ẩn phần phía trên. Đổi cao độ bằng thanh trượt, ô nhập số, mũi tên trong cảnh, hoặc nút tầng (cắt ở `cut_z`, giống mặt bằng 2D). Mặt bị cắt tô đặc, viền đậm.
   - Không sửa draft.
   - **Cáp** (M23, quyết định người dùng 2026-12-22): mỗi đoạn tuyến của bản nháp Đi tuyến là một hộp mảnh theo trục đoạn (`cableBoxes()` trong `api/static/viewer3d_logic.js`, cáp trục và mạch nhánh hai màu, bề dày chỉ để vẽ), công tắc "Cáp" kèm số tuyến. Bấm đoạn cáp → tên mạch/feeder, mã cáp và thiết bị bảo vệ từ section `lines` của bản nháp Tiết diện ("chưa tính sizing" khi chưa có). Nhìn từ trên với mặt cắt, cáp của tầng đang cắt (giữa mặt cắt và sàn tầng trên, thường đi trên trần giả) được hạ xuống ngay dưới mặt cắt và vẽ đè (`cableFlatten()`), để thấy đủ như mặt bằng 2D; ở phối cảnh cáp vẽ đúng cao độ và bị mặt cắt ẩn như mọi phần tử khác.

7. **Sơ đồ SLD** (M21, quyết định người dùng 2026-12-19): tab riêng, **chỉ xem**, vẽ trên trình duyệt từ bản nháp Tủ & mạch (kèm bản nháp Tiết diện khi có, công tắc "Kết quả Tiết diện"), nền tối. Nội dung giống SLD của `sld/renderer.py`; file SVG in/tải vẫn do máy chủ sinh.
   - **Cây tủ:** mỗi tầng một dải ngang (tầng cao ở trên, vạch đứt và tên tầng + cao độ bên trái), tủ là hộp trong cột theo phòng (`location.space_id`, tên phòng ở trên, cột xếp theo x của tủ). Cáp trục mỗi tuyến một màu: ra từ đáy tủ cấp, chạy làn ngang dưới dải tủ, vào đáy tủ nhận; lên tầng trên thì đi trục đứng ở lề trái, không cắt qua hộp tủ. Điểm đấu nối nguồn ở dưới cùng. Bấm tủ: viền đỏ, cáp trục vào/ra nổi bật, cáp khác mờ; bấm đúp: mở SLD của tủ.
   - **SLD từng tủ:** feeder vào, thanh cái ngang, mỗi mạch một đường dọc (RCBO "R", tiếp điểm CB khi đã có Tiết diện) xuống thẻ giá trị (số mạch, tên, Pha, Pb, Ptt, Ib; thêm CB, Icn, cáp, L, PP lắp, ΔU, Ik khi có Tiết diện), cột nhãn hàng bên trái; cụm RCD là khung nét đứt (RCCB chung có hộp RCD và thanh cái phụ). Không chia trang, rộng thì cuộn ngang.
   - Bấm tủ / mạch / cụm RCD / feeder → thông tin ở cột phải; nút **Xem trên mặt bằng** chuyển tab, sang đúng tầng, chọn và zoom tới phần tử (RCD → mạch đầu của cụm, feeder → tủ nhận). Thu phóng bằng nút hoặc Ctrl + cuộn; cuộn thường để cuộn trang.

**Triển khai (M21):** `api/static/sld_layout.js` (logic thuần: `treeLayout()`, `panelLayout()`, `circuitBlocks()`, `sizingIndex()`, định dạng giống renderer), `api/static/sld.js` (`createSldView()`: vẽ bằng `createElementNS` + `textContent`, dữ liệu từ `plan.js::getScene()` + `plan.panelsDraft()`, tải bản nháp Tiết diện `lines`, `rcd_selections`, `panel_selections`). Logic thuần lớp phân mạch trong `ui.js`: `circuitSchematic()` (gọi từ `planOverlay()`), `circuitInfoSections()`. `plan.js` thêm `drawCircuit()`, `focus(kind, ref)`, `showEntity(kind, ref, onLocate)`; overlay tải thêm section `rcd_groups`.

Questionnaire dùng form sinh từ `QuestionnaireTemplate`.

**Hình thiết bị (M18):** thiết bị có trong `device-shapes` vẽ bằng hình thật, loại còn lại vẽ ký hiệu. Thiết bị nhỏ hơn 8 px trên màn hình có thêm chấm màu 7 px để dễ tìm và bấm. API lỗi → dùng ký hiệu cho mọi loại.

**Triển khai (M16):** `api/static/viewer3d.js` (`createViewer3d()`), logic thuần `viewer3d_logic.js`; dữ liệu draft lấy từ `plan.js::getScene()`, không gọi API lần hai.
- **Nạp model:** trình duyệt tải `GET /projects/{id}/architecture-ifc`, chuyển sang `.frag` trong Web Worker, lưu Cache Storage theo `model_revision` + `CONVERTER_VERSION` (giữ 5 bản, xóa được, tái tạo được). Sửa `convert.worker.js` thì tăng `CONVERTER_VERSION`.
- **Tọa độ:** IFC `(x, y, z)` → three.js `(x, z, -y)`. `IfcImporter` còn dời model về gần gốc; thiết bị và cao độ cắt dời theo `model.getCoordinates()`. Giao diện luôn ghi cao độ IFC.
- **Thư viện:** nguồn ở `frontend/viewer3d/` (phiên bản ghim trong `package-lock.json`), kết quả build được commit, nên chạy Workbench không cần Node và không tải gì từ CDN. Build lại: `cd frontend/viewer3d && npm ci && npm run build`. Không sửa tay file trong `vendor/`.

**Triển khai (F034):** `ifc_engine/floor_plan.py` (`extract_floor_plan()`, mặt cắt ngang ở cao độ tầng + 1,2 m — tham số hiển thị, không phải giá trị kỹ thuật điện; phòng/cầu thang/thiết bị điện vẽ dấu chân). `workflow/floor_plan_cache.py` (`load_floor_plan()`, dùng chung với ảnh phòng M59) cache kết quả cạnh file IFC kiến trúc trong `workspace_dir` theo `model_revision` (xóa được, tái tạo được). Frontend: `api/static/plan.js` (vẽ SVG, port `viewer.html`), logic thuần `planOverlay()`/`dragOperation()`/`symbolKind()`/`isOverlayEvent()` trong `ui.js`; giao diện tone tối 3 cột (project + tiến trình | mặt bằng / review | thông tin + nhật ký).

**Triển khai (F035):** `ifc_engine/floor_plan.py`: `category_of()` mở rộng ra mọi `IfcElement`, `layer_of()` (lớp + nhận diện theo tên đã bỏ dấu), `storey_roles()`, `fast_footprint()` (dấu chân = hợp bao lồi XY từng face set của lưới `IfcTriangulatedFaceSet`/`IfcPolygonalFaceSet`, kể cả mapped item — tránh kernel hình học chạy hàng phút với mặt đa giác hàng chục nghìn đỉnh); `_add_crossing_elements()` (dùng lại lưới đã dựng, cắt ở cao độ tầng trên); `FLOOR_PLAN_VERSION=3` bỏ cache cũ. Frontend: `PLAN_LAYERS`/`storeyLayers()`/`elementLayer()`/`deviceLayer()`/`dragSidebarWidth()`/`parseLayoutState()` trong `ui.js`, `layout.js` (`initLayout()`), `plan.js` vẽ theo lớp + `ResizeObserver`.

**Triển khai (M17):** `ifc_engine/plan_lines.py`, chỉ để hiển thị; `geometry`, `fast_footprint()` và `read_furniture()` không đổi.
- **Trường mới của bản ghi:** `lines` (các đường gấp khúc XY, mét), `lines_source` (`projection` | `symbol`), `z_level` (cao độ bề mặt trung vị; món cao vẽ sau để che món thấp). Không có nét, hoặc hình lỗi, thì không có ba trường này và frontend vẽ đường bao như cũ.
- **Nét chiếu:** đọc thẳng face set và `IfcFacetedBrep`, hình khác qua kernel. Giữ cạnh biên, cạnh gấp trên 30° và cạnh bao dáng; bỏ cạnh bị che bằng z-buffer ô 6 mm. Mỗi món tối đa 4000 điểm.
- **Dùng chung hình học:** nhớ theo `IfcMappedItem`, rồi theo nội dung lưới (Revit hay xuất bản sao), tính trong tọa độ riêng của phần tử.
- **Ký hiệu vẽ sẵn:** giường khi có tấm đầu giường dọc đúng một cạnh hoặc gối dồn về một đầu, và hai dấu hiệu không trái nhau; sofa, ghế khi là một món rời, có lưng ở đúng một cạnh và vùng mặt ngồi gần như không có nét. Không chắc hướng thì dùng nét chiếu.
- **Nhận diện loại đồ:** từ khóa trong `plan_lines.py`, không đọc playbook để cache không phụ thuộc playbook; unit test đối chiếu với `nhan_dien_noi_that`. Từ khóa này **không** ảnh hưởng engine.
- `FLOOR_PLAN_VERSION=4`. Nét chi tiết không nhận chuột, bấm chọn vẫn theo dấu chân.

**Triển khai (F031):** `api/static/index.html`, `app.js` (DOM + gọi API), `ui.js` (logic thuần, kiểm bằng node trong `tests/e2e/test_frontend_smoke.py`), `styles.css`; phục vụ tại `/` và `/static/*` (không cần token, dữ liệu vẫn cần). Cột trạng thái thay đổi suy từ `diff.changes` (`added`→`new`, `modified`→`affected`, `removed`→`removed`) và issue `LOCK_CONFLICT` (ưu tiên, → `lock_conflict`); khóa = `meta.locked_fields`. Form sửa liệt kê trường của thực thể (trừ `meta`, id), backend quyết định trường nào được sửa. SVG SLD ban đầu hiển thị bằng `<img>` từ blob; từ M21 tab SLD vẽ trên trình duyệt từ bản nháp (xem mục 7), file SVG chỉ để tải. `electrical_design/web/` đã bị bỏ.

---

## 17. Lộ trình

Xem [implementation-plan.md](implementation-plan.md).

---

## 18. Giả định và câu hỏi còn mở

### 18.1 Giả định

1. File IFC kiến trúc là IFC4, có `IfcBuildingStorey`, `IfcSpace` với hình học, tường có độ dày; có trần (`IfcCovering CEILING`) và hộp kỹ thuật nhận diện được. Thiếu thì dùng phương án dự phòng và cảnh báo `GEOMETRY_MISSING`.
2. Một project chỉ có một dòng plan cho mỗi stage.
3. Một người dùng, một process backend; lock trong bộ nhớ là đủ.
4. Mọi giá trị số kỹ thuật lấy từ playbook; nếu thiếu, pipeline dừng ở mức `partial`/`blocked` cho tới khi kỹ sư bổ sung.
5. Mỗi mạch nhánh dùng ống luồn riêng trừ đoạn gom vào máng.
6. Dây điều khiển (công tắc ↔ đèn) được tính chung trong chuỗi đi tuyến của mạch chiếu sáng.

### 18.2 Câu hỏi còn mở (cần kỹ sư điện)

| # | Câu hỏi | Ảnh hưởng |
|---|---|---|
| Q1 | Xác nhận bộ tiêu chuẩn §13.0 và mọi giá trị đề xuất trong §14.4 | Toàn bộ engine Phase 2–3 |
| Q2 | Hệ nối đất mặc định cho nhà phố (TT hay TN-C-S) và dữ liệu ngắn mạch tại điểm đấu nối điện lực cung cấp | §13.4 |
| Q3 | Hệ số đồng thời tủ tầng/tủ tổng và nhóm RCD | §13.1, §13.5 |
| Q4 | Quy tắc phân mạch chi tiết (số điểm tối đa, công suất tối đa, nhóm được trộn) | `quy_tac_phan_mach` |
| Q5 | Quy tắc RCD theo phòng/nhóm tải (30 mA cho ổ cắm, khu ướt; loại A cho tải điện tử) | `quy_tac_bao_ve_dong_ro` |
| Q6 | Ưu tiên đi dây: trần → tường, có dùng đi sàn không | `quy_tac_tuyen_day` |
| Q7 | Nguồn dữ liệu bảng Iz, hệ số nhiệt độ, nhóm mạch (văn bản tiêu chuẩn có bản quyền) | §14.5 |
| Q8 | Catalog thực tế (hãng, mã sản phẩm) cho cáp, CB, tủ, ống, máng | §14.5–14.6, BOQ |
