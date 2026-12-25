# PRODUCT — Yêu cầu sản phẩm MVP

> Tài liệu này nói **sản phẩm phải làm gì**. Cách làm (tầng, contract, schema) nằm ở `docs/mcp-architecture.md` và `docs/architecture.md`. Khi hai tài liệu mâu thuẫn về hành vi người dùng thấy được, hỏi người dùng trước khi code.

## 1. Tầm nhìn

Kỹ sư điện tải file IFC kiến trúc của một **nhà phố 2–5 tầng** lên Workbench, rồi trò chuyện với **Claude hoặc ChatGPT**. Trợ lý AI đó dùng MCP server và skill của dự án để thiết kế toàn bộ hệ thống điện hạ áp trong nhà: đặt thiết bị, chia mạch vào tủ, đi tuyến cáp, chọn cáp và thiết bị đóng cắt, rồi xuất **file IFC4 hoàn chỉnh mở được trong Revit**, kèm SLD, bảng tính cáp và bảng khối lượng.

Kỹ sư luôn là người quyết định cuối cùng: AI đề xuất, kỹ sư duyệt từng giai đoạn, và có thể quay lại sửa giai đoạn trước bất kỳ lúc nào.

## 2. Người dùng

| Vai trò | Nhu cầu |
|---|---|
| **Kỹ sư điện** (người dùng chính) | Rút ngắn thời gian thiết kế; kiểm soát mọi quyết định; xem được lý do và số liệu tính toán; sửa tay khi cần. |
| **Chủ dự án / người không chuyên** | Theo dõi tiến trình pipeline; tải hồ sơ đầu ra. |

MVP chỉ có **một người dùng cục bộ**, không đăng nhập. Người dùng tự có tài khoản Claude hoặc ChatGPT.

Trong tài liệu này "AI" là host thương mại gọi tool qua MCP; hệ thống không tự gọi LLM.

## 3. Luồng sử dụng chính

Trò chuyện trong Claude/ChatGPT; xem, sửa và **duyệt trong Workbench** (`docs/mcp-architecture.md` §3).

1. Tạo project, tải IFC4 kiến trúc lên Workbench. Chỉ có mặt bằng 2D thì tải DXF, kiểm tra và bổ sung chiều cao, hệ thống dựng IFC4 (M26–M30, đang làm).
2. Trả lời bảng hỏi (nhu cầu thiết bị theo phòng, điều hòa, nóng lạnh, bơm…, **nguồn cấp 1 pha/3 pha**): AI hỏi trong chat và điền nháp, kỹ sư kiểm tra rồi nộp.
3. **Phase 1:** AI đặt thiết bị → kỹ sư xem, sửa, duyệt.
4. **Phase 2:** AI chia tải vào tủ, phân mạch, cân pha, nhóm chống dòng rò, chọn vị trí tủ → xem **SLD sơ bộ** → sửa, duyệt.
5. **Phase 3a:** hệ thống đi tuyến cáp 3D (AI chọn trục đứng) → xem, sửa, duyệt.
6. **Phase 3b:** hệ thống tự chọn CB, cáp, kiểm tra sụt áp và ngắn mạch, chọn RCCB, tủ, ống/máng → xem **SLD hoàn chỉnh** và kết quả kiểm tra → sửa, duyệt.
7. Xuất hồ sơ: IFC4, SLD (SVG), `cable_schedule.csv`, `boq.csv`.
8. Bất kỳ lúc nào: **mở lại** một giai đoạn đã duyệt, sửa, duyệt lại; các giai đoạn sau được **chạy lại phần bị ảnh hưởng**, giữ nguyên chỗ kỹ sư đã chỉnh tay.

## 4. Yêu cầu chức năng

Mã `PR-xx` dùng để truy vết từ `feature_list.json` và test.

### 4.1 Project và dữ liệu đầu vào

| Mã | Yêu cầu |
|---|---|
| PR-01 | Tạo project bằng tên và một file IFC4 kiến trúc. File không phải IFC4, không có tầng hoặc không có phòng bị từ chối kèm thông báo tiếng Việt rõ lý do. |
| PR-02 | Hệ thống tóm tắt công trình: số tầng, cao độ, danh sách phòng theo loại, có trần hay không, hộp kỹ thuật. |
| PR-03 | Bảng hỏi sinh theo nhóm phòng; cho phép thêm thiết bị tùy chỉnh (tên, công suất, số pha, có cần mạch riêng). |
| PR-04 | Bảng hỏi bắt buộc hỏi nguồn cấp (1 pha / 3 pha; hệ nối đất nếu biết). |
| PR-05 | Tạo project từ mặt bằng DXF: máy nhận tường, cửa, phòng; kỹ sư kiểm tra trên hình đè lên bản gốc, xác nhận hoặc tự nhập chiều cao; hệ thống dựng IFC4 rồi đi theo PR-01 (quyết định người dùng 2026-12-26, `docs/dxf-import-plan.md`). |

