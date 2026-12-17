-- M19: nhận ra thông tầng theo vùng trần. Lỗ sàn nhỏ hơn mức này (ống kỹ thuật, hộp gen) không coi là
-- thông tầng. Thiếu tham số này engine coi mọi lỗ sàn là thông tầng.

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('THONG_TANG_DIEN_TICH_TOI_THIEU_M2', 'bo_tri', 0.5, 'm2',
   'Diện tích lỗ sàn tối thiểu để coi là thông tầng (không đặt thiết bị gắn trần ở đó)',
   null, 'Cần xác minh',
   'Giả định MVP: 0,5 m² (lớn hơn hộp gen nhà phố, nhỏ hơn mọi thông tầng/giếng trời)')
on conflict (ma_tham_so) do nothing;
