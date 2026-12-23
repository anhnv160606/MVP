# Báo cáo chạy thử: lỗi và ảnh hưởng

Cập nhật 2026-12-23. Theo dõi lỗi tìm được khi kỹ sư dùng thử hệ thống thiết kế điện qua AI (Claude) và Workbench.

## 1. Tóm tắt

**Đã chạy thử hai lượt, cả hai đều đi hết luồng** bảng hỏi → thiết bị → tủ điện → đi tuyến → chọn cáp/CB → xuất hồ sơ.

| Lượt | Cách dùng | Công trình | Ghi chú |
|---|---|---|---|
| 1 | Claude Desktop (chat) + Workbench | Nhà mẫu 1 tầng, 76 m², 1 pha TN-C-S | Xong luồng sau khoảng 55 phút, 66 lần gọi tool, 3 lần lỗi tool. Kỹ sư sửa tay 1/6 mạch (16,7 %, dưới ngưỡng 20 %). |
| 2 | Claude Code + Workbench | IFC lớn, nhà nối đất TT | Người dùng chạy và gửi lại danh sách lỗi. |

**Số lỗi:** 7 nặng, 17 vừa, 9 nhẹ, 2 đã sửa, 4 vướng mắc cài đặt. Lỗi lượt 2 nào trùng với lượt 1 thì đã gộp vào một mục, ghi "(Lượt 1, 2)" hoặc nêu cả hai tình huống.

**Ba vấn đề cần ưu tiên:**

1. **AI báo "đã sửa" nhưng hệ thống không lưu thay đổi** (N1). Kỹ sư tin lời AI và duyệt một bản khác với ý mình. Lỗi này làm mất niềm tin vào toàn bộ phần "AI sửa nhỏ".
2. **Chỉnh tay của kỹ sư bị mất mà không báo** (N2). Đây là cam kết cốt lõi của sản phẩm ("chỉnh tay được giữ khi chạy lại").
3. **Kết quả thiếu nhưng vẫn báo "0 lỗi"** (N3, N4). Nhà nối đất TT thiếu RCD; tải khai báo như điều hòa, tủ lạnh rơi mất. Kỹ sư dễ duyệt nhầm.

Cách đọc: **Nặng** là sai kết quả hoặc mất dữ liệu mà kỹ sư khó tự phát hiện, hoặc kỹ sư không tự làm được việc chính. **Vừa** là có cách vòng, nhưng tốn công hoặc dễ nhầm. **Nhẹ** là khó chịu, chưa gây sai.

## 2. Lỗi nặng

### N1. AI sửa bản nháp, server báo "ok" nhưng không lưu thay đổi
- **Lỗi:** Kỹ sư nhờ AI tách hai mạch ổ cắm ra hai RCD riêng. Tool trả "ok" 3 lần và tạo 3 version mới, nhưng các version này không có thay đổi nào. Lượt 2 gặp lại khi **đổi tên công tắc** và khi **thêm mạch đèn vào nhóm RCD**.
- **Ở đâu:** Phần sửa bản nháp tủ điện phía server. Sau mỗi lần sửa, server tự gom lại nhóm RCD theo playbook và ghi đè đúng chỗ AI vừa sửa. Chỉ giữ được thay đổi nếu kỹ sư đã khóa trường đó. Code: `_regroup_rcd()` trong `tools/phase2/panel_drafts.py`. Phần đổi tên công tắc chưa xác định chỗ.
- **Ảnh hưởng:** AI nói với kỹ sư "đã thêm RCD" trong khi chưa có. Kỹ sư duyệt một bản khác điều mình yêu cầu, và chỉ phát hiện nếu tự soi lại từng nhóm RCD.
- **Hướng sửa:** Thay đổi vừa làm phải được giữ khi server tính lại. Nếu không áp dụng được thì trả lỗi rõ ràng, không trả "ok". Thêm test: AI tách RCD thì bản nháp mới có thêm một nhóm.

