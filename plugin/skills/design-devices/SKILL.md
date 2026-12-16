---
name: design-devices
description: Bố trí đèn, công tắc và thiết bị cố định theo từng phòng bằng MCP electrical-design. Ổ cắm, điều hòa, bình nóng lạnh, quạt hút do engine đặt. Dùng khi stage devices đang chạy, hoặc khi kỹ sư yêu cầu thêm, dời, sửa đèn, công tắc, thiết bị cố định.
---

# Đặt thiết bị (stage devices)

Đọc quy tắc chung trong skill `electrical-design` trước.

`stage_start` đã cho engine đặt ổ cắm, điều hòa, bình nóng lạnh, quạt hút. **Không đặt và không sửa** các loại đó; kỹ sư chỉnh chúng trên mặt bằng.

Trong brief, `rooms` có cột `lights` (số đèn đã tính) và `requirements` (chỉ đếm tải từ bảng hỏi). Phòng có requirements = 0 (phòng khách, gian thờ...) VẪN cần đèn, công tắc. Chỉ bỏ phòng có lights = 0 VÀ requirements = 0.

## Với mỗi phòng

1. `devices_get_room_brief(space_id)`.
2. `placement_upsert_room(space_id, items, request_id)` MỘT lần cho cả phòng:
   - Đèn: mỗi slot L* một item `{"type":"light","slot":"L1"}`.
   - Công tắc: slot S* cạnh cửa ra vào chính; `ctl` mặc định là mọi đèn trong lần lưu.
   - Thiết bị cố định có trong `requirements` (bếp từ, máy bơm...): `{"type":"appliance","name":"Bếp từ","wall":"W2@1.20","tc":..,"req":..}`. Điểm chờ tự sinh.
   - Không gửi item `outlet`, điều hòa, bình nóng lạnh, quạt hút; chúng tự được giữ khi lưu phòng.
   - Thiết bị trong `ifc_equipment` đã có điểm chờ.
   - `name` là tên ngắn, không ghi số thứ tự.
3. Có issue thì sửa rồi lưu lại phòng đó với `request_id` mới.

Phòng đã có thiết bị khóa (`locked`): giữ nguyên item đó, cùng id và cùng vị trí. Sửa nhỏ một thiết bị: `placement_modify_draft`.

Xong mọi phòng: `stage_submit`. Báo version, số thiết bị theo loại, cảnh báo còn lại và các yêu cầu engine không đặt được (`REQUIREMENT_UNPLACED`) để kỹ sư tự đặt.
