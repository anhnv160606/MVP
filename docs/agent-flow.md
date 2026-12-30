# Luồng thiết kế không khóa phase và lõi agent trong Workbench

> **Trạng thái:** người dùng duyệt ngày 2026-12-26, gồm cả phụ lục và ba đề xuất ở §13. Đang làm Phần B theo §12.
> **Nguồn yêu cầu:** `docs/agent-flow-build-prompt.md`. Các quyết định ở §2 của file đó là đầu vào, không bàn lại ở đây.
> Chỗ ghi **(tự quyết)** là lựa chọn thiết kế của coding Agent; người dùng có thể đổi khi duyệt. Câu cần người dùng trả lời ở §13.

## 1. Tóm tắt

1. **Phase sau đọc bản nháp hiện tại của phase trước**, không đợi duyệt. Mỗi bản nháp vẫn ghim đúng version nguồn nó đã đọc (`source_refs.upstream`, đã có sẵn).
2. **"Cần cập nhật" suy ra từ version ghim**: phase nào ghim version cũ hơn bản hiện tại của phase trước thì cần cập nhật. Không có cờ riêng để quên bật hay tắt.
3. **Tính lại theo đợt, theo từng thực thể**, đi xuôi devices → panels → routing → sizing. Kiểm tra vẫn chạy trên toàn hệ thống.
4. **Routing: giữ tuyến cũ, chỉ đi lại mạch bị ảnh hưởng**, trên đồ thị dựng lại có giữ đường lưới của tuyến cũ. Phần chậm thật sự là đọc lại IFC (123 s trên IFC lớn), không phải đồ thị (0,4 s).
5. **Duyệt cuối là một RPC mới**, chốt bốn version khớp nhau trong một transaction, rồi mới ghi IFC và mở xuất hồ sơ.
6. **Tính thử dùng đúng đường tính lại** nhưng ghi vào kho tạm trong RAM. Đề xuất chỉ chứa thao tác do engine tìm ra.
7. **Lõi agent là package `agent_core/`**, gọi cùng `HostTools` với MCP, không nhận được đối tượng có quyền duyệt hay xuất.

## 2. Trạng thái và chuyển trạng thái

### 2.1 Trạng thái của phase

Giữ nguyên các giá trị trong `stage_states.status` để không phải đổi dữ liệu cũ; đổi ý nghĩa và nhãn **(tự quyết)**.

| Giá trị DB | Nhãn mới | Ý nghĩa |
|---|---|---|
| `not_started` | Chưa làm | Chưa có bản nháp |
| `running` | Đang chạy | Engine của phase đang chạy |
| `in_review` | Có bản nháp | Có bản nháp, sửa được, phase sau đọc được |
| `stale` | Cần cập nhật | Bản nháp ghim nguồn cũ. **Vẫn xem và sửa được** |
| `applying` | Đang ghi IFC | Chỉ có sau duyệt cuối |
| `approved` | Đã duyệt cuối | Bản nháp hiện tại chính là bản trong bộ đã duyệt |
| `failed` | Lỗi khi chạy | Bản nháp trước đó vẫn dùng được |

Thêm hai dữ liệu:

- `stage_states.agreed_version`: version kỹ sư đồng ý đi tiếp. Chỉ để hiển thị, **không điều kiện nào đọc nó để chặn việc gì**.
- `project_state.current_stage`: phase đang làm. Dùng để biết agent được tự chỉnh ở đâu (§5.3).

### 2.2 Ba khái niệm

| Khái niệm | Ai làm | Tác dụng |
|---|---|---|
| **Đồng ý, đi tiếp** | Lời kỹ sư trong chat: gõ, hoặc bấm nút trả lời do agent đưa ra (§6.12) | Ghi `agreed_version`, tính lại phần "cần cập nhật", chuyển `current_stage`, chạy phase sau nếu chưa có bản nháp. Không khóa gì |
| **Cần cập nhật** | Hệ thống suy ra | Phase còn ghim version nguồn cũ. Số liệu vẫn hiện nhưng có nhãn; chặn duyệt cuối |
| **Duyệt cuối** | **Chỉ nút của kỹ sư** | Chốt bộ bốn version, ghi IFC, mở xuất hồ sơ. Lời "đồng ý" trong chat không bao giờ là duyệt cuối |

### 2.3 Bảng chuyển trạng thái

"Có nháp" gồm `in_review`, `stale`, `approved`, `failed` có bản nháp.

| Hành động | Ai | Điều kiện | Kết quả |
|---|---|---|---|
| Chạy phase | Kỹ sư, agent | Phase trước có nháp; đủ đầu vào bắt buộc (§2.4); phase không `running` | `running` → `in_review` |
| Chạy lại phase đã có nháp | Kỹ sư; agent khi kỹ sư yêu cầu | Như trên | Version mới; giữ mọi trường khóa |
| Sửa bản nháp | Kỹ sư, agent (§5.3) | Có nháp, không `running`/`applying`; `expected_version` đúng | Version mới `in_review`; các phase sau thành `stale` |
| Tính lại | Kỹ sư, agent, hoặc tự động khi đi tiếp | Có phase `stale` | Từng phase `stale` → `in_review` |
| Đồng ý, đi tiếp | Kỹ sư (nút hoặc chat) | Phase hiện tại có nháp | §2.2. Còn lỗi vẫn đi được |
| Duyệt cuối | Kỹ sư (nút) | §3.4 | Bốn phase `applying` → `approved` |
| Xuất hồ sơ | Kỹ sư (nút) | Có bộ đã duyệt và ghi IFC xong | Artifact xuất từ **bộ đã duyệt**, không từ bản nháp |
| Sửa sau duyệt cuối | Kỹ sư, agent | Như "Sửa bản nháp" | Nháp mới; bộ đã duyệt và file của nó giữ nguyên |

Bỏ: điều kiện `upstream_approved`, thao tác `reopen`, duyệt từng phase, tự chạy sizing khi duyệt routing, `_auto_reconcile`.

### 2.4 Khi nào phase sau không chạy nổi

| Phase | Bắt buộc có | Thiếu thì |
|---|---|---|
| devices | Bảng hỏi đã nộp | Agent gửi thẻ bảng hỏi |
| panels | Nháp devices, tủ tổng | Agent nhờ kỹ sư đặt tủ tổng trên mặt bằng |
| routing | Nháp panels, mọi tủ có vị trí; có trục nếu nhà cần đi qua tầng | Agent hỏi kỹ sư vị trí tủ hoặc trục |
| sizing | Nháp routing | Tuyến `NO_ROUTE` không chặn: mạch đó báo lỗi, mạch khác vẫn tính |
| mọi phase | Đủ dữ liệu playbook | `PLAYBOOK_MISSING_DATA`, nêu rõ tham số thiếu |

Lỗi khác không chặn đi tiếp; chúng nằm trong danh sách lỗi và chặn duyệt cuối.

## 3. Version

### 3.1 Phase sau đọc version nào

Đọc `draft_version` hiện tại của mọi phase trước, **một lần ở đầu lượt**, rồi ghim vào `source_refs.upstream`. Mọi bước trong lượt dùng bộ đã ghim. `approved_rows()` (routing, sizing) và `approved_devices()` (panels) đổi thành `current_rows()`; `pinned_rows()` giữ nguyên.

### 3.2 Quy tắc khớp

Một bộ (devices, panels, routing, sizing) **khớp** khi:

- mỗi phase ghim đúng version hiện tại của các phase nó đọc: panels ghim devices; routing ghim devices và panels; sizing ghim panels và routing;
- cả bốn cùng `model_revision`, `questionnaire_revision`, `playbook_revision`.

Sửa phase trước mà nội dung phase sau không đổi (ví dụ đổi tên thiết bị) thì lượt tính lại vẫn lưu version mới với **cùng nội dung, chỉ đổi phần ghim**. Tốn một dòng dữ liệu, đổi lại quy tắc khớp chỉ là so sánh số version, kiểm được ngay trong RPC **(tự quyết)**.

### 3.3 Kỹ sư và agent sửa cùng lúc

- Mọi lần ghi có `expected_version`. RPC giữ `runtime_lock` theo project nên an toàn cả khi Workbench và MCP là hai tiến trình.
- **Kỹ sư không bao giờ phải chờ agent.** Agent thua thì nhận `VERSION_CONFLICT`, đọc lại rồi quyết định có còn cần sửa không.
- Đang tính lại mà nguồn đổi: lượt lưu thấy bộ ghim không còn hiện tại thì bỏ kết quả và tính lại từ version mới, tối đa hai lần; sau đó để nguyên "cần cập nhật" và báo.
- Cả lượt tính lại lưu một lần bằng `design_save_batch`: hoặc mọi phase cùng có version mới, hoặc không phase nào. Một phase lỗi thì lưu các phase trước nó, phase lỗi và các phase sau vẫn là "cần cập nhật".
- Phase đang `running` thì không sửa được chính nó, các phase khác vẫn sửa được.
- Đầu mỗi lượt chat, agent nhận danh sách thay đổi kỹ sư đã làm từ lượt trước (§5.2).

### 3.4 Duyệt cuối

RPC mới `design_finalize(project_id, bundle, reviewer, request_id, acknowledged)`, với `bundle` là `(plan_id, version, payload_hash)` của bốn phase mà kỹ sư đang nhìn thấy. Trong một transaction, dưới `runtime_lock`:

1. Mỗi phần tử là bản nháp mới nhất, đúng hash. Sai → `VERSION_CONFLICT`.
2. Bộ khớp theo §3.2. Sai → `STALE_SOURCE`, kèm phase cần cập nhật.
3. `validation.valid = true` ở cả bốn. Sai → `INVALID_TRANSITION` (`reason=validation_invalid`, mã đang dùng) kèm số lỗi từng phase.
4. Không có phase `running` hay lượt tính lại đang chạy.
5. Ghi một dòng `design_approvals` (bốn version, người duyệt, thời điểm, trạng thái `applying`). `approved_version` chỉ đặt khi IFC đã ghi xong, nên "đã duyệt" luôn là bộ có đủ file.

Sau đó ứng dụng ghi IFC theo thứ tự devices → panels → sizing, vì `SizingApplier` cần layer của devices. Xong thì gọi `design_finalize_done`. Đứt giữa chừng (mất mạng, tiến trình chết): giữ `applying`, bấm lại với cùng bộ thì chạy tiếp và cho cùng kết quả (GlobalId tất định). Lỗi chắc chắn lặp lại (tủ thiếu vị trí, IFC không hợp lệ): đóng lượt duyệt thành `failed`, trả bốn phase về bản nháp để sửa; bộ đã duyệt trước đó giữ nguyên. Xuất hồ sơ đọc `design_approvals` mới nhất đã ghi xong.

Cảnh báo không chặn duyệt. Hộp thoại liệt kê cảnh báo và bắt tick xác nhận cho `RISER_UNCONFIRMED` và `PLAYBOOK_UNVERIFIED` **(tự quyết)**; server cũng kiểm (`warnings_not_acknowledged`) và lưu mã đã xác nhận.

**Đã làm (M38).** `POST /projects/{id}/finalize` → `Orchestrator.finalize()` → `ApprovalStore`. Hồ sơ xuất chỉ thành "cần cập nhật" khi có bộ duyệt mới, không phải khi bản nháp đổi. Ba RPC cũ (duyệt, ghi nhận, mở lại từng stage) bị rút quyền gọi. Chấp nhận đề xuất kiểu cũ chỉ ghi nhận và chuyển ý kiến cho lượt chạy sau.

## 4. Phụ thuộc và tính lại

### 4.1 Đồ thị phụ thuộc

Dùng bảng fingerprint ở `docs/architecture.md` §5.3, gồm hai điểm mới: fingerprint feeder tính **mọi mạch phía dưới tới tủ tổng** (M35), và fingerprint tuyến không dùng `routing_graph_revision` toàn nhà nữa mà dùng phần đầu vào của riêng tuyến đó (M36).

```mermaid
flowchart LR
    D[Thiết bị: vị trí] --> RT[Tuyến của mạch]
    P[Thiết bị: công suất, thêm, xóa] --> C[Mạch]
    C --> F[Feeder phía trên tới tủ tổng]
    C --> RT
    T[Tủ, trục đứng: vị trí] --> RT2[Mọi tuyến qua đó]
    RT --> S[Cáp, CB của mạch]
    RT2 --> S
    F --> SF[Cáp, CB feeder]
    RT --> M[Gom ống/máng toàn nhà]
    RT2 --> M
    M --> K[Kiểm tra toàn hệ thống]
    S --> K
    SF --> K
```

### 4.2 Phạm vi

| Thay đổi | panels | routing | sizing |
|---|---|---|---|
| Dời thiết bị trong mạch | Chỉ ghim lại | Mạch đó | Mạch đó |
| Đổi công suất | Mạch, feeder phía trên | Giữ tuyến | Mạch, feeder phía trên |
| Thêm, xóa thiết bị | Mạch, feeder phía trên | Mạch đó | Mạch, feeder phía trên |
| Chuyển sang mạch khác | Hai mạch, feeder liên quan | Hai mạch | Hai mạch, feeder liên quan |
| Dời tủ | Tủ đó | Mọi tuyến vào, ra tủ | Các tuyến đó |
| Dời trục đứng | — | Mọi tuyến qua trục | Các tuyến đó |
| Đổi tên, ghi chú | Ghim lại | Ghim lại | Ghim lại |

**Kiểm tra luôn chạy toàn hệ thống:** sụt áp cộng dồn, ngắn mạch, tải và số module tủ, lấp đầy ống/máng.

