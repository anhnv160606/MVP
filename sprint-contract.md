# Sprint contract — MCP Sprint 1: lát dọc mỏng

> Hợp đồng phạm vi giữa người dùng và coding Agent. Agent **không được** tự mở rộng phạm vi hoặc đổi tiêu chí chấp nhận.
> Hợp đồng của hướng cũ: `git show fdeb9e8:sprint-contract.md`.

| Mục | Giá trị |
|---|---|
| Trạng thái | Đề xuất ngày 2026-12-16; D1–D4 và ngưỡng điểm quyết định 1 người dùng xác nhận ngày 2026-12-22 |
| Feature | M12 → M15 (người dùng duyệt kế hoạch 2026-12-16), M16, M17, M18 (người dùng duyệt kế hoạch 2026-12-17), M19, M20 (người dùng duyệt kế hoạch 2026-12-18), M21 (người dùng duyệt kế hoạch 2026-12-19), M22 (người dùng duyệt kế hoạch 2026-12-21), M23 (người dùng duyệt hướng sửa 2026-12-22), M24 (người dùng duyệt kế hoạch 2026-12-23), M25 (người dùng yêu cầu 2026-12-23), rồi M01 → M02 → M03; M04 rồi các mốc kế tiếp theo kế hoạch (người dùng yêu cầu 2026-12-22, trong lúc chờ điểm quyết định 1); M06–M10 code trong đêm 2026-12-22, test để sau (người dùng yêu cầu 2026-12-22: "code hoàn thiện nốt M6 đến M10", "cứ xong phần code, test để sau cũng được"); M11 (người dùng duyệt kế hoạch 2026-12-22, thực hiện trước M07) |
| Tài liệu gốc | `docs/mcp-architecture.md`, `docs/implementation-plan.md` |

## Mục tiêu

Trả lời một câu hỏi: **Claude có chạy được stage đặt thiết bị cho cả nhà qua MCP và skill, với kỹ sư duyệt ở Workbench, hay không?** Vị trí thiết bị do engine quyết, không phải Claude.

## Trong phạm vi

| Feature | Phải giao |
|---|---|
| M01 | Claude nối được, đọc được trạng thái và thông tin nhà |
| M02 | `stage_start`, `stage_submit`, `stage_cancel`, phiên lưu ở Supabase |
| M12 | Một lượt chạy 4 engine, một bản nháp |
| M13 | Engine thiết bị điện, gồm dàn nóng nối với dàn lạnh |
| M14 | Engine chiếu sáng: tạo đèn, chia nhóm |
| M15 | Engine công tắc, gồm công tắc riêng cho bình nóng lạnh |
| M16 | Tab 3D chỉ xem trong Workbench, mặt cắt ngang kéo được theo cao độ |
| M17 | Nội thất trên mặt bằng 2D vẽ như bản vẽ kiến trúc, ba chế độ hiển thị |
| M18 | Ổ cắm, công tắc, đèn, hộp nối/điểm chờ, cầu dao, tủ điện có hình 3D giống sản phẩm, giống nhau ở tab 3D và trong IFC |
| M19 | Nhận ra thông tầng: không đặt thiết bị gắn trần vào khoảng hở, cảnh báo phần chưa chiếu sáng |
| M20 | Tủ điện và phân mạch chạy bằng engine: kỹ sư đặt tủ tổng, chọn kiểu tủ, bấm chạy |
| M21 | Workbench: tab Sơ đồ SLD bấm được từng phần tử, lớp Phân mạch trên mặt bằng (chỉ xem) |
| M22 | Đi tuyến chạy bằng engine: kỹ sư bấm Chạy, engine chọn trục, đi tuyến, lưu một bản nháp (không LLM) |
| M23 | Đi tuyến trên IFC Revit thật (tường chung, vùng không có IfcSpace, dưới dầm, đi vòng cửa sổ/cột, tường kép); engine gợi ý trục, kỹ sư chọn và khóa; tuyến nét đứt trên mặt bằng; cáp trong 3D |
| M24 | Kỹ sư tự đặt trục đứng trên mặt bằng (kiểm tra, so chiều dài cáp, khóa); engine gợi ý trục cả ở khu không có IfcSpace |
| M25 | Host AI sửa được mọi phần tử như kỹ sư qua MCP; khóa của kỹ sư vẫn chặn; chỗ host sửa tự khóa và ghi nguồn |
| M26 → M30 | Dựng IFC4 từ mặt bằng DXF: đọc và khớp layer, nhận tường/cửa/phòng, dựng IFC4, màn hình Workbench, thang/thông tầng/dầm/trần/nội thất (người dùng duyệt kế hoạch 2026-12-26) |
| M64 | Bộ đánh giá agent tạm thời cho đội dev, chạy được bằng một lệnh (người dùng yêu cầu 2027-01-02) |
| M11 | Form sửa đầy đủ cho tủ, mạch, tuyến, tiết diện ở Workbench; chỗ sửa được khóa, hoàn tác được |
| M03 | Tool đặt thiết bị, skill, e2e bằng client giả lập, kết quả điểm quyết định 1 |

