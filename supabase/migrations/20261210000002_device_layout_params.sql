-- =====================================================================
-- F040 — Tham số sinh slot ứng viên cho ổ cắm/công tắc (engines/devices/slots.py, docs/architecture.md §10.7)
-- Nhóm tham số mới 'bo_tri'. Giá trị GIẢ ĐỊNH MVP (U1, sprint 3) — 'Cần xác minh'.
-- =====================================================================

alter table tham_so_thiet_ke drop constraint tham_so_thiet_ke_nhom_check;
alter table tham_so_thiet_ke add constraint tham_so_thiet_ke_nhom_check check (nhom in (
  'sut_ap', 'ngan_mach', 'phan_mach', 'tuyen_day', 'du_phong', 'vi_tri_tu', 'lap_day', 'vong_lap', 'bo_tri'));

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('BO_TRI_CONG_TAC_CACH_MEP_CUA_M', 'bo_tri', 0.2, 'm',
   'Khoảng cách từ mép cửa đi tới tâm công tắc (slot công tắc hai bên cửa)', 'Cần xác minh',
   'Giả định MVP: công tắc cạnh khuôn cửa, tâm cách mép cửa 0,2 m (thông lệ thi công nhà ở)'),
  ('BO_TRI_O_CAM_BUOC_M', 'bo_tri', 1.5, 'm',
   'Bước giữa hai slot ổ cắm ứng viên liền nhau dọc một tường', 'Cần xác minh',
   'Giả định MVP: slot ứng viên mỗi 1,5 m dọc tường để Agent chọn'),
  ('BO_TRI_CACH_GOC_M', 'bo_tri', 0.3, 'm',
   'Khoảng cách tối thiểu từ góc tường / mép cửa tới tâm slot ổ cắm', 'Cần xác minh',
   'Giả định MVP: ổ cắm cách góc và mép cửa tối thiểu 0,3 m');