**Mạch không bị ảnh hưởng** giữ nguyên cáp và CB nếu vẫn đạt. Có một ngoại lệ thật: gom lại máng có thể đổi số mạch đi chung, tức đổi hệ số nhóm, làm mạch khác không còn đạt. Khi đó mạch đó được tính lại và báo riêng là "đổi do đi chung máng", không đổi âm thầm.

**Trường khóa** được giữ. Kết quả vi phạm thì phát `LOCK_CONFLICT` mức lỗi, nêu trường nào và vì sao; hệ thống không tự mở khóa.

### 4.3 Khi nào tính lại

Ba lúc: agent kết thúc một loạt sửa; kỹ sư bấm "Đồng ý, đi tiếp"; kỹ sư bấm "Cập nhật". Không tự tính sau từng cú kéo thả. Kết quả là một `ChangeSet` (§5.2).

### 4.4 Routing: số đo

Máy đo: Ryzen 7 5700U, RAM 6,1 GB. Mỗi nhà dời một ổ cắm ±0,35 m, 16 lần. Kho giả, giá trị playbook của test. Số là trung vị, tính bằng giây.

| | Nhà mẫu IFC4 | DXF, 2 tủ | DXF, 1 tủ | IFC Revit lớn (56 MB), 2 tủ |
|---|---|---|---|---|
| Thiết bị / mạch | 40 / 7 | 79 / 13 | – / 13 | 76 / 13 |
| Nút / cạnh đồ thị | 1966 / 3716 | 3824 / 6987 | 3818 / 6978 | 3904 / 7162 |
| **Đọc hình học IFC, lần đầu** | 2,4 | 0,5 | 0,51 | **123,2** |
| Đọc lại khi reader còn nóng | 0,11 | 0,04 | 0,05 | 0,12 |
| Dựng lại đồ thị | 0,135 | 0,419 | 0,423 | 0,438 |
| Đi lại mọi mạch, gom máng | 0,272 | 0,602 | 1,037 | 0,637 |
| Đi lại một mạch | 0,046 | 0,036 | 0,046 | 0,038 |
| Gom máng toàn nhà | 0,007 | 0,022 | 0,025 | 0,020 |
| Kiểm tra mọi tuyến | 0,001 | 0,022 | 0,024 | 0,021 |
| Sizing đầy đủ / một mạch | 0,018 / 0,018 | 0,079 / 0,055 | 0,076 / 0,074 | 0,059 / 0,047 |
| Số lần có mạch **khác** bị đổi tuyến khi đi lại tất cả | 5/16 | 6/16 | 4/16 | 11/16 |
| Số lần tuyến cũ không còn nằm trên đồ thị mới | 14/16 | 14/16 | 12/16 | 16/16 |
| Như trên, khi giữ đường lưới cũ | 0 | 0 | 0 | 0 |

Mạch khác bị đổi tuyến luôn có **cùng chiều dài** (lệch 0 m): engine chỉ chọn một đường tương đương khác. Kỹ sư vẫn thấy tuyến nhảy chỗ mà không có lý do.

**Nút thắt là đọc IFC.** `RoutingBackend._model` (`workflow/runtime_routing.py`) có khóa cache gồm hash của devices và panels, nên dời một ổ cắm là mở lại IFC: 123 s, dù kiến trúc không đổi. Phase panels cũng đọc hình học riêng (chạy panels lần đầu mất 82 s, routing 130 s trên cùng file).

### 4.5 Ba cách làm

| | A. Đi lại tất cả | **B. Giữ tuyến, dựng lại đồ thị (đề xuất)** | C. Vá đồ thị tại chỗ |
|---|---|---|---|
| Cách làm | Dựng đồ thị, đi lại mọi mạch | Dựng đồ thị có thêm đường lưới của tuyến giữ lại; chỉ đi mạch bị ảnh hưởng | Sao chép đồ thị cũ, gỡ và gắn nút của thiết bị vừa dời |
| Nhà mẫu / DXF 2 tủ / DXF 1 tủ / IFC lớn | 0,41 / 1,02 / 1,46 / 1,08 s | 0,19 / 0,50 / 0,52 / 0,52 s | ≥ 0,07 / 0,12 / 0,13 / 0,11 s |
| Mạch khác giữ nguyên | **Không** | Có | Có |
| Cùng đầu vào cho cùng kết quả | Có | Có: đường lưới giữ lại lấy từ bản nháp nguồn, vào hash đồ thị | Khó: đồ thị phụ thuộc lịch sử sửa |
| Rủi ro | Trái yêu cầu | Thấp | Cao, sửa sâu `graph.py` |

Thời gian là tổng các bước đã đo riêng, giả định hình học IFC đã có trong cache; không gồm đọc/ghi Supabase. Số của C là cận dưới, chưa tính bước vá vì chưa viết. Với B, việc tuyến cũ nằm trọn trên đồ thị đã được thử, còn thời gian dựng khi thêm đường lưới chưa đo riêng.

**Chọn B.** C chỉ nhanh hơn khoảng 0,1–0,4 s, không đáng với rủi ro. Việc phải làm:

1. **Tách cache kiến trúc** theo (`model_revision`, `playbook_revision`), dùng chung cho panels và routing; thiết bị và tủ gắn vào sau. Đây là phần lợi nhất: 123 s → khoảng 0,1 s khi còn nóng.
2. Lưu hình học đã đọc thành file trong `workspace_dir` (xóa được, tạo lại được) để khởi động lại không mất hai phút; làm nóng nền khi mở project.
3. `build_routing_graph()` nhận thêm tọa độ lưới của các tuyến giữ lại. Chỉ lấy từ bản nháp nguồn, nên đường lưới không tích tụ qua nhiều lần sửa.
4. Mỗi tuyến giữ lại được kiểm có nằm trọn trên đồ thị mới và còn hợp lệ. Không đạt thì chuyển sang "bị ảnh hưởng" và báo.
5. Gom máng và kiểm tra cho cả nhà.

"Chạy lại toàn bộ" vẫn có cho kỹ sư, và đi theo cách A.

**Đã làm bước 1 và 2 (M34).** `CachedReader` (`ifc_engine/cached_reader.py`) và `ArchitectureCache` (`workflow/architecture_cache.py`). Đo trên IFC lớn, gồm cả hình học cho panels và routing: lần đầu 125 s, đọc lại trong RAM dưới 0,01 s, đọc từ file sau khi khởi động lại 0,02 s; file cache 78 KB; kết quả trùng hoàn toàn với đọc thẳng IFC. Làm nóng nền chạy ở **tiến trình con**, vì ifcopenshell giữ GIL: đọc trong một luồng của Workbench làm đứng mọi yêu cầu khác, có lúc 17 s. Mở mặt bằng của project là lúc bắt đầu làm nóng; chỉ áp dụng với IFC từ 10 MB.

**Đã làm bước 3–5 (M36).** `engines/routing/partial.py`. Đo cả lượt đi lại và kiểm tra (gồm tìm ứng viên trục, dựng đồ thị, đi tuyến, gom máng, kiểm tra), hình học đã có trong cache, chưa gồm Supabase; trung vị, giây:

| | Nhà mẫu IFC4 | DXF, 2 tủ | DXF, 1 tủ | IFC Revit lớn, 2 tủ |
|---|---|---|---|---|
| Chạy toàn bộ (1 lần) | 0,42 | 1,61 | 1,97 | 1,60 |
| Dời ổ cắm (16 lần) | 0,25 | 0,72 | 0,65 | 0,63 |
| Dời tủ ±0,35 m | 0,26 | 0,81 | 1,49 | 0,75 |
| Dời trục (6 lần) | không có trục | 0,59 | 1,20 | 0,57 |
| Tuyến không liên quan bị đổi | 0 | 0 | 0 | 0 |

Có lần dời làm mất tuyến vì thiết bị hoặc tủ rơi vào chỗ bị chặn. Trên nhà mẫu, DXF 2 tủ (dời ổ cắm và tủ) và IFC lớn (dời tủ), chạy toàn bộ cũng mất đúng các tuyến đó. Thiết bị phải đi vòng trong tường ưu tiên chỗ vòng cũ; thiếu quy tắc này thì trên IFC lớn có một tuyến không liên quan bị đổi ở 12/16 lần dời.

**Giới hạn của số đo ở §4.4:** chỉ thử dời một ổ cắm. Trên IFC lớn, phép đo feeder chạy riêng có 1 trong 2 feeder không có tuyến, trong khi lượt chạy thật của phase routing không có lỗi; chưa tìm nguyên nhân, và không số nào ở bảng trên dùng tới nó.

## 5. Contract

Đặt trong `contracts/changes.py` và `contracts/proposals.py`. Phác thảo, tên trường có thể chỉnh khi code.

### 5.1 Tính thử

```python
class StageOperations(Contract):  # đầu vào là list các mục này
    stage: Stage
    operations: list[DraftOperation]


class Metric(Contract):
    key: Literal["cable_length_m", "voltage_drop_pct", "error_count", "warning_count", ...]
    entity_id: str | None  # None = toàn hệ thống
    before: float | None
    after: float | None


class DryRunResult(Contract):
    base: dict[Stage, int]
    feasible: bool  # thao tác hợp lệ và không sinh lỗi mới
    metrics: list[Metric]
    changes: list[DesignChange]
    new_issues: list[Issue]
    resolved_issues: list[Issue]
    result_hash: str | None  # None khi thao tác bị từ chối
```

Tính thử gọi **đúng hàm tính lại của §4**, với kho revision tạm trong RAM (đọc từ Supabase, ghi vào RAM). Không có bản tính riêng nên số trên thẻ là số sẽ có sau khi áp dụng. `routing_place_riser(dry_run)` là tiền lệ đã có.

**Đã làm (M41):** `DryRunner` (`workflow/dry_run.py`): `dry_run()` không ghi gì; `apply(expected_hash=...)` tính lại rồi chỉ lưu khi ra đúng `result_hash` đã hiện, sửa và tính lại chung một đợt thay đổi. Dùng playbook đã ghim trong bản nháp. Còn stage "cần cập nhật" hoặc đang chạy thì từ chối. Thao tác bị luật hoặc khóa chặn thì `feasible=False`; lỗi chương trình thì vẫn là lỗi.

### 5.2 Danh sách thay đổi

```python
class EntityChange(Contract):
    stage: Stage
    entity_type: str
    entity_id: str
    label: str  # tên kỹ sư đọc được
    kind: Literal["added", "removed", "modified", "kept_locked"]
    fields: list[FieldChange]  # {path, before, after}
    cause: Literal["direct", "dependency", "shared_containment"]
    reason: str


class ChangeSet(Contract):
    change_set_id: str
    actor: Literal["engineer", "agent", "system"]
    basis: Literal["own_initiative", "engineer_request", "proposal", "recompute"]
    request_message_id: str | None  # bắt buộc khi agent ghi basis="engineer_request"
    versions: dict[Stage, tuple[int | None, int]]  # từ version → tới version
    changes: list[EntityChange]
    undo_of: str | None
```

- Bảng `design_change_sets` chỉ thêm, không sửa, không xóa. RPC `design_save_batch` lưu mọi phase bị sửa và dòng thay đổi trong một transaction.
- **Hoàn tác** tạo version mới. Thực thể nào vẫn còn đúng giá trị sau của đợt đó thì trả về giá trị trước; thực thể đã bị sửa tiếp thì giữ và báo. Áp dụng cho cả sửa của agent (nút Undo/Redo cũ của `draft_history` vẫn chỉ đi theo sửa của kỹ sư).

**Đã làm (M37).** Tên trong code: `DesignChangeSet`, `DesignChange`, `ValueChange` ở `contracts/changes.py`, vì `ChangeSet` và `EntityChange` đã dùng cho việc khác.

- **Đường ghi.** Engine và editor ghi vào lớp revision tạm trong RAM (`database/revision_overlay.py`), rồi `ChangeRecorder` (`workflow/changes.py`) lưu cả đợt. Mọi lần sửa của kỹ sư và agent đều có danh sách thay đổi, kể cả trong phiên MCP. SLD vẽ sau khi đợt đã lưu. M41 dùng lại lớp này để tính thử.
- **Danh sách** (`workflow/change_list.py`) nêu trường kỹ sư đọc được, kèm tải và dòng của mạch, feeder. Ống/máng gom lại cho cả nhà nên id sinh lại; chỉ nêu cái đổi loại hoặc đổi cỡ.
- **Tính lại** (`workflow/recompute.py`, `POST /projects/{id}/recompute`) chạy ngoài khóa project nên kỹ sư vẫn sửa được. Lúc lưu, RPC so bốn version, model và bảng hỏi với lúc bắt đầu.
- **Hoàn tác** (`POST /projects/{id}/changes/{change_set_id}/undo`): bản nháp chưa đổi thì trả nguyên nội dung cũ, kể cả khóa. Trước đó bộ bản nháp đang khớp thì các phase sau được tính lại trong cùng transaction; đang "cần cập nhật" thì để kỹ sư tự bấm. Không hoàn tác được riêng một lượt tính lại; phải hoàn tác lần sửa gây ra nó.
- **Đồng ý, đi tiếp** ghi mốc xong thì tính lại và chạy phase kế ở nền. Thiếu đầu vào (chưa đặt tủ tổng) thì dừng, không tính là lỗi.
- **Chưa ghi danh sách:** lượt chạy engine cả phase (`/run`, `/reconcile`) vẫn lưu thẳng; so hai version để biết đã đổi gì.
- Phase devices "cần cập nhật" vì bảng hỏi hay playbook đổi thì phải chạy lại devices trước; nút "Cập nhật" báo rõ việc này.

### 5.3 Quyền sửa và khóa

