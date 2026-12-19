-- M20: công suất tính toán cho một ổ cắm chưa có công suất (ổ chung, ổ tivi). Người dùng chọn 2026-12-18.
-- Ổ chuyên dụng thiếu công suất lấy công suất của lựa chọn bảng hỏi cùng thiết bị (lua_chon_khao_sat).

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('CONG_SUAT_O_CAM_DON_W', 'phan_mach', 144, 'W',
   'Công suất tính toán của một ổ cắm đơn chưa có công suất', null, 'Cần xác minh',
   'Giả định MVP: 144 W (người dùng chọn 2026-12-18)'),
  ('CONG_SUAT_O_CAM_DOI_W', 'phan_mach', 300, 'W',
   'Công suất tính toán của một ổ cắm đôi chưa có công suất', null, 'Cần xác minh',
   'Giả định MVP: 300 W (người dùng chọn 2026-12-18)')
on conflict (ma_tham_so) do nothing;