### N2. Chỉnh tay đã duyệt bị mất khi chạy lại bước đi tuyến, không báo
- **Lỗi:** Kỹ sư đã chỉnh và duyệt thứ tự đi dây "công tắc trước bình nóng lạnh". Sau đó tủ điện thay đổi, bước đi tuyến chạy lại và bỏ mất thứ tự đó mà không cảnh báo. (Lượt 2.)
- **Ở đâu:** Đối soát lại bước đi tuyến khi bước trước (tủ điện) thay đổi. Chưa xác định chỗ trong code.
- **Ảnh hưởng:** Vi phạm cam kết "chỉnh tay được giữ khi chạy lại". Bản vẽ thi công có thể sai thứ tự đấu nối mà kỹ sư không biết.
- **Hướng sửa:** Giữ phần chỉnh tay còn áp dụng được. Phần nào không còn áp dụng được (mạch đã đổi) thì liệt kê ra cho kỹ sư xem lại, không bỏ âm thầm.

### N3. Nhà nối đất TT thiếu RCD cho mạch đèn, kẹt ở bước chọn cáp
- **Lỗi:** Bước chia mạch không xét hệ nối đất, nên mạch đèn không có RCD. Nhà TT phải có RCD để cắt sự cố, nên đến bước chọn cáp/CB thì không đạt điều kiện cắt sự cố. Kỹ sư phải tự thêm RCD mới qua được. (Lượt 2.)
- **Ở đâu:** Engine chia mạch và gom RCD (`engines/circuits/rcd_groups.py`), cùng quy tắc RCD trong playbook (`quy_tac_bao_ve_dong_ro`).
- **Ảnh hưởng:** Nhà TT, loại phổ biến ở nhà phố, không đi hết luồng nếu kỹ sư không biết tự sửa. Nếu kỹ sư bỏ qua cảnh báo thì có rủi ro an toàn điện.
- **Hướng sửa:** Khi nối đất là TT, mọi mạch phải nằm trong một nhóm RCD. Lấy quy tắc từ playbook, có test riêng cho nhà TT.

### N4. Tải khai báo trong bảng hỏi rơi mất, các bước sau vẫn báo "0 lỗi"
- **Lỗi:** Bảng hỏi khai 1 điều hòa và 1 tủ lạnh, nhưng bước thiết bị không đặt hai tải này:
  - **Điều hòa:** engine cho là trần thấp, không đủ chiều cao lắp.
  - **Tủ lạnh:** file kiến trúc không vẽ tủ lạnh.

  Hệ thống chỉ ghi một cảnh báo, lẫn giữa 11 cảnh báo khác. Kỹ sư duyệt, rồi bước tủ điện báo "0 lỗi" mà vẫn thiếu mạch điều hòa. (Lượt 1.)
- **Ở đâu:** Engine đặt thiết bị (`engines/devices/appliance_plan.py`) và màn hình duyệt của Workbench.
- **Ảnh hưởng:** Thiếu mạch cho tải lớn, nên tính tải tổng, chọn CB tổng và cáp nguồn đều sai. Phải mở lại bước thiết bị và thêm tay.
- **Hướng sửa:**
  - Hiện riêng dòng "Tải khai báo chưa đặt được (N)" ở đầu màn hình duyệt, và bắt kỹ sư xác nhận trước khi duyệt.
  - Trần thấp thì vẫn đặt điều hòa ở chỗ cao nhất có thể, kèm cảnh báo.
  - Tải không có vị trí trong IFC thì đặt ở vị trí mặc định trong phòng đã khai.

