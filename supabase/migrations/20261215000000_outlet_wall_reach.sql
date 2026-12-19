-- F046 (docs/architecture.md §10.10): khe hở tối đa nội thất – mặt tường để tìm tường tựa (đặt ổ theo
-- nội thất), tách khỏi BO_TRI_O_CAM_SAT_TUONG_M (0,4 m, giờ chỉ dùng để chặn ổ đặt sau nội thất).
-- Lý do: kệ TV ctr.ifc kê cách mặt tường ~1,0 m → khong_sat_tuong, không có ổ TV (quyết định người dùng
-- 2026-12-15). Thiếu tham số này engine dùng lại BO_TRI_O_CAM_SAT_TUONG_M kèm ghi chú PLAYBOOK_MISSING_DATA.

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M', 'bo_tri', 1.2, 'm',
   'Khe hở tối đa giữa cạnh nội thất và mặt tường để đặt ổ theo nội thất trên tường đó (nội thất kê cách tường vẫn có ổ)',
   null, 'Cần xác minh',
   'Giả định MVP: 1,2 m (người dùng chọn tham số riêng 2026-12-15; kệ TV ctr.ifc cách tường ~1,0 m)')
on conflict (ma_tham_so) do nothing;
