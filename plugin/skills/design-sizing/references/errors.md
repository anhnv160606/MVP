# Hướng dẫn xử lý theo mã lỗi: chọn cáp, CB, vỏ tủ, ống và máng (stage sizing)

Tra bằng tool `issue_guide(codes)`, chỉ nhận về mục được hỏi. Đây là bản duy nhất: `SKILL.md` không chép lại.
Số liệu lấy từ `message`, `data` của lỗi hoặc từ tool, không lấy từ file này.

## VOLTAGE_DROP_EXCEEDED
- Nguyên nhân: sụt áp cộng dồn (`du_total_pct`) vượt giới hạn (`limit_pct`). Engine đã tự tăng tiết diện hết mức được phép, nên lỗi còn lại là do cáp bị khóa hoặc cỡ lớn nhất vẫn không đạt.
- Đọc trước: `sizing_get_draft(project_id, section="unresolved")`, tìm mục của tuyến này.
- Ở đó có `locked_fields`: cáp đang bị khóa. Khóa của bạn thì `unlock` để engine chọn lại, hoặc chọn cáp lớn hơn có trong `draft_get_form`. Khóa của kỹ sư thì nêu tiết diện cần và hỏi kỹ sư có mở khóa không.
- Ở đó là `VOLTAGE_DROP_UNRESOLVABLE`: theo mục của mã đó.
- `du_upstream_pct` chiếm phần lớn: nguyên nhân ở feeder phía trước, xem feeder trước khi sửa mạch.
- Bạn vừa chọn cáp nhỏ hơn: trả lại cáp cũ.

## VOLTAGE_DROP_UNRESOLVABLE
- Nguyên nhân: tiết diện lớn nhất được phép (`max_phase_mm2`) vẫn không đạt. Đổi cáp không giúp được: tuyến quá dài hoặc tải quá lớn.
- Cách sửa nằm ở giai đoạn trước: tách mạch, dời ổ cắm, dời tủ. Không tự làm: `proposal_find(project_id)` tính thử, có thì `proposal_present`.
- Vừa dời thiết bị ra xa theo ý bạn: trả về chỗ cũ.
- Không có phương án: báo kỹ sư mạch nào, sụt áp bao nhiêu so với giới hạn. Không đổi giới hạn, không chọn cáp ngoài mức tối đa.

## VOLTAGE_DROP_NEAR_LIMIT
- Nguyên nhân: sụt áp đạt nhưng sát giới hạn (`voltage_drop_pct`, `limit_pct`). Là cảnh báo.
- `proposal_find(project_id)` để xem tách mạch hay dời ổ cắm có lợi không; có thì `proposal_present`.
- Không có phương án đáng nêu thì chỉ báo số liệu.

## OVERLOAD_COORDINATION_FAILED
- Nguyên nhân: dòng tải, CB và khả năng mang dòng của cáp không phối hợp được.
- Đọc trước: `sizing_explain_entity(project_id, entity_type, entity_id)`.
- `check = missing_line`: tuyến có đường đi nhưng không chọn được cáp, CB; `data.cause` nói vì sao. Là `PLAYBOOK_MISSING_DATA` thì theo mã đó; không có cỡ đủ lớn thì cần tách mạch (`proposal_find(project_id)`).
- Cáp hoặc CB vừa chọn tay: trả về lựa chọn cũ, hoặc chọn cặp khác có trong `draft_get_form`.
- Khóa của kỹ sư gây lỗi: nêu `ib_a`, `in_a`, `iz_a` và hỏi kỹ sư.
- Nhóm RCD (`entity_type = rcd_group`): không có RCCB đủ dòng cho nhóm. Chia nhỏ nhóm RCD là việc của giai đoạn tủ điện: đề nghị kỹ sư trước.

## BREAKING_CAPACITY_INSUFFICIENT
- Nguyên nhân: khả năng cắt của CB (`breaking_capacity_ka`) nhỏ hơn dòng ngắn mạch lớn nhất tại tủ (`ik_max_ka`). Engine đã tự tìm CB cắt cao hơn trong catalog.
- CB đang bị khóa: khóa của bạn thì `unlock` hoặc chọn CB khác trong `draft_get_form`; của kỹ sư thì hỏi.
- Không khóa: catalog không có CB đủ khả năng cắt, hoặc CB thiếu số liệu này. Báo kỹ sư hai số để bổ sung catalog hoặc kiểm lại dòng ngắn mạch của nguồn. Không sửa số liệu nguồn.