### N5. Workbench không sửa được CB và cáp ở bước chọn cáp/CB
- **Lỗi:** Muốn đổi CB điều hòa từ 6 A lên 10 A nhưng form sửa không có trường phù hợp. Ô chọn mạch chỉ hiện mã UUID, không hiện tên mạch, và phải gõ tay mã catalog. Lượt 1 phải sửa bằng cách gọi API trực tiếp.
- **Ở đâu:** Form "Sửa draft" của Workbench (`api/static/app.js`). Form này dùng chung cho mọi bước nên không biết các trường lồng nhau `protection.catalog_id` và `cable.catalog_id` của bước chọn cáp.
- **Ảnh hưởng:** Kỹ sư không tự sửa được kết quả chọn thiết bị, một việc thường xuyên. Phía AI thì không có công cụ sửa bước này, nên không có đường nào cho kỹ sư.
- **Hướng sửa:** Form riêng cho bước chọn cáp: chọn mạch theo tên, chọn CB hoặc cáp từ danh sách catalog đã lọc theo mạch.

### N6. Điểm chờ tự sinh nằm ngoài tường khi kỹ sư thêm thiết bị bằng tay
- **Lỗi:** Kỹ sư thêm điều hòa trên tường ngoài, hệ thống tự sinh điểm chờ cấp điện ở phía bên kia tường, tức ngoài nhà. (Lượt 1.)
- **Ở đâu:** Sinh điểm chờ cho thiết bị (`engines/terminals/points.py`). Nghi là hướng tường bị lấy ngược.
- **Ảnh hưởng:** Bản nháp có lỗi, không duyệt được. Kỹ sư phải tự tìm và sửa tọa độ điểm chờ.
- **Hướng sửa:** Kiểm hướng khi sinh điểm chờ. Thêm test cho thiết bị gắn tường ngoài.

### N7. Thêm thiết bị bằng tay bị chặn vì playbook thiếu dữ liệu
- **Lỗi:** Chọn loại "Ổ cắm tủ lạnh" thì báo thiếu quy tắc cao độ điểm chờ, và không duyệt được. Form vẫn cho chọn loại này mà không báo trước. (Lượt 1.)
- **Ở đâu:** Dữ liệu playbook, loại `ĐIỂM-018`.
- **Ảnh hưởng:** Không thêm được tủ lạnh có mạch riêng. Kỹ sư phải bỏ thiết bị và cắm chung ổ thường.
- **Hướng sửa:**
  - Bổ sung dữ liệu vào playbook, và rà các loại khác xem còn thiếu không.
  - Form ẩn hoặc cảnh báo những loại còn thiếu quy tắc.

## 3. Lỗi vừa