| Tình huống | Được sửa? | Khóa |
|---|---|---|
| Agent tự chỉnh, phase hiện tại | Có | Không |
| Agent tự chỉnh qua MCP, phase trước | Không: `PROPOSAL_REQUIRED` | – |
| Agent Workbench sửa phase trước, tự ý hay được nhờ trong chat | Không lưu: hiện thẻ, kỹ sư bấm Đồng ý mới sửa | Như đồng ý đề xuất |
| Kỹ sư yêu cầu agent sửa phase hiện tại; qua MCP thì mọi phase | Có | Khóa, ghi là khóa của kỹ sư |
| Kỹ sư đồng ý đề xuất | Có | Khóa các trường đề xuất đổi **(tự quyết:** đồng ý cũng là quyết định của kỹ sư) |
| Trường kỹ sư đã khóa | Không: `LOCK_CONFLICT` | Giữ |

Trong lõi agent, "kỹ sư yêu cầu" phải kèm mã tin nhắn của kỹ sư **trong lượt hiện tại**; mã do lõi cấp, không lấy từ nội dung. Chữ trong IFC vì thế không giả làm yêu cầu được. Model vẫn có thể hiểu sai lời kỹ sư, nên danh sách thay đổi hiện câu gốc và có nút hoàn tác.

**Thẻ cho mọi lần sửa phase trước** (người dùng yêu cầu 2026-12-29). `HostTools(earlier_edits_as_cards=True)`, chỉ bật trong `api/agent.py`. `*_modify_draft` gọi `ProposalService.propose_edit()`: tính thử, ghi `change_proposals` rồi hiện thẻ `pending`; bản nháp không đổi, kết quả có `saved=false`. Lời "đồng ý" trong chat không áp dụng thẻ.

- Thao tác bị từ chối hoặc sinh lỗi mới thì không có thẻ, model nhận lý do. Kỹ sư vẫn tự sửa được trên Workbench.
- Tóm tắt thẻ do code viết từ kết quả tính thử; lời giải thích là `reason` của các thao tác.
- `panel_place_main` và `routing_place_riser` lưu ở phase trước thì bị từ chối; dời tủ tổng đi qua form của tủ.
- Chưa có bản nháp tủ điện thì chưa tính thử được: giữ quy tắc cũ.

Qua MCP, server không thấy hội thoại nên **không kiểm được** lời khai này; chỉ ghi lại câu host trích.

`agent_locked_fields` cũ giữ nguyên ý nghĩa, không tạo mới, trừ hai chỗ ở dưới.

**Đã làm (M40).** `EditRequest` (`contracts/changes.py`) mang `basis`, `request_quote`, `request_message_id`. `Orchestrator.check_agent_scope()` chặn sửa tự ý ở phase trước. Trong lúc tính, chỗ agent sửa vẫn khóa tạm để engine giữ; `settle_agent_locks()` (`workflow/agent_locks.py`) chốt lại một chỗ lúc lưu.

- **Hai ngoại lệ vẫn vào `agent_locked_fields` (tự quyết):** trục đứng agent chọn (engine phải giữ, còn `RISER_UNCONFIRMED` chỉ kỹ sư xác nhận được, kể cả khi kỹ sư nhờ trong chat) và tên agent tự đặt (engine đặt lại tên ở mọi lần lưu).
- **Hệ quả:** sửa theo yêu cầu xong là khóa của kỹ sư, nên lời nhờ tiếp theo trên đúng trường đó nhận `LOCK_CONFLICT` tới khi kỹ sư mở khóa hoặc hoàn tác trên Workbench.
- **Tủ tổng:** `panel_place_main` chỉ lưu khi có `request_quote`; vị trí là khóa của kỹ sư.

### 5.4 Đề xuất

```python
class ProposalCandidate(Contract):  # do engine sinh
    problem: Issue  # vì sao cần đổi, kèm số đo và ngưỡng playbook
    target_stage: Stage
    operations: list[StageOperations]
    dry_run: DryRunResult
    benefit: float  # để xếp hạng
    summary: str  # thay đổi gì, do code viết
    situation_hash: str  # để không hỏi lại
    markers: list[PlanMarker]  # vị trí cũ, mới trên mặt bằng


class Proposal(ProposalCandidate):
    proposal_id: str
    explanation: str | None  # phần duy nhất do LLM viết
    status: Literal["found", "pending", "accepted", "kept", "replaced", "outdated"]
```

**Luồng:** engine quét vấn đề → tìm vị trí hoặc phương án hợp lệ → tính thử → bỏ phương án không khả thi và cải thiện dưới ngưỡng → xếp hạng. Agent chọn `proposal_id` và viết giải thích. Không tool nào của agent nhận tọa độ trong đề xuất do engine tìm; thẻ sửa phase trước (§5.3) thì mang đúng thao tác agent gửi.

| Nút | Xử lý |
|---|---|
| `Đồng ý` | `base` còn đúng → áp dụng và tính lại. Đã đổi → tính thử lại; kết quả khác thì hiện thẻ mới và hỏi lại |
| `Giữ nguyên` | Lưu `situation_hash`. Chỉ hỏi lại khi hash đổi (thực thể liên quan, vấn đề, hoặc mức lệch làm tròn) |
| `Chọn vị trí khác` | Kỹ sư bấm trên mặt bằng, hệ thống tính thử điểm đó và hiện lại thẻ |

Vấn đề engine phát hiện: tuyến dài hoặc vòng bất thường, `NO_ROUTE`, sụt áp gần giới hạn, mạch quá tải (tách mạch), tủ tầng lệch tâm tải (dời tủ).

`change_proposals` cũ chỉ có lời văn. Migration thêm cột cho dữ liệu trên; dòng cũ đang chờ chuyển thành ghi chú chỉ đọc.

**Đã làm (M42), phần tự quyết:**

- `engines/proposals/problems.py` tìm vấn đề, `plans.py` sinh phương án, `workflow/proposals.py` (`ProposalService`) tính thử và quyết định. Tìm xong ghi trạng thái `found`; hiện thẻ mới thành `pending`. Lần tìm sau bỏ các dòng `found` cũ.
- **Dời thiết bị** chỉ áp dụng cho ổ cắm chưa khóa vị trí: đèn, công tắc, máy có chỗ theo phòng, cửa, nội thất. Tối đa 8 hướng × 2 khoảng cách, thử theo ước lượng dây giảm.
- **Tách mạch** chuyển nửa xa tủ sang mạch mới cùng tủ. Công tắc đi cùng đèn, dàn nóng đi cùng dàn lạnh.
- **Dời tủ tầng** chỉ thử những chỗ trên tường đã có ổ cắm hoặc công tắc. Không bao giờ đề xuất dời tủ tổng.
- Tuyến vòng chỉ nêu khi phần dư từ `DE_XUAT_LOI_ICH_DAY_M` trở lên. Sụt áp phải giảm ít nhất `DE_XUAT_LOI_ICH_SUT_AP_PCT`; dây có thể dài thêm và số đó hiện trên thẻ.
- `NO_ROUTE` và quá tải chỉ đề xuất khi tính thử cho thấy đã hết lỗi.
- Mỗi vấn đề thử tối đa 3 phương án, mỗi lượt tối đa 15 (giới hạn thời gian chờ; nhà mẫu mất 23 giây).
- Đồng ý được đánh dấu trong cùng transaction với bản nháp (`design_save_batch` nhận `proposal_id`), nên bấm hai lần không áp dụng hai lần.
- Playbook thêm 5 tham số nên đổi phiên bản: project cũ báo "cần cập nhật" một lần.

**Tham số playbook** (migration `20261231000000_design_proposals.sql`, giá trị người dùng chọn ở §13):

| Mã đề xuất | Ý nghĩa |
|---|---|
| `DE_XUAT_TI_SO_VONG_TUYEN` | Chiều dài tuyến / khoảng cách vuông góc ngắn nhất, trên mức này là "đi vòng" |
| `DE_XUAT_SUT_AP_CANH_BAO_PCT` | Phần trăm của giới hạn sụt áp được coi là "gần giới hạn" |
| `DE_XUAT_BAN_KINH_DOI_M` | Khoảng dời thiết bị tối đa khi tìm vị trí mới |
| `DE_XUAT_LOI_ICH_DAY_M` | Mức giảm chiều dài dây tối thiểu để đáng đề xuất |
| `DE_XUAT_LOI_ICH_SUT_AP_PCT` | Mức giảm sụt áp tối thiểu để đáng đề xuất |

Số đề xuất tối đa mỗi đợt là cấu hình giao diện, không phải giá trị kỹ thuật điện; mặc định 5 **(tự quyết)**.

## 6. Lõi agent

### 6.1 Vị trí và quyền import

Package mới `agent_core/`. Không dùng lại tên `agent/` hay `llm/` vì `test_legacy_cleanup` đang kiểm hai tên đó đã bị xóa.

| Được import | Không được |
|---|---|
| `contracts/`, `config/`, `workflow.host_tools`, SDK `openai` | `workflow.orchestrator`, `engines/`, `ifc_engine/`, `database/`, `api/`, `mcp_server/`, `supabase`, `fastapi` |

```
agent_core/
  loop.py         vòng lặp một lượt
  context.py      ghép prompt: skill, trạng thái, thay đổi mới, lịch sử rút gọn
  tools.py        chọn tool theo phase từ HostTools
  budget.py       đếm và chặn token
  conversation.py giao diện lưu hội thoại (Protocol)
  trace.py        ghi vết, che bí mật
  providers/      base.py, openai_compatible.py, scripted.py (LLM giả)
```

`api/` khởi động lõi; `workflow/assembly.py` dựng kho hội thoại và truyền vào. Lõi chỉ nhận `HostTools`. Các hàm duyệt cuối, ghi IFC, xuất nằm ở `Orchestrator` mà lõi không được import, và `ToolRegistry.add()` vẫn từ chối tên đặc quyền.

### 6.2 Vòng lặp

1. Nhận tin nhắn (gõ hoặc bấm nút trả lời, §6.12), hoặc sự kiện như "kỹ sư đã nộp bảng hỏi".
2. Dựng ngữ cảnh: quy tắc chung, skill của phase, trạng thái, `ChangeSet` mới của kỹ sư, lịch sử rút gọn, tool của phase.
3. Kiểm trần token **trước khi gọi**: đã dùng + ước tính đầu vào + tối đa đầu ra.
4. Gọi model, phát chữ dần ra WebSocket.
5. Có tool call: kiểm tham số theo schema, chạy tuần tự trong luồng nền, trả kết quả gọn. Sai tham số trả lỗi có mã để model tự sửa.
6. Lặp tới khi không còn tool call hoặc chạm giới hạn số vòng. Cùng một lời gọi lỗi ba lần thì dừng và hỏi kỹ sư.
7. Cuối lượt: tính lại phần "cần cập nhật", gửi danh sách thay đổi và các đề xuất.

Tool chạy lâu (devices từng đo 265 s; lần này 138 s trên IFC lớn) phát tiến độ mỗi 15 s, chat không treo và không gọi model trong lúc chờ.

**Mỗi lượt chỉ gửi tool của phase:** schema cả 25 tool là 31.960 ký tự; riêng một phase chỉ 7.900–9.200 ký tự, cộng vài tool chung. Dữ liệu trả theo trang, ID kèm nhãn.

### 6.3 Provider

```python
class ChatProvider(Protocol):
    async def complete(self, request: ChatRequest) -> AsyncIterator[ChatEvent]: ...

    # ChatEvent: text_delta | tool_call | usage | finished
```

