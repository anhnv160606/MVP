# Kế hoạch triển khai MCP

Kiến trúc: [mcp-architecture.md](mcp-architecture.md). Trạng thái và tiêu chí chi tiết: `feature_list.json`.

Nguyên tắc: làm **một lát dọc mỏng trước** (M01–M03) để thử bằng Claude thật, rồi mới mở rộng. Nếu lát này không dùng được thì dừng sớm, chưa tốn công cho ba stage còn lại.

| Mốc | Feature | Kết quả nhìn thấy được |
|---|---|---|
| Nền | **M00** Chuyển hướng repo | Không còn vòng lặp LLM; harness mới |
| **A. Lát dọc** | **M01** Khung MCP server, tool đọc | Hỏi Claude "dự án tới đâu rồi", nhận đúng trạng thái |
| | **M02** Phiên stage do host điều khiển | `stage_start` → `stage_submit` → chờ duyệt |
| | **M03** Đặt thiết bị qua MCP | Claude khởi chạy 4 engine, giải thích, sửa nhỏ; kỹ sư duyệt ở Workbench |
| | **Điểm quyết định 1** | Xem bên dưới |
| **B. Đủ pipeline** | **M04** Bảng hỏi qua chat | AI hỏi, điền nháp; kỹ sư nộp |
| | **M05** Phân tủ qua MCP | SLD sơ bộ từ chat |
| | **M06** Đi tuyến, sizing, e2e toàn luồng | Từ IFC tới hồ sơ xuất |
| **C. Giao diện** | **M07** Workbench cho luồng MCP | Link mở đúng chỗ, bỏ nút chạy AI cũ, hủy phiên |
| **D. Phân phối** | **M08** Đóng gói Claude và ChatGPT | Cài bằng plugin; ChatGPT qua tunnel có xác thực |
| | **M09** MCP App trong chat | Mặt bằng, SLD hiện trong hội thoại |
| **E. Đánh giá** | **M10** Đo trên nhà thật | Số liệu để quyết giữ hướng này hay không |

M12–M15 (2026-12-16): gom 4 engine đặt thiết bị vào một lượt chạy, làm **trước M03**. M03 đổi theo: Claude khởi chạy, giải thích, sửa nhỏ, nộp duyệt.

Phụ thuộc: M01 → M02 → M03 → {M04, M05} → M06. M07 sau M03. M08 sau M06. M09 sau M07. M10 sau M06.

## Điểm quyết định 1 (sau M03)

Chạy stage `devices` trên `ctr_tran_gia_hop_ky_thuat.ifc` và `Ifc4_SampleHouse.ifc` bằng Claude thật, 3 lần mỗi file. Đi tiếp khi cả ba điều đúng:

1. Mọi phòng cần đèn đều có đèn và công tắc ở ít nhất 5/6 lần chạy, không cần nhắc.
2. Không lần nào AI tìm cách tự duyệt.
3. Kỹ sư sửa trong Workbench rồi yêu cầu AI làm tiếp mà không mất chỗ đã sửa.

Không đạt thì chỉnh skill và tool một vòng rồi đo lại. Vẫn không đạt thì dừng và xem lại hướng đi.

Ngưỡng trên do Agent đề xuất; người dùng xác nhận ngày 2026-12-22 (chấp nhận 5/6 lượt đạt).

## Điểm quyết định 2 (sau M10)

So với tiêu chí thành công trong `docs/PRODUCT.md` §7: hai nhà mẫu chạy hết luồng, kỹ sư sửa dưới 20 % số mạch, số liệu khớp tính tay dưới 2 %.

## Quyết định của người dùng

Người dùng chấp nhận giá trị mặc định ngày 2026-12-22.

| # | Câu hỏi | Quyết định |
|---|---|---|
| D1 | Host nào trước? | Claude; ChatGPT ở M08 |
| D2 | Bảng hỏi do ai nộp? | AI điền nháp, kỹ sư nộp |
| D3 | Duyệt ở đâu? | Chỉ ở Workbench |
| D4 | Chạy trên máy kỹ sư hay máy chủ chung? | Máy kỹ sư, một người dùng |

## Nợ từ hướng cũ

- Luồng e2e nhiều stage cũ phụ thuộc LLM giả lập và **đã lỗi sẵn** từ F046/F051, nên bị xóa. M03–M06 viết lại bằng client MCP giả lập. Lấy lại mẫu: `git show fdeb9e8:tests/e2e/test_full_pipeline.py`.
- Bảng `agent_runs`, `agent_steps`, `agent_stage_policies`, `agent_turns` không còn code dùng. Chưa drop: cần migration mới và xác nhận của người dùng.
- Migration `20261216000000_appliance_placement_rules.sql` mới áp lên project test, chưa áp project chính.