| Mã | Lỗi | Ở đâu | Ảnh hưởng | Hướng sửa |
|---|---|---|---|---|
| V1 | Với file IFC lớn, bước bắt đầu một giai đoạn mất khoảng 6 phút, còn Claude Code ngắt ở phút thứ 5. Gọi lại thì nhận đúng phiên cũ, nên không hỏng dữ liệu. (Lượt 2) | Tool `stage_start`, xử lý IFC lớn | Kỹ sư thấy lỗi hết giờ, phải bảo AI gọi lại | Trả về ngay rồi chạy nền, AI hỏi tiến độ. Hoặc tăng tốc phần đọc IFC. |
| V2 | Không có cáp nguồn từ công tơ vào tủ tổng: file IFC không có điểm đấu nối, hệ thống chỉ cảnh báo. (Lượt 1, 2) | Đi tuyến, chọn cáp | Thiếu cáp nguồn trong hồ sơ và khối lượng; sụt áp toàn tuyến chưa tính đoạn này | Hỏi chiều dài và cách đi cáp nguồn trong bảng hỏi, hoặc cho kỹ sư nhập. |
| V3 | Đọc bản nháp đi tuyến trả khoảng 70 KB cho 5 tuyến. (Lượt 2) | Tool `routing_get_draft` | Làm đầy khung chat của AI; nhà nhiều tuyến dễ vượt giới hạn | Trả bản tóm tắt mặc định, chi tiết khi hỏi từng tuyến. |
| V4 | Nộp bảng hỏi khi thiếu hệ nối đất vẫn được duyệt, không có cảnh báo. Đến bước tủ điện mới lộ ra. (Lượt 1) | Nộp bảng hỏi (`tools/phase0/questionnaire_submit.py`), Workbench | Thiếu dữ liệu nguồn cấp ở các bước sau | Cảnh báo rõ khi chưa xác định được nguồn cấp. Cần quyết định: chặn nộp hay chỉ cảnh báo. |
| V5 | Thêm điều hòa bằng tay không sinh dàn nóng, dù bảng hỏi ghi dàn nóng đặt ở sân thượng. (Lượt 1) | Bước thiết bị | Thiếu đoạn cáp lên dàn nóng | Gợi ý hoặc tự thêm dàn nóng theo câu trả lời bảng hỏi. |
| V6 | AI hỏi lại câu đã có trong bảng hỏi (vị trí dàn nóng), rồi gợi ý nộp lại bảng hỏi. Nộp lại lúc đó sẽ làm mất hiệu lực bản nháp thiết bị. (Lượt 1) | Thông tin hệ thống đưa cho AI ở bước thiết bị, và hướng dẫn (skill) cho AI | Kỹ sư làm lại việc thừa, có thể phải làm lại cả bước thiết bị | Đưa câu trả lời đã nộp vào thông tin cho AI. Skill dặn không gợi ý nộp lại khi bước sau đã có nháp. |
| V7 | CB điều hòa chọn 6 A cho dòng 5,63 A, tức 94 % định mức. AI phải tự đề nghị nâng lên. (Lượt 1) | Engine chọn CB, playbook | CB dễ nhảy khi máy nén khởi động | Thêm tham số dự phòng cho tải động cơ trong playbook. |
| V8 | AI không có công cụ tra catalog, phải đoán mã CB (`MCB-1P-10A`) theo cách đặt tên. (Lượt 1) | Bộ tool cho AI | Lần này đoán đúng, nhưng có thể đoán sai | Thêm tool chỉ đọc để tra catalog. |
| V9 | Lưu bản nháp không đổi gì vẫn tạo version mới (4 version rỗng liên tiếp). (Lượt 1) | Lưu bản nháp | Lịch sử rối; che giấu lỗi N1 | Không tạo version khi không có thay đổi, báo "không có thay đổi". |
| V10 | Đọc bản nháp tủ điện báo `INVALID_TRANSITION` giữa các lần sửa của AI. (Lượt 1) | Phiên làm việc của từng bước | AI phải mở lại phiên, tốn lượt gọi | Kiểm log quanh lúc xảy ra. |
| V11 | Khung xem mặt bằng trong Claude Desktop không cập nhật: khung bên vẫn hiện hình bước cũ. (Lượt 1) | Khung xem trong chat (`mcp_server/viewer.html`) | Kỹ sư xem nhầm hình cũ | Vẽ lại khi có kết quả mới; có nút chọn bước ngay trong khung. |
| V12 | Nộp bảng hỏi thành công mà không có thông báo, không hiện số bản. (Lượt 1) | Workbench | Kỹ sư không biết đã nộp được chưa | Báo "Đã nộp bảng hỏi bản N", kèm số pha, nối đất, nguồn cấp. |
| V13 | Khi AI chỉ mở bước chọn cáp để đọc rồi đóng lại, hệ thống ghi lỗi `NO_DRAFT_SAVED`. Claude hiện "1 failed", và Workbench giữ mãi ô đỏ "Lỗi gần nhất". (Lượt 1) | Tool `stage_submit`, Workbench | Kỹ sư tưởng có lỗi | Đóng phiên chỉ đọc thì không coi là lỗi; ô đỏ tự ẩn khi bước đã ổn. |
| V14 | Muốn thêm thiết bị sau khi đã duyệt: nút "Thêm thiết bị" xám mà không giải thích, còn nút "Mở lại" nằm khuất dưới cột trái. (Lượt 1) | Workbench | Kỹ sư không biết cách sửa | Nhắc "Đã duyệt, bấm Mở lại để sửa" và đặt nút Mở lại ngay đó. |
| V15 | Thiết bị tự đặt chưa hợp lý: công tắc bình nóng lạnh cách bình khoảng 4,5 m; một công tắc có tọa độ có thể nằm ngoài tường (chưa kiểm). (Lượt 1) | Engine đặt thiết bị | Kỹ sư phải sửa tay | Rà quy tắc đặt công tắc cho tải riêng. |
| V16 | Đường dẫn bảng hỏi mở nhầm tab Mặt bằng. Với file lớn, form bảng hỏi chờ hơn 80 giây chưa hiện. (Lượt 2) | Workbench | Kỹ sư tưởng hỏng | Mở đúng tab; hiện trạng thái đang tải; tăng tốc đọc mẫu bảng hỏi. |
| V17 | Lời giải thích của bước chọn cáp ghi "204 A so với 60 A → KHÔNG đạt", trong khi lý do thật là thiếu RCD. (Lượt 2) | `sizing_explain_entity` | AI và kỹ sư hiểu sai nguyên nhân, sửa sai chỗ | Khi không đạt điều kiện cắt sự cố, nêu rõ là thiếu RCD và cách sửa. |

