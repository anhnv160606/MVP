# Checklist thử trên trình duyệt (khoảng 10 phút)

Dành cho người dùng, kiểm các tiêu chí không tự động kiểm được của M07, M16, M17, M18, M21.
Ghi kết quả vào cột cuối (Đạt / Không đạt + một dòng mô tả), rồi báo lại cho Agent.

**Chuẩn bị (1 phút):** chạy Workbench (`uv run uvicorn api.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1`, mở `http://127.0.0.1:8000`) và MCP (`uv run electrical-mcp serve`). Chọn project đã có `ctr_tran_gia_hop_ky_thuat.ifc` với bản nháp devices và panels. Nếu có, chọn thêm một project `Ifc4_SampleHouse.ifc`.

## M07: Workbench cho luồng MCP

| # | Làm | Thấy | Kết quả |
|---|---|---|---|
| 1 | Thu cửa sổ trình duyệt còn khoảng 900 px, đặt cạnh cửa sổ chat | Thanh trên, cột trái và mặt bằng không chồng lên nhau, không có thanh cuộn ngang, nút bấm được | |
| 2 | Trong Claude: `stage_start` một stage, rồi nhìn Workbench (không bấm tải lại) | Trong khoảng 3 giây có dải "Phiên … đang mở trong chat" và nút **Hủy phiên** | |
| 3 | Bảo Claude sửa nhỏ một đèn hoặc công tắc | Bản nháp mới hiện ra (version tăng) mà không cần tải lại trang | |
| 4 | Bảo Claude `stage_submit`, bấm `review_url` nó đưa | Mở đúng project và stage, dải trên nói "Mở từ chat: … bản nháp vN" | |
| 5 | Mở phiên mới rồi bấm **Hủy phiên** trên Workbench | Dải phiên mất; Claude gọi tool của stage thì nhận `no_open_session` | |
| 6 | Đọc lướt toàn trang | Không còn chữ "Agent", ô feedback hay nút của vòng lặp Agent cũ; mục "Kết nối Claude" chỉ có đoạn chữ ngắn và lệnh | |

## M16: Trình xem 3D có mặt cắt

| # | Làm | Thấy | Kết quả |
|---|---|---|---|
| 1 | Tab **3D**, bấm một nút tầng | Cảnh cắt ở cao độ của tầng đó; thanh trượt, ô số và nhãn cùng giá trị | |
| 2 | Kéo thanh trượt, rồi gõ một số vào ô, rồi kéo mũi tên trong cảnh | Ba chỗ luôn khớp nhau, cảnh cắt theo | |
| 3 | So một tầng ở 3D với mặt bằng 2D cùng tầng | Tường và thiết bị cùng vị trí; thiết bị đúng cao độ (đèn ở trần, ổ cắm thấp) | |
| 4 | Mở DevTools, tab Network, tải lại | Không có yêu cầu nào ra ngoài `127.0.0.1:8000` | |
| 5 | Đổi sang project khác khi 3D đang tải, rồi quay lại project cũ | Không hiện nhầm model; lần mở lại nhanh hơn (cache) | |

## M17: Nội thất 2D, nút Kiến trúc, thu gọn công cụ

| # | Làm | Thấy | Kết quả |
|---|---|---|---|
| 1 | Mặt bằng `ctr_tran_gia_hop_ky_thuat.ifc`, bật **Kiến trúc** | Nhận ra giường, bàn ghế, bàn ăn, bếp, chậu rửa, lavabo, bồn cầu, sen tắm, máy giặt; hệ điện ẩn | |
| 2 | Bấm **Kiến trúc** lần nữa | Về bản vẽ điện: nội thất xám nhạt, thiết bị nổi bật | |
| 3 | Sau khi bật/tắt Kiến trúc, bật tắt từng lớp ở dải chip | Lớp bật tắt được, không bị chế độ ghi đè | |
| 4 | Thu nhỏ hết cỡ | Nội thất chỉ còn đường bao, trang không ì | |
| 5 | Bấm chọn, bật **Kéo thả** dời một thiết bị, **Thêm thiết bị** | Cả ba vẫn chạy như trước | |
| 6 | Mở `Ifc4_SampleHouse.ifc` | Nội thất có nét | |
| 7 | Bấm **Thu gọn** cạnh **Vừa khung**, tải lại trang, bấm lại | Chỉ còn hàng chọn tầng, bản vẽ cao hơn; tải lại vẫn thu gọn; mở lại thì lớp đang bật giữ nguyên | |

## M18: Hình 3D thiết bị điện

| # | Làm | Thấy | Kết quả |
|---|---|---|---|
| 1 | Tab **3D**, xoay quanh một phòng có ổ cắm, công tắc, đèn | Mỗi loại nhận ra được; lưng áp tường, mặt trước quay vào phòng; đèn áp trần | |
| 2 | Nhìn dàn nóng hoặc thiết bị ngoài nhà | Mặt quay ra ngoài | |
| 3 | Nhìn tủ điện | Thiết bị bảo vệ nằm gọn trong tủ | |
| 4 | Xem màu sau khi tải lại | Màu thiết bị vẫn còn | |

Bước mở IFC trong Revit đã bỏ (người dùng không có Revit, quyết định 2026-12-17).

## M21: Tab SLD và lớp phân mạch

| # | Làm | Thấy | Kết quả |
|---|---|---|---|
| 1 | Tab **Sơ đồ SLD**, trang cây tủ | Dải theo tầng, cột theo phòng; cáp trục có màu, không cắt qua hộp tủ | |
| 2 | Bấm đúp một tủ | Mở SLD của tủ: thanh cái ngang, mạch dọc, thẻ giá trị, cụm RCD khung nét đứt | |
| 3 | Bấm một mạch, bấm **Xem trên mặt bằng** | Hiện thông tin chỉ đọc; chuyển tầng, chọn và zoom vào mạch | |
| 4 | Mặt bằng, lớp **Phân mạch** | Cung nối thiết bị theo chuỗi, mũi tên về tủ cùng tầng, nhãn tủ/C số, màu không đổi khi tải lại | |
| 5 | Bấm một mạch trên mặt bằng | Mạch khác mờ, thiết bị của mạch nổi bật | |
| 6 | Chuyển chế độ **Kiến trúc** | Lớp phân mạch ẩn | |