### 4.2 Phase 1 — Đặt thiết bị

| Mã | Yêu cầu |
|---|---|
| PR-10 | AI đề xuất loại, số lượng, vị trí thiết bị cho từng phòng theo bảng hỏi và playbook. |
| PR-11 | Mỗi đề xuất có lý do và mã quy tắc playbook. |
| PR-12 | Kiểm tra tự động: nằm trong phòng, gắn đúng tường/trần, không trùng cửa, khoảng cách tối thiểu, cao độ. |
| PR-13 | Kỹ sư sửa vị trí/loại, xóa, thêm thiết bị; chỗ sửa tay được khóa. |
| PR-14 | Duyệt → thiết bị xuất hiện trong IFC (layer thiết bị). |

### 4.3 Phase 2 — Tủ điện và SLD sơ bộ

| Mã | Yêu cầu |
|---|---|
| PR-20 | Tổng hợp tải theo tầng, nhóm, phòng; tâm tải. Thiếu số liệu thì báo rõ, không đoán. |
| PR-21 | Đề xuất cây tủ theo 3 kiểu: tập trung, theo tầng, theo nhóm dịch vụ; AI chọn kiểu và giải thích. |
| PR-22 | Phân mạch: chiếu sáng, ổ cắm, mạch riêng cho tải lớn; tuân giới hạn điểm/công suất của playbook. |
| PR-23 | Tính công suất tính toán và dòng thiết kế Ib cho mạch và tuyến trục. |
| PR-24 | Cân pha khi nguồn 3 pha; cảnh báo khi lệch vượt ngưỡng. |
| PR-25 | Gom nhóm mạch cần chống dòng rò (yêu cầu IΔn/loại), **chưa chọn thiết bị**. |
| PR-26 | Đề xuất vị trí tủ trên tường, tránh phòng cấm, cửa, va chạm; đưa nhiều phương án có điểm. |
| PR-27 | SLD sơ bộ: tên mạch, công suất, Ib, pha, nhóm RCD; **không** có thông số CB/cáp. |
| PR-28 | Kỹ sư sửa (chuyển thiết bị giữa mạch, gộp/tách mạch, đổi pha, đổi vị trí tủ) rồi duyệt. |

### 4.4 Phase 3 — Tuyến, cáp, thiết bị đóng cắt

| Mã | Yêu cầu |
|---|---|
| PR-30 | Đi tuyến trục từ tủ tổng tới tủ tầng qua trục đứng; AI chọn trục trong các ứng viên. |
| PR-31 | Đi tuyến mạch nhánh 3D theo hình học thật (trần, tường), đi nối tiếp qua thiết bị, có chiều dài và dự phòng. |
| PR-32 | Gán ống luồn riêng từng mạch; gom máng khi nhiều mạch đi chung. |
| PR-33 | Kỹ sư sửa tuyến ở mức: đổi trục, đổi thứ tự thiết bị, thêm điểm bắt buộc đi qua; rồi duyệt. |
| PR-34 | Tự xác định phương pháp lắp đặt và hệ số giảm dòng. |
| PR-35 | Chọn In và tiết diện theo Ib ≤ In ≤ Iz; kiểm tra sụt áp cộng dồn; kiểm tra ngắn mạch (khả năng cắt, cắt tức thời, chịu nhiệt); tự tăng tiết diện tới khi đạt. |
| PR-36 | Không giải được (ví dụ sụt áp) → AI **đề xuất** quay lại giai đoạn trước với lý do; kỹ sư chấp nhận hoặc từ chối. |
| PR-37 | Chọn RCCB/RCBO, CB tổng, tủ (có dự phòng module), kích thước ống/máng. |
| PR-38 | SLD hoàn chỉnh: CB, RCCB, cáp, chiều dài, ΔU%, Ik, tủ. |
| PR-39 | Kỹ sư xem từng bước tính của một mạch (công thức đã thế số); thay catalog tay; duyệt. |

### 4.5 Đầu ra

| Mã | Yêu cầu |
|---|---|
| PR-40 | IFC4 gộp: kiến trúc gốc + thiết bị + tủ + CB + cáp + ống/máng + mạch; **mở được trong Revit**, phần tử đúng tầng, xem được thuộc tính. |
| PR-41 | SLD SVG mỗi tủ + cây tủ. |
| PR-42 | `cable_schedule.csv`: mỗi tuyến một dòng với Ib, In, Iz, tiết diện, chiều dài, ΔU%, Ik, trạng thái kiểm tra. |
| PR-43 | `boq.csv`: khối lượng thiết bị, tủ, thiết bị đóng cắt, cáp (m), ống/máng (m), phụ kiện; có chia theo tầng. |
| PR-44 | CSV mở đúng tiếng Việt trong Excel. |