## 4. Lỗi nhẹ

| Mã | Lỗi | Ở đâu | Ảnh hưởng |
|---|---|---|---|
| L1 | Hai nhóm RCD trùng tên "RCD1". (Lượt 2) | Đặt tên nhóm RCD | Khó phân biệt trên sơ đồ và khi trao đổi với AI. |
| L2 | Lỗi khi nộp bảng hỏi chỉ hiện ở Nhật ký cuối trang, không chỉ ra câu nào thiếu. | Workbench | Kỹ sư phải tự tìm câu thiếu. |
| L3 | Nghi vấn, chưa kiểm: AI lưu số pha dạng số, form so với chuỗi, nên nút "1 pha" có thể không hiện là đã chọn. | Form bảng hỏi | Kỹ sư thấy như chưa chọn. |
| L4 | Tên công trình tự điền là "Project Number", vốn là chữ mẫu trong file kiến trúc. | Đọc IFC | Tên sai trên hồ sơ nếu không sửa. |
| L5 | Dòng "Chưa rõ: 17" ở bảng hỏi dễ hiểu nhầm là lỗi. | Workbench | Kỹ sư lo không cần thiết. |
| L6 | Ổ cắm trong sảnh mang tên "Ổ cắm phòng khách". | Đặt tên thiết bị | Nhầm khi đọc phân mạch. |
| L7 | Mỗi lần lưu tạo một version mới (v1 → v7), kỹ sư không hiểu vì sao số version nhảy. | Workbench | Khó theo dõi. |
| L8 | Nhật ký Workbench bị ngập dòng "Có thay đổi từ chat hoặc tab khác" (hơn 20 dòng). | Workbench | Che mất thông báo quan trọng. |
| L9 | API đọc bản nháp bỏ qua bộ lọc `entity_ids`. | Workbench API | Trả thừa dữ liệu. |

## 5. Đã sửa

| Mã | Lỗi | Sửa |
|---|---|---|
| F1 | Mở lại bảng hỏi đã nộp thì mất số pha và hệ nối đất, nên lần nộp sau bị lỗi hoặc âm thầm bỏ hệ nối đất. | Form nạp lại hai câu này từ bản đã nộp, có test (commit f571d63). |
| F2 | Cài vào Claude Desktop bản Microsoft Store thì ghi cấu hình sai chỗ. | Script cài tìm đúng thư mục (commit f571d63). |

### Sửa ngày 2026-12-23 (nhánh `feature/m03-m07`, cần chạy thử lại để xác nhận)

