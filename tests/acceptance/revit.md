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

Ghi kết quả (ngày, phiên bản Revit, ảnh chụp nếu lỗi) vào `session-handoff.md`.