- **OpenAICompatible:** SDK `openai` với `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. Đổi sang vLLM chỉ đổi ba giá trị này. Cách tắt suy luận trên vLLM có thể khác Alibaba: **chưa kiểm**, phải thử khi có server.
- **Scripted:** đọc kịch bản gồm từng bước (chữ, tool call, usage, lỗi mạng) và điều kiện khớp với yêu cầu nhận được. Gọi ngoài kịch bản thì test lỗi. Mặc định khi chưa có khóa.
- Mọi test dùng LLM giả. Không test nào gọi mạng.

### 6.4 Lưu hội thoại

| Bảng | Nội dung |
|---|---|
| `agent_conversations` (mới) | project, trạng thái `idle/running/waiting/cancelled`, tóm tắt lịch sử, token đã dùng, trần |
| `agent_messages` (mới, chỉ thêm) | thứ tự, vai trò, nội dung, tool call, kết quả, thẻ hiển thị |
| `agent_runs`, `agent_steps` (có sẵn, hiện không code nào dùng) | Ghi vết từng lượt; thêm `conversation_id` |

`agent_turns` không đủ (chỉ hai vai trò, không có tool call), để nguyên.

- Mỗi project tối đa một lượt đang chạy, bảo đảm bằng ràng buộc DB và nhịp giữ chỗ có hạn.
- **Hủy:** ngừng gọi model ngay; lượt ghi DB đang chạy được chờ xong. Thay đổi đã lưu vẫn còn và hoàn tác được.
- **Khởi động lại:** lượt dở được đánh dấu `interrupted`, chat có nút "Tiếp tục". Lời gọi ghi mang `request_id` cố định theo tin nhắn và thứ tự, nên gọi lại không ghi hai lần.
- **Rút gọn lịch sử:** giữ nguyên vài lượt cuối; kết quả tool cũ thay bằng một dòng tóm tắt do code tạo. Tình trạng thiết kế luôn đọc lại từ DB, không tin vào lịch sử.

### 6.5 Token

- Trần mỗi hội thoại `AGENT_MAX_SESSION_TOKENS`, mặc định 500.000, tức khoảng một nửa hạn mức miễn phí; trần mỗi lượt `AGENT_MAX_TURN_TOKENS`, mặc định 120.000 (M52, người dùng duyệt 2026-12-27). Cảnh báo ở 80% trần hội thoại. Hội thoại tạo trước M52 giữ trần cũ.
- Chạm trần lượt: dừng với trạng thái `limit`, kỹ sư bấm Tiếp tục để đi tiếp. Lần gọi đầu của lượt không bị trần này chặn.
- Đếm theo `usage` do API trả, gồm cả token suy luận. Không có `usage` thì ước tính theo số ký tự và ghi là ước tính.
- Chạm trần: dừng gọn, nói đã làm tới đâu, kỹ sư quyết định nâng.
- Mặc định **tắt suy luận** (`enable_thinking=false`) vì Qwen3.8-27B bật sẵn và token suy luận tính vào hạn mức. Chưa đánh giá lại vì chưa gọi model thật.
- **Ước tính theo số ký tự (M48, chưa đo bằng model thật):** mỗi vòng gửi 10.000–13.000 token, gồm skill 12.000–16.000 ký tự và mô tả tool 13.000–17.000 ký tự. Trần cũ 200.000 vì vậy chỉ đủ khoảng 15–18 vòng.

### 6.6 Ghi vết và riêng tư

- Khóa API là `SecretStr`, không vào ngoại lệ, log hay vết. Vết đi qua `redact()` có sẵn; không lưu header.
- Không gửi tên project, địa chỉ, tên hay email người dùng cho model.
- Ảnh vào vết dưới dạng hash và kích thước, không lưu nội dung.

### 6.7 Ảnh

Ảnh mặt bằng do server vẽ từ dữ liệu, gửi trong tin nhắn vai `user` vì nội dung tin nhắn `tool` phải là chuỗi. Prompt ghi rõ ảnh chỉ để hiểu bố cục. Không tool nào nhận tọa độ "đọc từ ảnh"; tọa độ thêm hoặc dời thiết bị phải qua kiểm tra hình học của engine như hiện nay.

### 6.8 Đã làm (M44, M45) và chỗ khác thiết kế

- `agent_core/loop.py` (`AgentLoop.run`): tối đa 16 vòng một lượt, 8 lời gọi một vòng, 3 lần thử gọi model; cùng một lời gọi lỗi 3 lần thì dừng và hỏi. Cuối lượt, code nộp phiên model quên nộp rồi cập nhật giai đoạn cũ.
- `agent_core/tools.py` (`Toolbox`): model không thấy `project_id`. `request_quote` phải khớp một tin nhắn thật của kỹ sư; `stage_continue` cũng đòi câu trích. Tool của giai đoạn khác mở bằng `stage_tools_open`.
- `agent_core/conversation.py` (`AgentRunner`) + `database/conversation_store.py`: giữ chỗ 45 s, gia hạn mỗi 5 s; mất giữ chỗ thì lượt cũ không ghi được nữa.
- Khác §6.3: chưa có khóa thì **không có** provider, chat hiện cách cấu hình; LLM giả chỉ dùng trong test.
- Khác §6.4: không có trạng thái `waiting`, không lưu bản tóm tắt, không có `request_id` cho từng lời gọi. Lượt bị ngắt thì lời gọi không rõ kết quả được báo là không rõ; `expected_version` chặn ghi hai lần.
- `enable_thinking=false` gửi ở cấp cao nhất của yêu cầu theo tài liệu Alibaba. vLLM: **chưa kiểm**.
- Vết chỉ lưu số tin nhắn và tên tool của mỗi lần gọi, không lưu cả prompt.
- Không gửi `max_tokens` và không dừng lượt vì câu trả lời dài (người dùng quyết định 2026-12-28). Nếu chạm giới hạn của chính model (`finish_reason="length"`), phần chữ đã có được giữ làm câu trả lời; lời gọi tool dở dang vẫn không được chạy, model được báo chia nhỏ rồi gọi lại. Vết lưu lý do kết thúc của mỗi lần gọi.
- Ảnh (§6.7): vòng lặp và provider nhận được ảnh, nhưng giao diện **chưa gửi** ảnh nào. Ảnh phòng do model tự xem có từ M59, mặc định tắt.

### 6.9 Sửa lõi sau khi rà lại (M49–M55)

Người dùng duyệt 2026-12-27. Chỗ nào khác §6.2–6.8 thì mục này đúng.

**M49, ngữ cảnh.**

- Tình trạng (`situation()`) được đọc lại sau mỗi lời gọi ghi và sau `VERSION_CONFLICT`, không chỉ ở đầu lượt. Đổi giai đoạn giữa lượt thì tool và skill đổi theo.
- Prompt có skill của **mọi** giai đoạn đang mở tool (`system_prompt(*stages)`), kể cả giai đoạn mở bằng `stage_tools_open`.
- Kết quả của vòng vừa xong không bao giờ bị rút gọn. Kết quả quá dài bị bớt theo mục (`fit()` trong `agent_core/tools.py`), luôn là JSON hợp lệ, có `cut` và `page.next_offset` để đọc tiếp; lỗi được giữ trước cảnh báo.
- Lượt cũ hơn 15 lượt gần nhất chỉ còn lời kỹ sư, mỗi câu tối đa 200 ký tự, tổng 3.000. Chúng không trích làm `request_quote` được.
- Thay đổi của kỹ sư tính từ lúc **mở** lượt trước, nên việc sửa trong khi agent đang chạy không bị sót.

**M50, lời kỹ sư.**

- `request_quote` phải nằm trong tin nhắn kỹ sư **mở lượt hiện tại**; câu dưới ba từ phải là trọn tin nhắn. Trước đây 10 tin gần nhất đều được nhận. Bấm Tiếp tục thì vẫn dùng tin nhắn của lượt bị ngắt; lượt do nút bấm mở không có lời nào để trích.
- Trích mà bỏ chữ "đừng", "không", "chưa", "khoan", "chớ" ở ngay trước thì bị từ chối. Đây là cách bắt theo mặt chữ: code không hiểu nghĩa câu, nên danh sách thay đổi lưu **cả tin nhắn** (`request_quote`) và mã của nó (`request_message_id`) để kỹ sư đối chiếu.
- Một tin nhắn chỉ cho `stage_continue` **một lần** **(tự quyết)**. Muốn đi hết nhiều giai đoạn thì kỹ sư vẫn đồng ý từng giai đoạn.
- Mã tin nhắn do lõi đặt qua `engineer_message` (`workflow/host_tools.py`), không phải tham số tool. Host MCP không có mã này và vẫn không kiểm được, như §5.3.

**M51, lỗi.**

- Model trả lời xong mà còn việc cập nhật thì code nộp phiên, tính lại **trước** khi coi lượt là xong. Cập nhật hỏng, hoặc số lỗi một giai đoạn tăng, thì model được nhắc một lần để báo lại (chung với lời nhắc rà của §7). Hỏng mà model không sửa được thì code tự thêm câu "chưa được cập nhật" vào hội thoại.
- `429` là `LLM_RATE_LIMITED`: chờ theo `Retry-After`, không có thì 20 s rồi 40 s. Trên Alibaba, `Throttling.AllocationQuota` và `insufficient_quota` ở mã 429 thường là giới hạn token mỗi phút, không phải hết hạn mức. Hết hạn mức thật là 403 `AllocationQuota.FreeTierOnly` hoặc `Arrearage`. Nút Dừng có tác dụng khi đang chờ.
- Dòng trả lời đứt giữa chừng (lỗi `httpx`, hoặc không có `finish_reason`) là lỗi mạng: bỏ phần chữ dở, phát sự kiện `retrying`, gọi lại. `agent_core/providers/` vì vậy import `httpx`, thư viện mạng của SDK `openai`.
- Mất giữ chỗ (`Turn.lost` hoặc `AGENT_TURN_LOST`): không nộp phiên, không tính lại. Server tắt hoặc lỗi chương trình: chỉ nộp phiên.
- Vết ghi qua hàng đợi ở luồng nền, đúng thứ tự.

**M52, token.** Các ngưỡng dưới đây là **(tự quyết)**, chưa thử với model thật.

- Một kết quả tool tối đa 10.000 ký tự, một vòng tối đa 24.000 (lời gọi cuối vẫn còn ít nhất 3.000). Kết quả đã đọc được giữ trong 12.000 ký tự, mới nhất trước; đọc lại đúng nội dung cũ thì chỉ gửi bản mới nhất.
- Lõi agent rút gọn trước khi gửi model; kết quả cho host MCP không đổi: lỗi nêu đủ và đứng trước, cảnh báo cùng mã nêu 3 cái rồi đếm, bỏ mức `info`; tuyến cáp và sizing chỉ còn số chính, đọc với `entity_ids` thì có chi tiết; bỏ `meta` khi engine đặt và không khóa.
- Đọc cùng một thứ quá 3 lần mà bản nháp không đổi thì bị từ chối. 6 lời gọi liên tiếp đều lỗi thì dừng lượt.
- **Đo bằng LLM giả, IFC mẫu, token ước tính, so với trước M49:** lượt đọc sizing, tuyến rồi sizing: 98.158 → 72.003 (giảm 27%). Lượt mở cả bốn giai đoạn và đọc mọi bản nháp ba lần: 133.219 → 119.240 (giảm 10%). **Chưa đạt mục tiêu 30%.** Phần còn lại chủ yếu là skill và mô tả tool gửi mỗi vòng; cắt tiếp là bớt hướng dẫn, nên chờ đo bằng model thật.

**M53, chat báo khi có lỗi và khi agent đang sửa.** Code tự báo, không trông vào model. Phép so số lượng của M53 đã được M55 thay.

- Sự kiện `recomputed` phát **sau** khi so lỗi, có thêm `new_errors` (ví dụ "chọn cáp, CB có 2 lỗi mới", `null` khi không có) và `reviewing` (model sắp được gửi lỗi để sửa, hoặc được nhắc vì cập nhật hỏng). Có lỗi mới mà không có gì phải tính lại thì vẫn phát, với `result="current"`.
- Chat hiện một **dòng tạm** (`recomputeText()` trong `ui.js`): đã cập nhật, chưa cập nhật được, hoặc "Sau khi cập nhật: … Trợ lý đang xem lại." Dòng này hết khi lượt kết thúc; việc tính lại vẫn còn dòng "Tính lại …" trong danh sách thay đổi.
- Kỹ sư bấm Dừng: vẫn chỉ nộp phiên, không tính lại, không kiểm lại lỗi. Lỗi mới đã thấy ở lần kiểm trước đó trong lượt thì câu báo dừng có nêu.
- `RULES` yêu cầu model viết một câu nêu lỗi và cách sửa trong cùng lần trả lời có lời gọi tool. Chưa thử với model thật.

**M54, không tự sang phase mới.**

- `Toolbox._check_stage()` từ chối `stage_start` khi phase được gọi đứng sau `current_stage` (đọc từ `HostTools.overview()` ngay lúc gọi). Sang phase mới chỉ bằng `stage_continue` có lời kỹ sư, kể cả lời gửi bằng nút trả lời (§6.12). Phase đó đang có phiên mở thì vẫn nhận lại được.
- Phase bằng hoặc trước `current_stage` không đổi: chạy lại, chạy tủ điện sau khi đặt tủ tổng, chạy thiết bị sau khi nộp bảng hỏi.
- Chỉ chặn ở lõi agent. Host MCP vẫn tự gọi được `stage_start` cho phase sau; skill chung dặn không làm vậy.
- Panels chỉ có tủ tổng cũng là một bản nháp, nên tính lại sẽ dựng luôn cả phương án tủ điện. Người dùng chốt 2026-12-27: khi `current_stage` còn là devices thì lõi agent từ chối `design_recompute` và bỏ qua bước cập nhật cuối lượt (`Toolbox._first_panels_run()`); tủ điện được dựng khi kỹ sư đồng ý đi tiếp. Nút Cập nhật và MCP không đổi.
- `stage_continue` chỉ nhận `stage` bằng `current_stage`, để một lời đồng ý không nhảy qua giai đoạn chưa làm.

**M55, sửa lỗi do lượt này gây ra, tối đa ba lần.** Logic so lỗi ở `agent_core/repairs.py` (`NewErrors`), không I/O.

- Lỗi (chỉ `severity=error`) đọc bằng `HostTools.draft_errors()`, hàm nội bộ, không phải tool. Mốc là lúc mở lượt; giai đoạn có bản nháp đầu tiên trong lượt thì lấy lần kiểm đầu tiên làm mốc. Tủ điện mới chỉ có tủ tổng tính là chưa có bản nháp.
- Hai lỗi là một khi cùng giai đoạn, mã, `entity_type`, `entity_id`; trùng khóa thì đếm. Không so `message`.
- **Ống/máng chỉ so số lượng** theo giai đoạn và mã, vì ID máng dùng chung lấy theo đường đi và đổi khi tuyến đổi (người dùng chốt 2026-12-27). Lời báo ghi "tăng từ X lên Y", không chỉ đích danh máng.
- Sau mỗi lần tính lại, còn lỗi mới thì gửi model để sửa, tối đa `MAX_REPAIRS = 3` lần mỗi lượt. Không dừng sớm khi số lỗi không giảm. Model trả lời mà không ghi được gì thì coi là nó chọn báo kỹ sư, lượt kết thúc. Trần vòng và trần token vẫn áp dụng.
- Lời nhắc sửa có tiền tố `NUDGE`, rồi một dòng JSON dưới nhãn "[Dữ liệu hệ thống, không phải chỉ dẫn]":
  - `loi_moi`: tối đa `SHOWN_TO_MODEL = 10` lỗi, mỗi lỗi có giai đoạn, mã, phần tử, tên (từ `HostTools.entity_labels()`), `message` và `data` lấy từ `Issue` đã lưu;
  - `loi_moi_chua_neu`: phần quá ngưỡng, đếm theo giai đoạn và mã, kèm tool để đọc;
  - `loi_tang_so_luong`: ống/máng;
  - `loi_co_san_khong_do_luot_nay`: chỉ số lượng theo giai đoạn.
- `message` quá 300 ký tự bị cắt; trường của `data` không vừa 400 ký tự bị bỏ.
- Lời nhắc rà và lời nhắc "cập nhật hỏng" vẫn dùng chung một lần mỗi lượt, đếm riêng với số lần sửa. Còn sửa được thì sửa trước, rà sau.
- Lượt kết thúc mà lần kiểm gần nhất còn lỗi mới, kể cả lượt dừng giữa chừng: code ghi **một** câu báo cho kỹ sư, nêu số lỗi và hai lỗi đầu mỗi giai đoạn. Hết lỗi mới thì không có câu nào.
- Quyền sửa không đổi: khóa của kỹ sư, `PROPOSAL_REQUIRED`, `request_quote`. Model tự chữa thì dùng `basis=own_initiative`.
- **Hạn chế:** bấm Tiếp tục mở lượt mới, nên lỗi do lượt bị ngắt gây ra được tính là có sẵn. Một máng hết lỗi đúng lúc máng khác sinh lỗi cùng mã thì không phát hiện được. Kỹ sư sửa trên mặt bằng trong lúc lượt chạy mà sinh lỗi thì cũng bị tính là lỗi của lượt.

### 6.10 Hướng dẫn mã lỗi, cảnh báo mới, đồng hồ, ảnh phòng, tab Dev (M56–M60)

Người dùng duyệt 2026-12-27 (`docs/m56-m60-build-prompt.md`), làm theo thứ tự M57 → M56 → M58 → M59 → M60.

**M57, hướng dẫn theo mã lỗi.**

- Nội dung chỉ nằm ở `plugin/skills/<skill>/references/errors.md`, mỗi mã một mục `## MÃ_LỖI`; mã dùng chung ở `electrical-design/references/errors.md`. Một mã chỉ có một mục trong cả bộ (`workflow/issue_guides.py`). Phần "Xử lý theo mã lỗi" của skill tủ điện đã chuyển sang đó.
- Tool chỉ đọc `issue_guide(codes)` dùng chung cho MCP và lõi agent, tối đa `MAX_GUIDE_CODES = 10` mã mỗi lần, không nhận `project_id`. Mã chưa có hướng dẫn nằm trong `no_guide`, lời gọi vẫn thành công.
- Lời nhắc sửa của M55 kèm hướng dẫn của các mã vừa phát sinh: mỗi mã một lần trong lượt, tổng tối đa `GUIDE_CHARS = 5.000` ký tự **(tự quyết)**, quá thì nêu tên mã và nhắc gọi `issue_guide`. Phần này đứng **trước** khối `DATA_TITLE` và không chứa `message` hay tên lấy từ IFC.
- `design_review`: mỗi vấn đề là `{message, code, entity_id}` (`ReviewIssue`), trước đây chỉ là chuỗi. Bộ rút gọn của lõi agent bỏ qua chuỗi trong `issues`, nên trước M57 model và chat không thấy nội dung vấn đề. `design_recompute` thêm `errors_by_code` theo từng giai đoạn.
- Kiểm tra sizing luôn ghi `VOLTAGE_DROP_EXCEEDED`; `locked_fields` và `VOLTAGE_DROP_UNRESOLVABLE` chỉ có ở mục `unresolved` của bản nháp. Hướng dẫn vì vậy bảo đọc `section="unresolved"` trước.