| Mã | Đã sửa | Cách kiểm ở lượt thử sau |
|---|---|---|
| N1 | Sửa RCD của mạch và đổi tên thiết bị được giữ lại trong bản nháp | Nhờ AI đổi tên công tắc, chuyển mạch sang RCD khác, đọc lại |
| N2 | Chạy lại đi tuyến giữ thứ tự thiết bị, điểm via kỹ sư đã sửa; báo `LOCK_CONFLICT` khi không giữ được | Sửa thứ tự rồi chạy lại routing |
| N3 | Hệ TT: mọi mạch cuối qua RCD 30 mA (quy tắc playbook `RCD-HE-TT`) | Nhà TT qua được bước chọn cáp |
| N4 | Trần thấp: engine hạ máy và cảnh báo `PLACEMENT_ASSUMED`; máy `chi_ifc` không có trong IFC được đặt tạm; Workbench hỏi xác nhận trước khi duyệt | Xem ô "Cần chú ý" ở bước thiết bị |
| N5 | Form sửa CB/cáp ở bước chọn cáp (M11) | Workbench, bước sizing |
| N6 | Điểm chờ của thiết bị trên tường ngoài nằm phía trong phòng | Thêm điều hòa trên tường ngoài |
| N7 | Bổ sung cao độ điểm chờ cho 10 loại; form ghi rõ loại còn thiếu | Thêm "Ổ cắm tủ lạnh" |
| V1 | `stage_start` quá 4 phút trả `status=running`; gọi lại thì nối vào đúng lượt đang chạy | IFC lớn |
| V3 | `routing_get_draft` mặc định không trả tọa độ đoạn | Đọc nháp đi tuyến |
| V4, V12 | Nộp bảng hỏi hiện "Đã nộp bản N" kèm số pha, nối đất, nguồn; thiếu thì cảnh báo | Nộp bảng hỏi |
| V5 | Điều hòa kỹ sư thêm tay chưa có dàn nóng → cảnh báo `OUTDOOR_UNIT_MISSING`; chạy lại bước thiết bị thì engine đặt dàn nóng | Thêm điều hòa bằng tay |
| V6 | Brief bước thiết bị kèm câu trả lời bảng hỏi; skill dặn không hỏi lại, không gợi ý nộp lại | Hỏi về dàn nóng |
| V7 | Mạch điều hòa, bơm, giặt sấy: CB tối thiểu 16 A (playbook `in_toi_thieu_a`) | CB điều hòa ≥ 16 A |
| V8 | Tool chỉ đọc `sizing_query_catalog` | Nhờ AI tra CB |
| V9, L7 | Sửa không đổi gì thì không tạo version mới | Lịch sử version |
| V10 | `*_get_draft` đọc được khi bước đang `in_review` (sửa theo góp ý không cần mở phiên) | AI sửa rồi đọc lại |
| V11 | Khung xem trong chat có nút chọn bước và nút làm mới | Claude Desktop |
| V13 | Phiên chỉ đọc đóng lại trả `ok` kèm thông tin `NO_DRAFT_SAVED`, không còn ô đỏ | Mở bước sizing chỉ để đọc |
| V14 | Nút thêm thiết bị xám có lời nhắc và nút "Mở lại để sửa" ngay cạnh | Sau khi duyệt |
| V16 | Link bảng hỏi mở đúng tab, hiện "đang tải" | Link `stage=questionnaire` |
| V17 | Giải thích bước 9 nói rõ thiếu RCD ở hệ TT | `sizing_explain_entity` |
| L1 | Tên nhóm RCD không trùng | Panels |
| L2 | Lỗi nộp bảng hỏi hiện ngay trên form | Nộp thiếu câu |
| L3 | Nút số pha hiện đúng dù AI lưu dạng số | Bảng hỏi |
| L4 | Bỏ tên mẫu "Project Number", lấy LongName | Tạo project |
| L5 | Ghi chú "mục chưa xác nhận không chặn việc nộp" | Bảng hỏi |
| L6 | Lớp ổ cắm chung đổi tên "Ổ cắm chung" (trước là "Ổ cắm phòng khách") | Tên ổ ở hành lang |
| L8 | Nhật ký gộp dòng trùng "(×n)", giữ 200 dòng | Workbench |
| L9 | API đọc nháp lọc theo `entity_ids` | API |
| S1–S3 | `docs/try-it.md` mục 3.1: thoát hẳn từ khay, mục Skills đổi chỗ (bỏ qua được), dùng Chat | Cài lại theo hướng dẫn |
| Lag | Dùng chung bộ đọc IFC giữa các request; một request cho mọi mục nháp của một bước; mặt bằng đã dựng giữ trong RAM | So thời gian mở tab với lượt 2 |

