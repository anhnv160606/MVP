-- =====================================================================
-- F044 — Tham số sinh ứng viên ổ cắm (engines/devices/outlet_candidates.py, docs/architecture.md §10.9)
-- Giá trị GIẢ ĐỊNH MVP — 'Cần xác minh'. Chưa có IFC điện mẫu để đo độ phủ; chỉnh lại khi có.
-- =====================================================================

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('BO_TRI_O_CAM_LUOI_M', 'bo_tri', 0.5, 'm',
   'Bước lưới điểm thử ứng viên ổ cắm dọc tường (gộp điểm gần hơn một bước)', 'Cần xác minh',
   'Giả định MVP: lưới 0,5 m đủ dày để chứa vị trí kỹ sư thường chọn'),
  ('BO_TRI_O_CAM_CACH_MEP_CUA_M', 'bo_tri', 0.15, 'm',
   'Khoảng cách tối thiểu từ mép khuôn cửa đi/cửa sổ thấp tới tâm ổ cắm', 'Cần xác minh',
   'Giả định MVP: 0,15 m (chừa nẹp khuôn cửa)'),
  ('BO_TRI_O_CAM_CACH_THIET_BI_M', 'bo_tri', 0.3, 'm',
   'Khoảng cách tối thiểu từ thiết bị cố định trong kiến trúc tới tâm ổ cắm', 'Cần xác minh',
   'Giả định MVP: 0,3 m'),
  ('BO_TRI_O_CAM_GAN_M', 'bo_tri', 1.0, 'm',
   'Ngưỡng gắn tag "cạnh" (góc, cửa, thiết bị) cho ứng viên ổ cắm', 'Cần xác minh',
   'Giả định MVP: 1,0 m'),
  ('BO_TRI_O_CAM_TOI_DA_MOI_TUONG', 'bo_tri', 6, 'cái',
   'Số ứng viên ổ cắm tối đa mỗi tường đưa cho Agent', 'Cần xác minh',
   'Giả định MVP: 6 (giữ brief gọn)');