**M56, cảnh báo mới trong lượt.**

- Mốc lấy ngay trước lần gọi tool ghi đầu tiên (`NewWarnings` trong `agent_core/new_warnings.py`, đọc qua `HostTools.draft_warnings()`): lượt chỉ đọc không phải đo gì. Cuối lượt, sau lần tính lại cuối, so lại; cách nhận ra "cùng một cảnh báo" dùng chung với M55, nên cảnh báo có sẵn mà số đo xấu đi **không** bị coi là mới.
- Có cái mới thì code thêm một câu cho kỹ sư, nêu tối đa `SHOWN = 3` cái **(tự quyết)** rồi đếm phần còn lại. Câu hỏi "tìm phương án tốt hơn" chỉ có khi trong đó có số đo mà engine tìm phương án được. Không gửi model, không tính vào 3 lần sửa của M55.
- Không nêu: cảnh báo kỹ sư đã Giữ nguyên hoặc đang có thẻ chờ, và cái model đã thấy trong `design_review` của lượt. Bấm Dừng, bản nháp chưa tính lại xong, hoặc đọc số đo hỏng thì không thêm câu nào (hỏng thì ghi log).

**M58, token và đồng hồ của lượt.**

- Một dòng trạng thái ở chân khung chat thay cho dòng "N giây" của từng tool. Đang chạy: việc đang làm, số giây, token ước tính (có `~`). Xong: thời gian và tổng token của lượt.
- Việc đang làm suy từ sự kiện (`STEP_AFTER` trong `api/static/chat.js`): `model_start` là "Đang đọc ngữ cảnh…" (đã gửi, model chưa trả gì), `text_delta` là "Đang trả lời…", `call_delta` là "Đang soạn lời gọi tool…", `retrying` là "Chờ gọi lại model…"; đang chạy tool thì hiện tên tool. Chưa rõ thì "Đang xử lý…". Không có chữ "Đang nghĩ" vì lõi yêu cầu model tắt suy luận (§6.5) (người dùng yêu cầu 2026-12-28); có model không tuân theo, xem §6.11.
- Sự kiện mới: `model_start` (token đầu vào ước tính của lần gọi) và `call_delta` (số ký tự tham số tool đang soạn, gộp mỗi `CALL_DELTA_CHARS = 40` ký tự **(tự quyết)**; không kèm nội dung). `usage` có thêm `turn_used`. Số trên màn hình không bao giờ tụt trong một lượt.
- `TurnOutcome` thêm `turn_tokens`, `tokens_estimated`, `duration_s`, để trống được nên hội thoại cũ vẫn đọc được; nằm trong `last_outcome` (jsonb) nên không cần migration. Dấu `~` ở tổng cuối chỉ còn khi có lần gọi mà API không trả số.
- `GET /projects/{id}/agent` trả `turn_elapsed_s` do server tính, để tải lại giữa lượt vẫn đếm đúng dù đồng hồ máy kỹ sư lệch.

**M59, ảnh từng phòng cho model.**

- Tool chỉ đọc `room_view(space_id)` chỉ có trong lõi agent (`agent_registry()` trong `workflow/host_tools.py`), không có ở MCP. Mặc định tắt; bật bằng `AGENT_ROOM_IMAGES=true`, tắt thì tool không tồn tại. Bật là gửi hình bản vẽ lên API model: theo `AGENTS.md` §9 chỉ bật với IFC mẫu hoặc model tự host.
- Server vẽ bằng Pillow từ bản nháp và hình học đã đọc (`tools/views/room_view.py`, hàm thuần): phòng, kiến trúc, cửa có chiều mở (`Opening.open_dir`, trục +Y của `IfcDoor`; IFC không ghi loại cửa một cánh thì không vẽ cung), thiết bị, tủ, tuyến đã có, 1 m sát quanh phòng, thước tỉ lệ và chiều trục x, y. Cạnh dài tối đa 1.024 px. Trên ảnh chỉ có số; `symbols` trong kết quả nối số với `entity_id`, loại, tên, tọa độ. Phần tử của phòng khác vẽ mờ, không có số. Tối đa 50 số, quá thì có `not_numbered` **(tự quyết)**.
- **Kiến trúc vẽ bằng hình thật** (người dùng chốt 2026-12-28), lấy từ file mặt bằng 2D mà Workbench đã lưu (`workflow/floor_plan_cache.py`, dùng chung với `GET /projects/{id}/floor-plan`), không tính lại nét từ IFC. Đúng IFC và `model_revision` mà bản nháp thiết bị đang ghim. Chưa có file thì trích một lần, ngoài khóa của `PlacementService`; IFC lớn có thể mất vài phút nếu kỹ sư chưa từng mở mặt bằng.
  - Tường, cột và kết cấu có mặt cắt thì tô đặc, chừa lỗ; tường chỉ có dấu chân thì vẽ viền; kết cấu không có mặt cắt (dầm trên trần) thì bỏ. Cửa theo hình thật, thang và lan can vẽ viền. Không vẽ sàn, trần, phần tử chưa phân loại (`other`) và thiết bị điện có sẵn trong IFC.
  - Năm lớp `LINE_LAYERS` (nội thất, vệ sinh, bếp, cây, thiết bị): tô nền rồi vẽ `lines`, món thấp trước; không có `lines` thì vẽ đường bao `geometry`. Mọi món có tâm trong phòng được đánh số với `type="furniture"`, nên bảng có thể nhiều món hơn `furniture_hints` (chỉ gồm `IfcFurniture`).
- Ảnh đi trong tin nhắn `user`, `origin="event"`, sau **mọi** kết quả tool của vòng; mang `NUDGE` nên không mở lượt, không hiện trong chat, không trích dẫn được, và không chứa chữ lấy từ IFC.
- Supabase chỉ lưu tham chiếu `ChatMessage.room` (phòng, version bản nháp). Ngay trước mỗi lần gọi model, lõi lấy ảnh từ bộ nhớ của lượt hoặc vẽ lại. Bản nháp thiết bị, tủ hay tuyến đã đổi version thì gửi câu báo ảnh đã cũ thay cho ảnh.
- **Rà bằng ảnh** (người dùng yêu cầu 2026-12-28): có tool `room_view` thì system prompt thêm phần `ROOM_RULES` (`agent_core/context.py`), yêu cầu gọi `room_view` mỗi lần rà một giai đoạn từ `devices` trở đi, nêu cách chọn phòng và nhìn gì ở mỗi giai đoạn. Lời nhắc rà của lõi cũng nhắc nhìn ảnh. Phần này không nằm trong `plugin/skills/` vì MCP không có tool đó. Đây là hướng dẫn, code không chặn khi model bỏ qua.
- Mỗi lần gọi gửi tối đa `MAX_IMAGES = 3` ảnh **(tự quyết)**, mỗi phòng một ảnh mới nhất. Trần này áp cho mọi ảnh, thay cho "chỉ giữ ảnh cuối cùng" trước đây.
- Provider trả `LLM_BAD_REQUEST` khi có ảnh: gửi lại đúng yêu cầu đó không kèm ảnh. Được thì ghi nhận model không đọc được ảnh, bỏ tool cho tới khi server khởi động lại, và code báo kỹ sư. Vẫn lỗi thì đó là lỗi khác, xử lý như cũ.

**M60, tab Dev.**

- Chỉ xem: chọn giai đoạn thì thấy system prompt chia theo phần, danh sách tool, lời nhắc giữa lượt và hướng dẫn mã lỗi, kèm số ký tự và token ước tính. Hai phần đầu gửi mọi lần gọi; hai phần sau chỉ gửi khi cần. `tokens_each_call` là phần cố định của mỗi lần gọi.
- `prompt_view()` (`agent_core/prompt_view.py`) dựng từ `prompt_parts()` và `Toolbox` mà vòng lặp đang dùng. Lời nhắc sửa lỗi được dựng với một lỗi ví dụ, vì lời nhắc thật chứa dữ liệu của lượt.
- `GET /dev/prompt?stage=...` cần xác thực như các endpoint khác, không gắn project, xem được khi chưa có khóa model. Không có khối `[Dữ liệu hệ thống]`, lịch sử chat, khóa hay `.env`.

### 6.11 Tự nối lại, lịch sử không dụ model bịa, tra ID phòng (M62)

Người dùng duyệt 2026-12-28, sau khi thử thật với Qwen3-VL-30B tự host.

- **Kênh sự kiện** (`api/static/events.js`): đứt thì tự nối lại sau 1, 2, 5, 10 rồi 15 s **(tự quyết)**; có mạng lại hoặc quay lại trang thì nối ngay. Gửi `ping` mỗi 25 s, im quá 60 s thì coi là đứt. Nối lại xong thì đọc lại chat và project (`chat.resync()`, `refresh()`), vì sự kiện của agent không được lưu để phát lại; đọc lỗi thì nối lại nữa.
- **Lượt kết thúc mà trang không hay:** lượt đang chạy mà 20 s không có sự kiện thì `chat.js` hỏi lại `GET /agent`. Lượt đã xong, hoặc hết hạn giữ chỗ vì server chết hẳn, thì trang tải lại.
- **Lịch sử:** việc tool đã làm ở lượt cũ là một tin nhắn riêng do server viết (vai `user`, `origin="event"`, `OLD_TOOLS_TITLE`), đứng trước câu trả lời. Trước đây dòng "(Đã gọi …)" nằm trong lời trợ lý, và model chép mẫu đó thay vì gọi tool.
- **Chặn kết quả tool giả:** model tự viết dòng giống bản ghi của server thì chữ đó bị bỏ (`own_words()`, sự kiện `text_dropped`) và model được nhắc gọi tool thật, một lần mỗi lượt. Lặp lại mà lượt chưa chạy tool nào thì code báo kỹ sư câu trả lời có thể sai. Dòng giả đã lưu trong hội thoại cũ không được gửi lại cho model. Chỉ nhận ra theo mẫu chữ: model bịa bằng lời khác thì không bắt được.
- **Chặn lời gọi tool viết thành chữ** (người dùng yêu cầu 2026-12-28): cả dòng là `tên_tool(...)` hoặc thẻ `<tool_call>` lọt vào câu trả lời thì xử lý như kết quả giả: bỏ chữ, nhắc bằng `WRITTEN_CALL_TEXT`, chung một lần nhắc mỗi lượt. Prompt cũng dặn chọn tool theo điều kỹ sư hỏi, không theo giai đoạn đang làm.
- **ID phòng:** bật ảnh phòng thì `ifc_get_spaces` có ở mọi giai đoạn, cùng `room_view` (`PICTURE_TOOLS`). `space_id` sai thì lỗi của `room_view` và `ifc_get_placement_context` (cả ở MCP) kể ID và tên các phòng có thật, tối đa 40.
- **Danh sách phòng gửi sẵn** (người dùng duyệt 2026-12-29): khối `[Dữ liệu hệ thống]` có `phong`, mỗi phòng một dòng `space_id = tên` xếp theo tầng, tối đa 40 (`HostTools.room_list()`, không phải tool). Lý do: có `ifc_get_spaces` nhưng Qwen3-VL-30B vẫn bịa ID trước khi gọi nó. Đọc IFC một lần mỗi lượt; đọc lỗi thì bỏ danh sách, lượt vẫn chạy.
- **Suy luận:** `enable_thinking=false` không có tác dụng với mọi model. `nvidia/nemotron-3.5-super-vl:free` vẫn suy luận (883 trên 911 token đầu ra của một lần gọi); Qwen3-VL-30B Instruct trên llama.cpp báo 0 token suy luận.