Chưa sửa, cần quyết định: **V2** (cáp nguồn từ công tơ: hỏi chiều dài trong bảng hỏi hay để kỹ sư nhập, và biểu diễn tuyến không có hình học), **V4** (chặn hay chỉ cảnh báo: hiện chỉ cảnh báo), **S4**. **V15:** công tắc bình nóng lạnh đặt ngoài cửa WC là đúng quy tắc `outside_door` (thông lệ không đặt công tắc trong phòng tắm); tọa độ công tắc nghi ngoài tường chưa tái hiện được.

### Lượt 3 (2026-12-23, ctr.ifc, project "nha mau 2") — chưa sửa

| Mã | Lỗi | Ở đâu | Trạng thái |
|---|---|---|---|
| T1 | Bảng hỏi tự điền "bếp gas" từ IFC trong khi nhà dùng bếp từ; câu này không nằm trong danh sách AI phải hỏi nên lọt qua | Kiểm kê IFC điền sẵn phiếu (`ifc_engine/inventory.py`, quy tắc điền sẵn) | Chưa sửa |
| T2 | Máy giặt có trong IFC (tầng 1) và khai trong bảng hỏi (ban công): engine đặt ổ cho cả hai | Gộp trùng thiết bị IFC với bảng hỏi | Chưa sửa |
| T3 | Ổ máy giặt cao 1,2 m gắn vào lan can cao 0,5 m (lơ lửng), đè lên dàn nóng | Engine chọn vật chủ không kiểm chiều cao tường | Chưa sửa |
| T4 | Ban công 3,4 m² chứa 4 dàn nóng cùng máy giặt, máy sấy | Engine dàn nóng không kiểm sức chứa | Chưa sửa |
| T5 | Cầu thang không đèn và công tắc (IFC không có IfcSpace cầu thang); phòng khách tầng 2 không được chiếu sáng | Phụ thuộc IfcSpace | Chưa sửa |
| T6 | Công tắc WC tầng 2 nằm trong phòng; 4 công tắc không ở phía tay nắm cửa | Quy tắc công tắc (V15) | Chưa sửa |
| T7 | Engine báo 0 lỗi dù có các chỗ sai như T3, T4 | Kiểm tra hình học | Chưa sửa |
| T8 | AI không xóa được câu trả lời đã nộp, chỉ ghi đè | `questionnaire_save_draft` | Chưa sửa |
| T9 | Vị trí dàn nóng chỉ có một câu chung cho cả nhà, không theo phòng; engine không đọc ghi chú phòng | Phiếu khảo sát, engine dàn nóng | Chưa sửa |
| T10 | IFC không có phòng sân thượng/tầng mái nên không gán được thiết bị và dàn nóng ở đó | Phụ thuộc IfcSpace | Chưa sửa |
| T11 | Câu hãng vật tư không có lựa chọn "mặc định của playbook" | Phiếu khảo sát | Chưa sửa |
| T12 | Bước thiết bị với ctr.ifc mất khoảng 7 phút | Hiệu năng engine | Chưa sửa |
| T13 | Server tắt giữa lúc engine chạy thì phiên kẹt "running" không có nháp; gọi lại `stage_start` không tự chạy lại | `HostTools.stage_start` | Chưa sửa |
| T14 | Workbench không có chức năng xóa project | Workbench | Chưa sửa |
| T15 | Server vẫn dựng mặt bằng cho project đã xóa, chiếm CPU | Workbench | Chưa sửa |
| D1 | Workbench không tự tải lại khi AI lưu nháp bảng hỏi | WebSocket | **Đã sửa** (a7e08d9) |
| D2 | Bấm Tạo project nhiều lần lúc đang tải IFC sinh project trùng | Workbench | **Đã sửa** (a7e08d9) |
| D3 | Trên Windows, client hết giờ cắt kết nối làm MCP server ngừng nhận kết nối (WinError 64) dù engine vẫn chạy | `mcp_server/cli.py`, `scripts/start_local.py` | **Đã sửa** (a8a65fb, SelectorEventLoop) |

