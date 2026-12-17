# Sprint contract — MCP Sprint 1: lát dọc mỏng

> Hợp đồng phạm vi giữa người dùng và coding Agent. Agent **không được** tự mở rộng phạm vi hoặc đổi tiêu chí chấp nhận.
> Hợp đồng của hướng cũ: `git show fdeb9e8:sprint-contract.md`.

| Mục | Giá trị |
|---|---|
| Trạng thái | **Đề xuất ngày 2026-12-16, chờ người dùng xác nhận** |
| Feature | M16 (người dùng duyệt kế hoạch 2026-12-17), M01 → M02 → M03 đúng thứ tự |
| Tài liệu gốc | `docs/mcp-architecture.md`, `docs/implementation-plan.md` |

## Mục tiêu

Trả lời một câu hỏi: **Claude có đặt được thiết bị cho cả nhà qua MCP và skill, với kỹ sư duyệt ở Workbench, hay không?**

## Trong phạm vi

| Feature | Phải giao |
|---|---|
| M01 | Claude nối được, đọc được trạng thái và thông tin nhà |
| M02 | `stage_start`, `stage_submit`, `stage_cancel`, phiên lưu ở Supabase |
| M16 | Tab 3D chỉ xem trong Workbench, mặt cắt ngang kéo được theo cao độ |
| M03 | Tool đặt thiết bị, skill, e2e bằng client giả lập, kết quả điểm quyết định 1 |

Tiêu chí chấp nhận từng feature: `acceptance_criteria` trong `feature_list.json`.

## Ngoài phạm vi

- Bảng hỏi qua chat, phân tủ, đi tuyến (M04–M06). Trong sprint này kỹ sư điền bảng hỏi ở Workbench như hiện nay.
- ChatGPT, tunnel, đóng gói, MCP App (M08, M09).
- M16: sửa thiết bị trong 3D, tuyến cáp 3D, cắt đứng hoặc cắt xiên, đo đạc.
- Đổi giao diện Workbench, ngoài M16 và tham số link cần cho `review_url`.
- Áp migration lên Supabase project chính.

## Cần người dùng

- Trả lời D1–D4 và xác nhận ngưỡng của điểm quyết định 1 trong `docs/implementation-plan.md`.
- Chạy thử bằng tài khoản Claude ở cuối M01 và M03.