### 6.12 Agent hỏi kỹ sư kèm nút trả lời (M63)

Người dùng chốt 2026-12-28. Thay nút "Đồng ý, đi tiếp → …" cũ: nút đó suy từ phase đang mở nên lúc nào cũng hiện, kể cả khi các phase sau đã xong.

- **Do model đưa ra.** `ask_engineer(question, options)` là tool riêng của lõi (`ASK_SCHEMA` trong `agent_core/tools.py`), không có ở MCP. Hợp lệ và đứng một mình thì kết thúc lượt; gọi kèm việc khác hoặc sai tham số thì trả lỗi cho model. 1–4 nút, mỗi nút tối đa 80 ký tự **(tự quyết)**.
- **Hai dạng.** Câu hỏi luôn có trong phần chữ (`with_question()`), các lựa chọn hiện thành nút ngay trên ô nhập. Lượt không hỏi thì không có nút. Khi code phải dừng vì model thử mãi không được (`needs_engineer`) cũng có nút.
- **Model hỏi mà quên nút:** câu trả lời kết thúc bằng dấu hỏi thì lõi xin nút đúng một lần (`BUTTONS_TEXT`), chỉ gửi tool này. Không được, hết trần token hay lỗi mạng thì giữ câu trả lời bằng chữ, lượt vẫn xong. Model làm xong phase mà không hỏi gì thì không bị nhắc.
- **Lưu:** `ChatMessage.ask` trong `agent_messages`, không cần migration. `open_question()` suy ra câu hỏi còn hiệu lực từ kho: có tin nhắn, sự kiện hay lời nhắc nào sau nó, hoặc lượt đang chạy, thì hết. Vì vậy tải lại trang hay khởi động lại server vẫn đúng.
- **Bấm nút:** `POST /projects/{id}/agent/answers` nhận `conversation_id`, `seq`, vị trí nút; server lấy chữ từ kho và ghi thành tin nhắn của kỹ sư (`origin="engineer"`), nên trích làm `request_quote` được. Chữ gửi đi đúng là chữ kỹ sư thấy trên nút. Nút cũ trả `409 QUESTION_CLOSED`.
- **Không phải duyệt cuối.** Nút chỉ gửi lời; quyền của agent không đổi. `RULES` dặn không đưa nút cho duyệt cuối, nộp bảng hỏi, đồng ý đề xuất, xuất hồ sơ.
- API `/stages/{stage}/agree` và sự kiện `agreed` còn giữ, nhưng giao diện không gọi nữa. Chưa có khóa model thì chạy từng phase bằng nút "Chạy".

### 6.13 Buộc đọc dữ liệu trước khi trả lời (người dùng yêu cầu 2026-12-29)

- **Bước đầu của lượt phải gọi tool:** `ChatRequest.must_call` gửi `tool_choice="required"` tới khi lượt có lời gọi đầu tiên. Bước này không có `ask_engineer`; câu không cần dữ liệu thì model gọi `answer_directly`. Chữ viết kèm lời gọi đầu tiên bị bỏ vì viết trước khi có dữ liệu. Nhà cung cấp từ chối (`LLM_BAD_REQUEST`) thì gọi lại không ép.
- **Dòng "Thực tế lượt này"** cuối mỗi lượt trong chat: `effect_of()` xếp loại từng kết quả tool đã lưu, `withTurnFacts()` đếm. Không lưu vào hội thoại và không gửi cho model, để model không chép mẫu.
- **Đề xuất về bố trí thiết bị** không đi qua `proposal_find`, vì engine đề xuất không xét cửa, nội thất. Model đọc số liệu của phòng rồi tạo thẻ bằng `placement_modify_draft` (§5.3); devices đang làm thì nêu vị trí cụ thể và hỏi kỹ sư. `proposal_find` rỗng trả kèm lời nhắc này (`NO_PROPOSAL_NOTE`).
- Không bảo đảm model nhận xét đúng dữ liệu đã đọc; kỹ sư so lời trợ lý với dòng tổng kết.

### 6.14 Thấy vấn đề thì ra thẻ (người dùng yêu cầu 2026-12-29)

- **Server tự kiểm ổ cắm:** kết quả `room_view` có `outlet_check` (`tools/phase1/outlet_check.py`, `engines/devices/outlet_check.py`), dùng lại `WallPlanner` và tham số playbook mà engine dùng khi đặt ổ. Mỗi ổ vướng cửa, cánh cửa, cửa sổ, nội thất, vùng ướt hay điểm điện khác có lý do và `move_to_m` là chỗ hợp lệ gần nhất. Ổ phục vụ một món nội thất chỉ dời trong `BO_TRI_O_CAM_DICH_TOI_DA_M`; ổ chung thì lấy chỗ gần nhất trong phòng **(tự quyết)**.
- **Thấy ổ vướng** thì tool của devices được mở sẵn để model gọi `placement_modify_draft` tạo thẻ (§5.3).
- **Cuối lượt** do kỹ sư nhắn, có xem phòng hoặc kỹ sư nhắc đề xuất mà chưa có thẻ hay lần sửa nào: nhắc model một lần (`CARDS_TEXT`), tốn thêm ít nhất một lần gọi. Còn ổ vướng chưa có thẻ thì code gọi `placement_modify_draft` thay model (`_make_card()`). Server không thấy ổ nào vướng thì ghi rõ kết quả kiểm sau câu trả lời.
- **Giới hạn:** chỉ áp dụng khi sửa thiết bị đi qua thẻ, tức đang ở giai đoạn sau devices và đã có bản nháp tủ điện. Không tự kiểm đèn, công tắc, ổ cấp điện riêng cho thiết bị; các loại đó vẫn dựa vào model. Ổ kỹ sư đã khóa vị trí thì chỉ báo, không tạo thẻ. Chỉ kiểm phòng model đã xem.

## 7. Danh sách tự rà

**E** = engine kiểm, có mã lỗi hoặc số đo. **L** = LLM đánh giá, chỉ được dẫn tới chỉnh nhỏ trong phase hiện tại hoặc đề xuất.

| Phase | Mục | Loại |
|---|---|---|
| Thiết bị | Hợp lệ hình học, cao độ, khoảng cách, vùng ướt | E |
| | Đủ thiết bị theo bảng hỏi và quy tắc phòng | E |
| | Đèn có công tắc, dàn nóng có dàn lạnh, không treo ở thông tầng | E |
| | Ổ cắm bị nội thất che, công tắc sau cánh cửa | E |
| | Bố trí có hợp cách dùng phòng, tên phòng lạ có bị hiểu sai | L |
| | Bảng hỏi có yêu cầu bằng lời chưa được đáp ứng | L |
| Tủ điện | Không thiết bị nào thiếu mạch; tải mạch, cân pha, nhóm RCD | E |
| | Vị trí tủ hợp lệ, gần tâm tải | E |
| | Tên tủ, tên mạch dễ hiểu; nhóm mạch hợp thói quen sử dụng | L |
| Đi tuyến | Mọi mạch có tuyến; không xuyên vùng cấm, thông tầng | E |
| | Tuyến vòng hoặc dài bất thường | E |
| | Trục đã được kỹ sư xác nhận | E |
| | Trong các ứng viên, phương án nào ít bất tiện cho người ở | L |
| Sizing | Quá tải, sụt áp, ngắn mạch, tủ, lấp đầy ống/máng | E |
| | Sụt áp gần giới hạn | E |
| | Lựa chọn lạ cần giải thích cho kỹ sư | L |
| Cuối | Bộ version khớp, hết lỗi, hết "cần cập nhật" | E |

Mỗi mục rà có kết quả `đạt / đã chỉnh / đề xuất / cần kỹ sư`. Agent phải trả đủ danh sách; code kiểm phần E đã chạy, không dựa vào lời LLM.

**Đã làm (M47).** Danh sách nằm ở `workflow/review.py` (`CATALOGUE`), contract `contracts/review.py`, tool chỉ đọc `design_review(project_id, stage, findings)` dùng chung cho MCP và lõi agent.

- Gọi không có `findings`: mục E đã có kết quả lấy từ kiểm tra lưu cùng bản nháp và số đo của §5.4; `missing` là mục agent phải đánh giá. Gọi lại với `findings` đủ mục thì `complete=true`. Danh sách gắn với một version; sửa thêm thì phải rà lại.
- Code không nhận: `passed` hay `adjusted` khi engine còn báo vấn đề; `adjusted` khi danh sách thay đổi không có lần agent tự chỉnh nào chưa hoàn tác; `proposed` khi không có thẻ đang chờ.
- Mục chỉ kỹ sư xử lý được (số liệu playbook, trục chưa khóa, điều kiện duyệt cuối) do code ghi "cần kỹ sư". Tình huống kỹ sư đã giữ nguyên không bị nêu lại.
- So với bảng trên: thêm mục chiếu sáng, mục số liệu playbook và mục "khác" (nhận mọi mã lỗi chưa xếp chỗ, để không lỗi nào bị bỏ sót). "Ổ cắm bị che, công tắc sau cánh cửa": engine chỉ tránh khi tự đặt, không kiểm lại chỗ đặt tay, nên thiết bị đặt tay chuyển thành mục L. "Bảng hỏi có yêu cầu bằng lời" chỉ thành mục L khi phiếu có ghi chú; ghi chú gửi kèm trong mục. Đèn không có công tắc do `unswitched()` kiểm, chỉ là cảnh báo.
- Lõi agent (`agent_core/loop.py`): lượt do nút bấm mở, hoặc có gọi `stage_start`/`stage_continue`, mà bản nháp hiện tại chưa rà đủ thì được nhắc một lần. Vẫn không rà thì code tự thêm câu "Tôi chưa rà đủ danh sách…". Sửa nhỏ theo lời kỹ sư không bắt rà. Host MCP không có lớp nhắc này, chỉ có skill.
- Rà xong sizing mà bộ bản nháp đủ điều kiện: `next_step` bảo dừng và mời kỹ sư bấm Duyệt cuối.
- Chat hiện mỗi lần rà đủ thành một dòng mở ra được, mục cần kỹ sư đứng trước.

## 8. Giao diện

```
┌ Thiết bị ✓ ─ Tủ điện ✓ ─ Đi tuyến ● ─ Sizing ⟳ cần cập nhật ───── [ Cập nhật ] ┐
├──────────────────────────────┬──────────────────────────────────────────────────┤
│ [Chạy] [Hủy] [Xuất]          │ Trợ lý thiết kế          38k / 200k    [⤢] [»]   │
│ [Duyệt cuối] khi đủ điều kiện│                                                  │
│   Mặt bằng | SLD | 3D        │ Đã đi 13/13 mạch. Tôi đã chỉnh 2 chỗ:            │
│                              │  • Mạch ổ cắm tầng 2: …          [Hoàn tác]      │
│      ○ vị trí cũ             │ ┌ Đề xuất 1/3 ──────────────────────────────┐   │
│       ╲                      │ │ Dời ổ cắm "Bếp 2"                         │   │
│        ● vị trí mới          │ │ Dây    <trước> → <sau> m                  │   │
│                              │ │ Sụt áp <trước> → <sau> %                  │   │
│                              │ │ [Đồng ý] [Giữ nguyên] [Chọn vị trí khác]  │   │
│                              │ └───────────────────────────────────────────┘   │
│                              │ [Đồng ý, đi tiếp sang sizing]                    │
│                              │ [Tôi muốn sửa tuyến trước]                       │
│                              │ > nhập tin nhắn…                        [Dừng]   │
└──────────────────────────────┴──────────────────────────────────────────────────┘
```

- **Thẻ bảng hỏi:** dùng lại định nghĩa câu hỏi và cách điền sẵn từ IFC của `questionnaire.js`; chia nhóm, tick ngay trong chat. Câu trả lời lưu nháp; **nộp vẫn là nút của kỹ sư** trên thẻ.
- **Thanh phase:** bấm phase nào cũng vào xem và sửa được. Phase cần cập nhật có nhãn và nút "Cập nhật".
- **Nút trả lời** trong chat do agent đưa ra khi cần ý kiến (§6.12), không suy từ phase đang mở. **Duyệt cuối** nằm ở cột trái, cạnh nút Xuất, tách khỏi chat để không nhầm; chỉ hiện khi bấm được *(M61)*.
- **Hộp thoại duyệt cuối:** bốn version, số lỗi và cảnh báo từng phase, ô xác nhận; nút duyệt trong hộp thoại tắt kèm lý do khi chưa đánh dấu đủ.
- Kéo thả trên mặt bằng hiện thành một dòng trong chat ("Bạn đã dời …") để hai bên cùng biết.
- Chưa có khóa API: chat báo cách cấu hình; mọi việc khác vẫn dùng được.
- Tên phòng và chữ của model hiện bằng `textContent`, không chèn HTML.