Đã kiểm ở lượt 3: V11 (khung xem trong chat có nút bước, tầng), V6 (AI không hỏi lại), V1 một phần (trả `running` sau 4 phút; lượt chạy lại sau sửa D3 chưa thử).

## 6. Vướng mắc cài đặt và sản phẩm

| Mã | Vướng mắc | Ghi chú |
|---|---|---|
| S1 | Đóng rồi mở lại Claude Desktop vẫn không thấy server. | App vẫn chạy dưới khay hệ thống, phải chọn Quit hẳn. Cần ghi vào hướng dẫn. |
| S2 | Hướng dẫn nói vào menu Developer và mục Skills, nhưng bản Claude Desktop đang dùng không có hai mục này. | Sửa hướng dẫn theo bản thực tế. |
| S3 | Người dùng mở nhầm chế độ Code thay vì Chat. | Ghi rõ trong hướng dẫn. |
| S4 | Kỹ sư không dùng VS Code thì cài và kết nối khó: phải có mã nguồn, cài `uv`, chạy server bằng tay. | **Vấn đề sản phẩm, cần leader quyết.** Hướng đề xuất: server chạy online, đăng nhập OAuth, gói skill phát cho cả tổ chức. Thay đổi này đụng các nguyên tắc kiến trúc hiện tại. |

## 7. Đề xuất thứ tự sửa

1. **Đợt 1, tính đúng và không mất dữ liệu:** N1, N2, N3, V9, V17. Mỗi lỗi kèm test tái hiện đúng tình huống đã gặp.
2. **Đợt 2, kỹ sư tự làm được:** N4, N5, N6, N7, V4, V14, V12, V13.
3. **Đợt 3, file lớn và trải nghiệm AI:** V1, V3, V6, V8, V11, V16.
4. **Đợt 4:** các lỗi vừa và nhẹ còn lại, cùng hướng dẫn cài đặt (S1–S3).
5. **Cần quyết định:** cách phân phối cho kỹ sư (S4); chặn hay chỉ cảnh báo khi thiếu dữ liệu nguồn cấp (V4).

Sau đợt 1 và 2, chạy lại hai lượt thử trên cùng hai file IFC để so sánh.

## 8. Số đo lượt 1 (để đối chiếu)

| Chỉ số | Kết quả | Ngưỡng |
|---|---|---|
| Đi hết luồng | Có | Có |
| Mạch kỹ sư phải sửa | 1/6 (16,7 %) | < 20 % |
| Lỗi tool / tổng lượt gọi | 3/66 | Không đặt ngưỡng |
| Thời gian tool chạy / cả phiên | 257 giây / khoảng 55 phút | Không đặt ngưỡng |
| Lệch so với tính tay | Chưa có. Kỹ sư cần điền file `data/measurements/…-handcalc.csv` | < 2 % |