### 4.6 Duyệt, lịch sử, rollback

| Mã | Yêu cầu |
|---|---|
| PR-50 | Mỗi giai đoạn chỉ sang giai đoạn sau khi kỹ sư duyệt; AI không tự duyệt. |
| PR-51 | Không duyệt được khi còn lỗi mức "error". |
| PR-52 | Mọi lần lưu/sửa là một phiên bản mới; xem được lịch sử và khôi phục phiên bản cũ. |
| PR-53 | Mở lại giai đoạn đã duyệt → các giai đoạn sau bị đánh dấu "cần cập nhật". |
| PR-54 | Sau khi duyệt lại, giai đoạn sau chỉ tính lại phần bị ảnh hưởng, giữ chỗ chỉnh tay, báo rõ xung đột. |

### 4.7 Giao diện (tối giản)

| Mã | Yêu cầu |
|---|---|
| PR-60 | Thấy tiến trình 6 giai đoạn và trạng thái từng giai đoạn. |
| PR-61 | Trao đổi với AI trong Claude/ChatGPT. Workbench cập nhật khi AI lưu bản nháp, cho gửi phản hồi và hủy phiên stage. |
| PR-62 | Xem bảng kết quả, danh sách lỗi/cảnh báo, SLD; sửa bằng form; duyệt; xử lý đề xuất của AI; tải file. |
| PR-63 | Giao diện tiếng Việt. Có trình xem 3D chỉ để xem, mặt cắt ngang kéo được theo cao độ (quyết định người dùng 2026-12-17). |
| PR-64 | Mặt bằng 2D vẽ nội thất như bản vẽ kiến trúc, có nút bật/tắt Kiến trúc và nút thu gọn công cụ, chip lớp để xem bản vẽ lớn hơn (quyết định người dùng 2026-12-23). |

### 4.8 Kết nối AI

| Mã | Yêu cầu |
|---|---|
| PR-70 | Cài MCP và skill vào Claude Code, Claude Desktop, ChatGPT theo hướng dẫn, không sửa code. |
| PR-71 | Mỗi bản nháp AI nộp kèm link mở đúng project và stage trong Workbench. |
| PR-72 | AI không có cách nào được hệ thống cung cấp để duyệt, áp dụng, mở lại stage hay xuất. |
| PR-73 | Đóng chat hoặc đổi host giữa chừng vẫn làm tiếp được từ trạng thái đã lưu. |
| PR-74 | Khi nối ChatGPT từ xa, chỉ MCP ra Internet và có xác thực; Workbench luôn cục bộ. |

## 5. Yêu cầu phi chức năng

| Mã | Yêu cầu (mục tiêu MVP) |
|---|---|
| NF-01 | Server chạy local; dữ liệu trên Supabase của dự án. Nội dung AI đọc qua tool (tên phòng, thiết bị, kết quả tính) được gửi tới nhà cung cấp host AI; file IFC thì không. |
| NF-02 | Kết quả tính toán tái lập được: cùng đầu vào + cùng playbook → cùng kết quả. |
| NF-03 | Mọi số liệu kỹ thuật truy được về playbook; giá trị chưa phê duyệt được đánh dấu trên SLD và CSV. |
| NF-04 | Nhà 5 tầng (~60 phòng, ~400 thiết bị): đi tuyến + sizing < 2 phút trên laptop phổ thông (mục tiêu, đo bằng benchmark). |
| NF-05 | Không mất dữ liệu khi tắt ứng dụng giữa chừng; mở lại tiếp tục được. |
| NF-06 | Không lộ khóa API/Supabase ra log, giao diện hay file xuất. |

## 6. Ngoài phạm vi MVP

Trạm biến áp riêng, máy phát, ATS, điện mặt trời; điện nhẹ; chống sét và nối đất chi tiết; phối hợp va chạm với hệ MEP khác; nhiều người dùng, đăng nhập, deploy cloud; sửa thiết kế trong trình xem 3D, chỉnh hình học trên giao diện; xuất bản vẽ 2D (DWG/PDF); đọc DWG, PDF hay ảnh quét; dự toán giá.

## 7. Tiêu chí thành công của MVP

1. Trên ít nhất **2 file IFC nhà phố mẫu** (3 tầng và 5 tầng), pipeline chạy từ upload tới xuất hồ sơ, kỹ sư chỉ cần sửa tay dưới 20 % số mạch.
2. File IFC xuất ra mở được trong Revit với cáp, ống/máng, tủ đúng tầng.
3. Kỹ sư điện kiểm tra ngẫu nhiên 10 mạch: số liệu Ib, In, tiết diện, ΔU khớp tính tay (sai số < 2 %).
4. Một lần rollback từ Phase 3 về Phase 1 và duyệt lại không làm mất chỉnh tay ở các mạch không bị ảnh hưởng.