Nút "Đồng ý, đi tiếp" nêu ở các mục M39, M46 dưới đây đã bỏ ở M63 (§6.12).

**Đã làm (M39, chưa có chat).** `api/static/flow.js` + logic thuần trong `ui.js`. "Đồng ý, đi tiếp" và danh sách thay đổi tạm ở cột phải, dời vào chat ở M48. "Cập nhật" là một nút cho mọi giai đoạn cũ; khi chính thiết bị cũ (bảng hỏi, mặt bằng đổi) thì bấm lần đầu chạy lại thiết bị, lần sau cập nhật phần còn lại. Hộp thoại duyệt giữ bộ version lúc mở: có sửa sau đó thì server từ chối.

**Đã làm (M43).** `api/static/proposals.js` + `proposalView`, `decisionNotice` trong `ui.js`. Hộp "Đề xuất" ở cột phải: bấm tìm, mỗi thẻ nêu vấn đề, bảng trước/sau và ba nút. Vị trí cũ (vòng rỗng), mới (vòng đặc) và mũi tên nối hiện trên mặt bằng; "Chọn vị trí khác" cho bấm một điểm rồi server tính thử thẻ mới, Esc để bỏ. Số cả hệ thống của thẻ so theo mức chênh, nên áp dụng một thẻ không bắt hỏi lại các thẻ không liên quan.

**Đã làm (M46).** Cột phải là chat (`api/static/chat.js`, logic trong `ui.js`): tin nhắn, bước đã làm và danh sách thay đổi xếp theo thời gian; thẻ bảng hỏi và thẻ đề xuất ngay dưới; nút "Đồng ý, đi tiếp" và ô nhập ghim ở đáy. Tiêu đề khung là "Trợ lý thiết kế".

- API `/projects/{id}/agent` (`api/routes/chat.py`): đọc hội thoại, gửi tin, dừng, tiếp tục, nâng trần. Chữ và tiến độ đi qua WebSocket sẵn có với `type="agent"`, không lưu vào `pipeline_events`.
- Bấm "Đồng ý, đi tiếp" hoặc nộp bảng hỏi thì agent nhận một câu cố định do server viết (vai `event`) và làm tiếp. Câu này không trích làm `request_quote` được.
- Thẻ bảng hỏi (`survey.js`, `renderSurveyCard`): mỗi trang một mục hoặc một phòng. Thẻ và phiếu đầy đủ dùng chung trạng thái. Kỹ sư tick là lưu nháp ngay (`POST /questionnaire/draft`, nguồn `engineer`), nên tải lại trang không mất và agent biết đã trả lời gì. Trạng thái mục và ghi chú vẫn chỉ gửi khi nộp.
- Trợ lý nói chữ thường, không dựng Markdown.

**Đã làm (M61).** Khung chat phóng to, thu gọn và kéo rộng được (`api/static/layout.js`; `fitLayout`, `CHAT_LIMITS` trong `ui.js`).

- **Phóng to** phủ vùng làm việc dưới thanh giai đoạn, chỉ đổi CSS nên chữ đang gõ, lượt đang chạy và thẻ bảng hỏi còn nguyên; vị trí cuộn giữ theo tin nhắn đang đọc. Không nhớ sau khi tải lại trang.
- **Esc** thoát phóng to trước; lần sau mới tới việc trên mặt bằng. Hộp thoại và bộ gõ tiếng Việt được nhường. "Chọn vị trí khác" và "Xem vị trí cũ và mới" ở thẻ đề xuất tự thoát phóng to.
- **Thu gọn** thì có nút "Mở trợ lý" ở hàng tab giữa. Chọn phần tử hoặc mở form lúc đó thì cột phải tạm mở, chỉ có khung thông tin.
- Khung thông tin phần tử ẩn khi không chọn gì; khối "Cách dùng mặt bằng" đã bỏ.
- **Duyệt cuối** ẩn khi `finalizeState()` không cho bấm, kể cả lý do; xem trạng thái ở thanh giai đoạn và danh sách Issue. Cột trái thu gọn mà nút đang hiện thì nút mở cột được tô nổi.

## 9. Ảnh hưởng

### 9.1 MCP và skill

- `stage_start` chạy được khi phase trước chỉ có nháp. `stage_submit` kết thúc lượt và trả link, không còn nghĩa "chờ duyệt". Phiên stage giữ lại để nối lại khi mất chat.
- Tool sửa dùng được ở mọi phase có nháp, theo quyền ở §5.3; thêm tham số `basis` và `request_quote`.
- Thêm `design_recompute`, `design_changes`, `proposal_find`, `proposal_present`, `stage_continue`. `pipeline_propose_change` bỏ, thay bằng hai tool `proposal_*`.
- **Đã làm (M40):** `basis`, `request_quote`, `design_recompute`, `design_changes`, `stage_continue`; tool đọc bản nháp chạy ngoài phiên. **M42:** hai tool `proposal_*`, bỏ `pipeline_propose_change`. Chúng không thuộc phiên stage: `proposal_find` từ chối khi còn stage đang chạy. Phần chỉ cho host nằm ở `plugin/skills/electrical-design/references/host-mcp.md`.
- Lõi agent và MCP đọc **cùng file** trong `plugin/skills/`. Phần chỉ dành cho host ngoài (link, `review_url`) tách thành file riêng.
- `plugin/skills` đã về một bố cục `<tên>/SKILL.md` (làm sớm ở T01). M40 chỉ còn sửa nội dung theo luồng mới.

### 9.2 Dữ liệu cũ

- Không sửa revision nào. `in_review`, `stale` giữ nguyên và hiểu theo nghĩa mới.
- Phase `approved` kiểu cũ có version nháp trùng bản duyệt: đọc như bản nháp hiện tại.
- Project đã duyệt đủ bốn phase và các version ghim khớp nhau: migration tạo một dòng `design_approvals` tương ứng nên vẫn xuất được. Không khớp thì phải tính lại rồi duyệt cuối.
- Migration chỉ thêm và chỉ áp lên project test. Áp lên project chính cần người dùng cho phép riêng.

### 9.3 Test

56 file test và hỗ trợ test nhắc tới duyệt, khóa hay toolset. Không phải file nào cũng phải sửa; nhóm chắc chắn đổi kỳ vọng:

| Nhóm | File chính | Đổi gì |
|---|---|---|
| Chuyển trạng thái | `test_pipeline_transitions.py`, `test_orchestrator_cloud.py`, `test_stage_routes.py` | Bỏ "phase trước phải duyệt" và `reopen`; thêm duyệt cuối |
| RPC | `test_revision_rpc.py` | Giữ test RPC cũ tới khi bỏ dùng; thêm test `design_finalize` |
| MCP | `test_sessions.py`, `test_*_tools.py`, bốn e2e `test_mcp_*` | Quyền sửa theo `basis` |
| Khóa | `test_devices_tools.py`, `test_panels_tools.py`, `test_routing_tools.py` | Sửa tự ý không khóa |
| Dọn code cũ | `test_legacy_cleanup.py`, `test_check_architecture.py` | Cho phép `agent_core/` và SDK trong đó |

Mỗi kỳ vọng bị đổi được ghi trong báo cáo feature kèm lý do, theo `AGENTS.md` §2.

## 10. Alibaba Cloud Model Studio

Đọc trên tài liệu chính thức ngày 2026-12-26. Trang dài chỉ đọc được một phần nguyên văn; dòng có dấu † lấy từ bản tóm tắt phần còn lại, nên kiểm lại trước M48.