Tiêu chí chấp nhận từng feature: `acceptance_criteria` trong `feature_list.json`.

## Ngoài phạm vi

- M12–M15: công tắc riêng cho đèn sưởi, đèn trang trí, Smart Home, camera và điện nhẹ.
- ~~Bảng hỏi qua chat, phân tủ qua MCP, đi tuyến (M04–M06)~~: người dùng đưa M04 và các mốc kế tiếp vào phạm vi ngày 2026-12-22. Tiêu chí chấp nhận giữ nguyên theo `feature_list.json`.
- ~~ChatGPT, tunnel, đóng gói, MCP App (M08, M09)~~: người dùng đưa vào phạm vi ngày 2026-12-22.
- M16: sửa thiết bị trong 3D, tuyến cáp 3D, cắt đứng hoặc cắt xiên, đo đạc.
- M17: thiết bị điện 3D, xuất IFC/Revit, đổi trình xem 3D.
- M19: ~~đi dây tránh thông tầng~~ (làm ở M24, người dùng yêu cầu 2026-12-23), đèn hắt tường và đèn thả cho thông tầng.
- M18: hình của máy (`appliance`) và đồ gia dụng, mặt bằng 2D, tuyến cáp 3D, family Revit.
- M20: ATS, máy phát, tải ưu tiên, chọn CB/cáp/vỏ tủ (sizing), đi tuyến, form sửa tủ và mạch đầy đủ (M11).
- M21: sửa từ SLD, chọn CB/cáp, tuyến cáp thật.
- M22: phần MCP (thu hẹp `TOOLSETS[routing]`, viết lại skill `design-routing`), chọn trục bằng tay trên mặt bằng trước khi chạy, tự chạy routing sau khi duyệt panels.
- M23: điện nhẹ, nối đất, chống sét (người dùng: làm sau); tuyến feeder từ điểm đấu nối nguồn (chưa có vị trí điểm đấu nối); bổ sung dữ liệu playbook trên project chính.
- M26–M30: bản vẽ thật và bản vẽ lộn xộn (M31, hoãn), DWG, tool MCP cho bước dựng từ DXF, vẽ tường trên Workbench.
- Đổi giao diện Workbench, ngoài M11, M16, M17, M18, M20, M21, M29 và tham số link cần cho `review_url`.
- Áp migration lên Supabase project chính.

## Sprint "Luồng không khóa phase và lõi agent" (người dùng duyệt 2026-12-26)

- **Feature:** T01, rồi M32 → M48, theo ba đợt ở `docs/agent-flow.md` §12: luồng (M32–M40), đề xuất (M41–M43), agent (M44–M48). Làm trên nhánh `feat/agent-flow`, mỗi feature một commit, không push.
- **Ngưỡng đề xuất người dùng đồng ý:** tỉ số vòng 1,5; gần giới hạn từ 90%; bán kính dời 1,5 m; lợi ích tối thiểu 2 m dây hoặc 0,3 điểm % sụt áp. Lưu ở playbook, không ghi cứng.
- **Sửa lõi agent sau khi rà lại (người dùng duyệt 2026-12-27):** M49 → M52, `docs/agent-flow.md` §6.9. Trần token 120.000 mỗi lượt, 500.000 mỗi hội thoại. Gọi Qwen thật vẫn phải xin phép riêng. Thêm M53 (người dùng yêu cầu 2026-12-27): chat báo rõ khi có lỗi và khi agent đang sửa. Thêm M54 → M55 (người dùng yêu cầu 2026-12-27): không tự sang phase mới; sửa lỗi do agent gây ra tối đa 3 lần. Thêm M57 → M56 → M58 → M59 → M60 (người dùng duyệt 2026-12-27, `docs/m56-m60-build-prompt.md`): hướng dẫn theo mã lỗi, báo cảnh báo mới, token và đồng hồ trên chat, ảnh từng phòng cho model, tab Dev; làm trong một phiên, không integration, không gọi model thật. Thêm M61 (người dùng duyệt kế hoạch 2026-12-28): khung chat phóng to, thu gọn, kéo rộng; bỏ "Cách dùng mặt bằng"; nút Duyệt cuối sang cột trái; chỉ sửa giao diện, không integration, không e2e, giữ `in_progress`.
- **Ngoài phạm vi:** bản vẽ DXF thật (M31); đổi thuật toán engine ngoài phần tính lại và tính thử; tự host vLLM; migration lên project chính; gọi Qwen thật khi chưa được phép trong phiên.

## Cần người dùng

- ~~Trả lời D1–D4 và xác nhận ngưỡng của điểm quyết định 1~~: xong 2026-12-22 (giữ mặc định D1–D4, ngưỡng 5/6), ghi trong `docs/implementation-plan.md`.
- Chạy thử bằng tài khoản Claude ở cuối M01 và M03.