## DISCONNECTION_NOT_ASSURED
- Nguyên nhân: khi có sự cố chạm đất, bảo vệ không chắc sẽ tự cắt.
- Đọc trước: `sizing_get_draft(project_id, section="unresolved")` và `sizing_explain_entity(project_id, entity_type, entity_id)`.
- Có `ra_ohm` (hệ TT) và `idn_a` trống: tuyến chưa có RCD. Đưa mạch vào nhóm RCD ở giai đoạn tủ điện.
- Có `ra_ohm` và `touch_voltage_v` vượt: cần RCD nhạy hơn hoặc tiếp địa tốt hơn. Kỹ sư quyết.
- Có `ia_a`: dòng ngắn mạch cuối tuyến không đủ làm CB cắt tức thời. Đổi CB có đường cong nhạy hơn, hoặc cáp lớn hơn, trong lựa chọn của `draft_get_form`. Engine không tự đổi đường cong.
- Nhóm RCD chưa có thiết bị phù hợp: catalog thiếu loại cần; báo `required_idn_ma` và `required_type`.
- Bạn chỉ tự đổi CB, cáp của giai đoạn sizing. Sửa nhóm RCD khi đang ở sizing phải chờ kỹ sư đồng ý. Không bỏ RCD để hết lỗi.

## THERMAL_WITHSTAND_FAILED
- Nguyên nhân: cáp không chịu được năng lượng CB cho qua khi ngắn mạch (`phase_mm2`, `i2t_a2s`).
- Chọn cáp lớn hơn, hoặc CB cho qua ít năng lượng hơn, trong lựa chọn của `draft_get_form`. Cáp bạn đã khóa thì `unlock` trước.
- Khóa của kỹ sư, hoặc catalog không còn cỡ phù hợp: báo kỹ sư.

## SELECTIVITY_NOT_MET
- Nguyên nhân: CB phía trên (`in_a`) chưa đủ lớn so với CB lớn nhất phía dưới (cần `required_in_a`), nên sự cố một mạch có thể cắt cả tủ. Là cảnh báo.
- Engine đã thử tăng CB phía trên; không được vì cáp, catalog hoặc khóa.
- CB của bạn đang khóa thì `unlock`. Không thì nêu cảnh báo và hai số cho kỹ sư; đừng giảm CB phía dưới xuống dưới dòng tải.

## CABINET_NOT_FOUND
- Nguyên nhân: không có vỏ tủ đủ chỗ. `check = modules`: vỏ đang chọn có `modules_available`, cần `modules_required`. `check = missing_cabinet`: chưa chọn được vỏ hoặc CB tổng, lý do trong `message`.
- Vỏ tủ chọn tay quá nhỏ: chọn vỏ lớn hơn trong `draft_get_form` (`entity_type` là `panel`); khóa của kỹ sư thì hỏi.
- Catalog không có vỏ đủ lớn: tách bớt mạch sang tủ khác hoặc bổ sung catalog. Cả hai cần kỹ sư quyết.

## CONTAINMENT_OVERFILL
- Nguyên nhân: ống hoặc máng chứa quá nhiều cáp (`fill_pct` so với `fill_limit_pct`), hoặc chưa chọn được cỡ (`check = missing_size`).
- Đọc trước: `sizing_get_draft(project_id, section="containment_sizings")`. Id của máng dùng chung đổi khi tuyến đổi, nên đọc lại trước khi sửa.
- Cỡ chọn tay quá nhỏ: chọn cỡ lớn hơn trong `draft_get_form` (`entity_type` là `containment`), hoặc `unlock` khóa của bạn để engine chọn lại.
- Hết cỡ trong catalog: đổi loại ống sang máng ở giai đoạn đi tuyến (`kind` của containment), hoặc bổ sung catalog. Nêu cho kỹ sư chọn.
