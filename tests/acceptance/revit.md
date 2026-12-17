# Kiểm tra thủ công: mở model trong Revit (docs/architecture.md §6.3.7)

Không thuộc Definition of Done tự động. Người dùng tự kiểm tra sau khi duyệt stage `devices`.

## Chuẩn bị

1. Chạy luồng Phase 0 → Phase 1 (API hoặc `uv run pytest tests/e2e -k phase1` rồi lấy file từ `tmp_path`),
   duyệt `devices`.
2. Tải working model: `GET /projects/{project_id}/ifc` (bucket `ifc-files`,
   `{project_id}/working/devices-{plan_id}-v{version}.ifc`) và layer riêng
   `{project_id}/layers/devices/{plan_id}-v{version}.ifc`.

## Checklist (Revit 2024+)

- [ ] Mở `working_model.ifc` (Open → IFC) không báo lỗi chặn; kiến trúc gốc hiển thị như file base.
- [ ] Thiết bị (ổ cắm, đèn, công tắc…) xuất hiện đúng tầng (Level) và đúng phòng.
- [ ] Ổ cắm/công tắc nằm sát mặt tường host, đúng cao độ theo `quy_tac_cao_do_lap_dat`
      (ổ cắm 0,4 m, công tắc 1,25 m, đèn ở cao độ trần — giá trị giả định MVP).
- [ ] Chọn một thiết bị → Properties → IFC Parameters thấy `Pset_MVP_Link` (`HostGlobalId`,
      `SpaceGlobalId`) và `Pset_MVP_Design` (`DeviceId`, `LoadClassId`, `PowerW`, `MountingHeightM`).
- [ ] Link riêng `layer_devices.ifc` vào project base: thiết bị trùng vị trí với working model.
- [ ] Mở lại sau khi duyệt lại cùng version: file giống hệt (SHA-256 không đổi).

## Hình thiết bị (M18, §6.5)

Mọi loại có hình, trừ máy (`appliance`) vẫn là khối hộp. Chưa ai kiểm tra trong Revit (2026-12-17).

- [ ] Ổ cắm, công tắc hiện đúng hình sản phẩm, không phải khối hộp (xem ở chế độ Shaded hoặc Realistic).
- [ ] Có màu: mặt trắng, khe cắm đen, đèn báo đỏ ở công tắc bình nóng lạnh, nắp trong ở ổ chống nước.
- [ ] Mặt trước quay về phía phòng; ổ ngoài nhà quay ra ngoài; mặt nạ áp sát mặt tường, không chìm, không hở.
- [ ] Đèn, hộp nối gắn trần áp sát trần, mặt hướng xuống.
- [ ] Tủ nổi có ô kính trong, thấy CB xếp bên trong và chọn được từng CB.
- [ ] Tủ âm tường có cánh nhô khỏi mặt tường 1 cm (CB phía sau bị mặt tường che là bình thường).
- [ ] Chọn từng thiết bị được riêng lẻ dù dùng chung hình.

Ghi kết quả (ngày, phiên bản Revit, ảnh chụp nếu lỗi) vào `session-handoff.md`.