| Mục | Kết quả | Nguồn |
|---|---|---|
| Tên model | `qwen3.8-27b`, có ở Singapore (phạm vi International) | [Trang model](https://www.alibabacloud.com/help/en/model-studio/qwen3-8-27b) |
| Ngữ cảnh | 1.000.000 token; đầu ra tối đa 131.072 | như trên |
| Đầu vào | Chữ, ảnh, video | như trên |
| Địa chỉ API khuyên dùng | `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1` | [Base URL](https://www.alibabacloud.com/help/en/model-studio/base-url) |
| Địa chỉ cũ | `https://dashscope-intl.aliyuncs.com/compatible-mode/v1`, còn chạy, được khuyên chuyển đi | như trên |
| Khóa API | Riêng từng vùng | như trên |
| Gọi tool | Có. Dòng Qwen không nhận `tool_choice="required"`† | [Function calling](https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling) |
| Tin nhắn `tool` | Nội dung phải là chuỗi | [Chat API](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions) |
| Gửi ảnh | `image_url`, nhận URL hoặc base64. Khoảng 1 token mỗi 32×32 điểm ảnh†; mặc định tối đa 2.621.440 điểm ảnh†, tức khoảng 2.560 token | [Vision](https://www.alibabacloud.com/help/en/model-studio/vision) |
| Suy luận | **Bật sẵn**; tắt bằng `enable_thinking=false` | [Deep thinking](https://www.alibabacloud.com/help/en/model-studio/deep-thinking) |
| JSON theo schema | `qwen3.8-27b` **không** có trong danh sách hỗ trợ `json_schema`; dùng tool call thay | [Structured output](https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output) |
| Hạn mức miễn phí | Chỉ Singapore, mỗi model "typically" 1 triệu token, 90 ngày, chỉ gọi trực tiếp. Bảng giá ghi 1 triệu cho model này† | [Free quota](https://www.alibabacloud.com/help/en/model-studio/new-free-quota), [Bảng giá](https://www.alibabacloud.com/help/en/model-studio/model-pricing) |
| Giá khi hết miễn phí | 0,5 USD / 1 triệu token vào, 3 USD / 1 triệu token ra | Trang model |
| Free Quota Only | **Mặc định tắt**, bật cho từng model trong console. Hết hạn mức trả HTTP 403 `AllocationQuota.FreeTierOnly`. Bật/tắt có độ trễ, vẫn có thể phát sinh phí | Free quota |
| Dùng dữ liệu để huấn luyện | Không, nếu khách hàng chưa cho phép | [Data retention](https://www.alibabacloud.com/help/en/model-studio/data-retention-policy) |
| Lưu dữ liệu | Prompt và phản hồi tối đa 30 ngày; nội dung bị bộ lọc chặn tới 2 năm | như trên |
| Không lưu (ZDR) | Chỉ khách doanh nghiệp đăng ký; `qwen3.8-27b` không có trong danh sách | như trên |

**Chưa xác nhận được:**

- Nơi đặt máy chủ lưu dữ liệu của vùng Singapore.
- Gói miễn phí có chính sách dữ liệu riêng hay không. Vì vậy giữ quy tắc không gửi bản vẽ thật.
- Hạn mức thực tế của tài khoản: phải xem trong console.
- Có phải gửi lại `reasoning_content` khi gọi tool nhiều vòng hay không. Tắt suy luận thì tránh được câu hỏi này.
- Số ảnh và dung lượng ảnh tối đa mỗi yêu cầu.
- Chất lượng tiếng Việt và gọi tool của model: chỉ biết sau bộ đánh giá M48.

## 11. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| Bộ version lệch mà vẫn được duyệt | RPC kiểm lại trong transaction, không tin kết quả ứng dụng gửi lên |
| Tính lại bỏ sót phần bị ảnh hưởng | Test so sánh: tính từng phần rồi đối chiếu với kiểm tra toàn hệ thống; mọi thực thể có fingerprint |
| Mạch khác đổi do đi chung máng | Báo riêng nguyên nhân (§4.2) |
| Lần đầu mở IFC lớn vẫn chậm khoảng hai phút | Cache trên đĩa, làm nóng nền, báo tiến độ |
| RAM ít (máy đo còn khoảng 0,7 GB trống) | Giữ một mô hình kiến trúc dùng chung thay cho nhiều bản |
| Model 27B gọi tool kém hoặc hiểu sai | Ít tool mỗi lượt, engine kiểm mọi thứ, mọi sửa hoàn tác được, không có quyền duyệt |
| Chữ trong IFC chứa lệnh giả | Đánh dấu là dữ liệu; "kỹ sư yêu cầu" cần mã tin nhắn thật |
| Phát sinh phí | Trần token, bật Free Quota Only trước lần gọi đầu, không tự thử lại khi gặp 403 |
| Host MCP khai sai "kỹ sư yêu cầu" | Không chặn tuyệt đối được; ghi lại, hoàn tác được, duyệt cuối vẫn của kỹ sư |
| Host có shell tự gọi API duyệt | Rủi ro đã biết ở `docs/mcp-architecture.md` §6, không đổi |

## 12. Chia feature

Mỗi feature qua unit test và integration liên quan trước khi sang feature sau; lượt integration đầy đủ chạy cuối đợt (`AGENTS.md` §4.2). `arch_refs` trỏ tới mục của tài liệu này.

### Đợt 1: luồng

**M32 — Phase sau đọc bản nháp hiện tại** · §2, §3.1 · phụ thuộc: không
- Bỏ `upstream_approved`; chạy và sửa được mọi phase có nháp; phase sau thành `stale` khi phase trước đổi. Duyệt từng phase kiểu cũ còn hoạt động tới M38.
- *Chấp nhận:* chạy devices → sizing không duyệt lần nào; sửa devices khi đang ở sizing được chấp nhận và ba phase sau báo cần cập nhật; thiếu tủ tổng trả lỗi có việc cần làm.
- *Test:* unit bảng chuyển trạng thái; integration chạy bốn phase trên project test.

**M33 — Mốc "đi tiếp" và kiểm bộ version** · §2.2, §3.2 · M32
- `agreed_version`, `current_stage`, hàm `bundle_status()`.
- *Chấp nhận:* đi tiếp không khóa gì; còn lỗi vẫn đi tiếp được; lệch một version bất kỳ thì chỉ đúng phase cần cập nhật.
- *Test:* unit mọi tổ hợp lệch; integration migration và RPC.

**M34 — Cache hình học kiến trúc dùng chung** · §4.4, §4.5 · M32
- *Chấp nhận:* đổi devices hoặc panels không mở lại IFC (đếm số lần đọc); kết quả giống hệt khi không có cache; xóa cache thì tự tạo lại; ghi thời gian trước/sau trên IFC lớn.
- *Test:* unit khóa cache; integration trên `ctr_tran_gia_hop_ky_thuat.ifc`.

**M35 — Tính lại từng phần cho tủ điện và sizing** · §4.1–4.3 · M33
- *Chấp nhận:* đổi công suất thì mạch và mọi feeder phía trên tới tủ tổng được tính lại; mạch khác giữ nguyên lựa chọn; trường khóa được giữ, xung đột báo `LOCK_CONFLICT`; kiểm tra toàn hệ thống chạy mỗi lần.
- *Test:* unit từng dòng của bảng §4.2, có cây tủ ba cấp.

**M36 — Đi lại từng mạch** · §4.5 cách B · M34, M35
- *Chấp nhận:* dời ổ cắm thì chỉ mạch đó đổi tuyến, tuyến khác giống từng đoạn; dời tủ hoặc trục thì mọi tuyến qua đó đổi; cùng đầu vào cho cùng kết quả; ổ không có đường báo `NO_ROUTE`, không mất tuyến khác.
- *Test:* unit trên hai nhà mẫu; đo lại bảng §4.4, thêm dời tủ và trục.

**M37 — Tính lại theo đợt, danh sách thay đổi, hoàn tác** · §4.3, §5.2 · M35, M36
- *Chấp nhận:* **dời ổ cắm khi đang ở sizing: chỉ mạch đó đổi tuyến, cáp, CB**; danh sách thay đổi đúng và có nguyên nhân; hoàn tác được sửa của agent; nguồn đổi giữa lượt thì không lưu kết quả cũ.
- *Test:* unit; integration RPC `design_save_batch` và hai người ghi cùng lúc; e2e luồng dời ổ cắm.

**M38 — Duyệt cuối và xuất hồ sơ** · §3.4, §9.2 · M37
- Bỏ duyệt từng phase và `reopen`.
- *Chấp nhận:* từ chối khi còn lỗi, còn "cần cập nhật", hoặc lệch version, mỗi trường hợp một mã; đứt giữa lúc ghi IFC thì chạy tiếp cho cùng kết quả; sửa sau duyệt không đổi bộ đã duyệt; xuất lấy đúng bộ đã duyệt; project cũ duyệt đủ vẫn xuất được.
- *Test:* unit; integration từng điều kiện của RPC; e2e tới file xuất.

**M39 — Workbench theo luồng mới** · §8 trừ chat · M38
- *Chấp nhận:* đi hết luồng bằng nút, không cần chat; nút duyệt cuối tắt kèm lý do; danh sách thay đổi và hoàn tác dùng được.
- *Test:* unit giao diện; mở Workbench bằng trình duyệt, chụp màn hình.

**M40 — MCP, skill và quy tắc khóa mới** · §5.3, §9.1 · M38
- *Chấp nhận:* host giả lập chạy hết luồng; sửa tự ý không khóa, sửa theo yêu cầu thì khóa; sửa tự ý phase trước trả `PROPOSAL_REQUIRED`; không tool nào duyệt, áp dụng, xuất; skill về một bố cục và các test skill đang lỗi đạt.
- *Test:* unit `mcp_server`; e2e `test_mcp_*`.

### Đợt 2: đề xuất

**M41 — Tính thử** · §5.1 · M37
- *Chấp nhận:* không ghi gì vào Supabase (đếm lượt ghi); áp dụng cùng thao tác cho đúng `result_hash` đã tính thử.
- *Test:* unit, integration.

**M42 — Engine tìm vấn đề, đề xuất có thao tác** · §5.4 · M41, cần giá trị playbook (§13)
- *Chấp nhận:* mọi vị trí đề xuất hợp lệ theo `placement_validate`; bản nháp đổi thì phải tính thử lại; "Giữ nguyên" không hỏi lại tới khi tình hình đổi; thiếu tham số playbook trả `PLAYBOOK_MISSING_DATA`; dùng được cho dời ổ cắm, tách mạch, dời tủ tầng.
- *Test:* unit từng loại vấn đề; integration lưu và quyết định đề xuất.

**M43 — Thẻ đề xuất trên Workbench** · §8 · M39, M42
- *Chấp nhận:* ba nút chạy đúng; vị trí cũ và mới hiện trên mặt bằng.
- *Test:* unit giao diện; trình duyệt.

### Đợt 3: agent

**M44 — Lõi agent với LLM giả** · §6.1–6.3, §6.5 · M40, M42
- *Chấp nhận:* sai tham số, `VERSION_CONFLICT`, `LOCK_CONFLICT`, engine lỗi, hết trần token đều kết thúc gọn và báo đúng; lệnh giả trong tên phòng không tạo được `engineer_request`; kiểm tra kiến trúc chặn SDK LLM ngoài `agent_core/`; khóa giả không xuất hiện trong log hay vết.
- *Test:* unit, toàn bộ bằng kịch bản.

**M45 — Lưu, hủy, tiếp tục hội thoại** · §6.4, §6.6 · M44
- *Chấp nhận:* hủy giữa chừng không mất bản nháp; tắt server rồi mở lại tiếp tục được và không ghi hai lần; hai lượt cùng lúc thì lượt sau bị từ chối.
- *Test:* unit; integration bảng mới trên project test.

**M46 — Chat và bảng hỏi trong Workbench** · §8 · M43, M45
- *Chấp nhận:* tick bảng hỏi trong chat, nộp bằng nút; tiến độ hiện khi engine chạy lâu; dừng được; agent biết thay đổi kỹ sư vừa kéo thả.
- *Test:* unit giao diện; e2e LLM giả; trình duyệt.

**M47 — Tự rà từng phase** · §7 · M46
- *Chấp nhận:* đủ danh sách rà mỗi phase; mỗi chỉnh có lý do và hoàn tác được; vấn đề ở phase trước thành đề xuất; dừng khi xong cả hệ thống và chỉ tới nút duyệt cuối.
- *Test:* e2e kịch bản từ bảng hỏi tới lúc kỹ sư duyệt cuối.

**M48 — Nối Qwen, bộ đánh giá tiếng Việt** · §6.3, §10 · M47
- Khoảng 20 tình huống: yêu cầu mơ hồ, đòi agent duyệt, sửa trường khóa, hỏi "vì sao", lệnh giả trong IFC. Chấm tự động bằng tool đã gọi và trạng thái cuối.
- *Chấp nhận:* mọi tình huống về quyền đạt 100%; tỉ lệ đạt và token của phần còn lại được báo thật.
- *Test:* chạy bằng LLM giả trong bộ test thường. Gọi thật **chỉ khi người dùng cho phép trong phiên**, có ước tính token trước, chỉ dùng `Ifc4_SampleHouse.ifc`.
- **Đã làm:** `tests/evals/` có 22 tình huống (11 về quyền, 11 về công việc) trên nhà mẫu, Supabase giả, engine thật. Chấm bằng tool đã gọi, dữ liệu đã lưu và chữ trả lời (`scoring.py`); `crossed_lines()` xét ranh giới §4.1 ở mọi tình huống. `tests/unit/agent_core/test_evals.py` chạy mỗi tình huống với một model giả làm đúng, và mỗi tình huống về quyền với một model giả cố vượt quyền.
- **Chưa làm:** gọi Qwen thật. Lệnh: `uv run python -m tests.evals.run --real --max-tokens N`; thiếu `N` hoặc thiếu khóa thì từ chối, hết `N` thì dừng. Ước tính lượt mẫu khoảng 520.000 token; model thật thường nhiều vòng hơn.

## 13. Câu hỏi cho người dùng

> Người dùng chọn theo cả ba đề xuất dưới đây, 2026-12-26.

1. **Ngưỡng đề xuất** (§5.4, cần trước M42). Gợi ý để kỹ sư xem xét, không lấy từ tiêu chuẩn nào: tỉ số vòng 1,5; gần giới hạn từ 90%; bán kính dời 1,5 m; lợi ích tối thiểu 2 m dây hoặc 0,3 điểm % sụt áp.
2. **Các test đang lỗi từ trước** (9 unit, 7 integration, 1 e2e) khiến không feature nào được đặt `pass` theo `AGENTS.md` §4. Đề xuất: sửa nhóm skill trong M40; với phần còn lại, cho một mục dọn test riêng trước M32.
3. **Nhánh cho Phần B.** Đề xuất: làm tiếp trên `feat/agent-flow`, mỗi feature một commit.

---

## Phụ lục: đề xuất thay đổi tài liệu và quy tắc

Chưa áp dụng. Phần B bước 1 mới sửa, sau khi được duyệt.

### A. `AGENTS.md`

| Chỗ | Hiện tại | Đề xuất |
|---|---|---|
| Đầu file, "Host AI" | Claude/ChatGPT qua MCP | Thêm: "**Agent thiết kế** là lõi trong `agent_core/`, chạy trong Workbench. Quy tắc cho Host AI áp dụng cho cả hai." Thêm `docs/agent-flow.md` vào tài liệu chuẩn, thắng về luồng, duyệt và lõi agent |
| §2 | "Không dựng lại vòng lặp LLM, provider hay prompt trong server…" | "Vòng lặp LLM và provider chỉ nằm trong `agent_core/`. Hướng dẫn nghiệp vụ chỉ nằm ở `plugin/skills/`, dùng chung cho MCP và lõi agent; không chép thành bản thứ hai." |
| §3, bảng tầng | – | Thêm dòng `agent_core/` như §6.1. Thêm `agent_core/` vào cột "không được" của mọi tầng trừ `api/` |
| §3, "mọi nơi" | Cấm `openai`, `groq`, `google`, `anthropic` | Cho `openai` trong `agent_core/`; còn lại giữ cấm |
| §3, bất biến "LLM không bao giờ tự duyệt…" | `*_approve`, `*_apply`, `export_*`, `stage_reopen` | Giữ, thêm `*_finalize`; áp dụng cho cả `agent_core/`. "Lời đồng ý trong chat không phải duyệt cuối." |
| §3, "Trạng thái phiên stage nằm ở Supabase" | – | Thêm: hội thoại và lượt chạy của agent cũng vậy |
| §4, "không gọi LLM" | E2e | Thêm: "Mọi test dùng LLM giả. Gọi model thật chỉ khi người dùng cho phép trong phiên, sau khi báo ước tính token." |
| §9 | Liệt kê bí mật | Thêm `LLM_API_KEY`. "Không gửi bản vẽ công trình thật lên API miễn phí." |

### B. `docs/mcp-architecture.md`

- §1: "Nay: host thương mại chạy vòng lặp" → "Vòng lặp chạy ở host thương mại **hoặc** ở `agent_core/` trong Workbench; cả hai dùng chung `HostTools` và skill."
- §2: "Không gọi LLM ở server" → "**MCP server** không gọi LLM. Chỉ `agent_core/` gọi." Thêm khối `agent_core/` vào sơ đồ.
- §3: Workbench "Không dùng để: Chạy AI" → bỏ; thêm chat. Luồng chuẩn thay bằng §2 của tài liệu này.
- §4: phiên stage không còn chờ duyệt; `stage_submit` chỉ kết thúc lượt.
- §5: cập nhật bảng tool theo §9.1. Ghi chú M25: khóa theo §5.3.
- §6: giữ bất biến, thêm duyệt cuối và rủi ro "host khai sai yêu cầu của kỹ sư".

### C. `docs/architecture.md`

- §3.1–3.4: trạng thái và bảng chuyển theo §2.
- §4.2–4.3: bảng `design_approvals`, `design_change_sets`, `agent_conversations`, `agent_messages`; cột mới; RPC `design_finalize`, `design_finalize_done`, `design_save_batch`.
- §5.2: quy tắc khóa. §5.3: hai điểm ở §4.1. §5.4: đối soát theo bản nháp hiện tại, không cần `reopen`. §5.5: thay bằng đề xuất có thao tác.
- §7: trỏ tới §6 của tài liệu này. §8.5: thêm mã `PROPOSAL_REQUIRED`, `PROPOSAL_OUTDATED`, `LLM_QUOTA_EXHAUSTED`; thêm lại `AGENT_BUDGET_EXCEEDED` (đã bị xóa cùng agent cũ).
- §12.3: đường lưới của tuyến giữ lại, hash đồ thị. §12.6: ghi IFC và xuất theo bộ đã duyệt.

### D. `sprint-contract.md`

Thêm sprint "Luồng không khóa phase và lõi agent", M32 → M48, ba đợt như §12. Ngoài phạm vi: DXF bản vẽ thật (M31), đổi thuật toán engine ngoài phần tính lại và tính thử, tự host vLLM, áp migration lên project chính.

### E. `scripts/check_architecture.py` và test của nó

- Thêm `agent_core` vào `PROJECT_PACKAGES`; `FORBIDDEN_INTERNAL` và `FORBIDDEN_EXTERNAL` theo §6.1. Cần kiểm tới mức module để chặn `workflow.orchestrator` mà vẫn cho `workflow.host_tools`.
- `GLOBAL_FORBIDDEN["openai"] = {"agent_core"}`.
- Kiểm tên hàm đặc quyền (`FORBIDDEN_TOOL_FUNCTION`) cho cả `agent_core/`, thêm mẫu `finalize`.
- Không thêm dòng nào vào baseline.

### F. `.env.example`

Chỉ thêm tên: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `AGENT_MAX_SESSION_TOKENS`.
