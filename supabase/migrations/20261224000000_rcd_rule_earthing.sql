-- N3 (báo cáo chạy thử 2026-12-23): nhà nối đất TT kẹt ở bước chọn cáp vì mạch đèn không có RCD.
-- Ở hệ TT, CB không bảo đảm tự cắt khi chạm vỏ (dòng sự cố nhỏ do điện trở nối đất), nên mọi mạch
-- cần RCD. Quy tắc RCD nay có thể gắn với một hệ nối đất; NULL = mọi hệ (giữ nguyên quy tắc cũ).

alter table quy_tac_bao_ve_dong_ro
  add column if not exists he_noi_dat text
    check (he_noi_dat is null or he_noi_dat in ('TT', 'TN-C-S', 'TN-S'));

-- Ưu tiên 15: thắng quy tắc "không cần RCD" của chiếu sáng, điều khiển (10), nhưng nhường quy tắc
-- nghiêm hơn của nước nóng (20), khu giặt, sân thượng (25), nhà vệ sinh (30).
insert into quy_tac_bao_ve_dong_ro (
  ma_quy_tac, nhom_mach, loai_khong_gian, muc_yeu_cau, idn_ma, loai_rcd, cach_thuc_hien, uu_tien,
  so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh, he_noi_dat
) values (
  'RCD-HE-TT', null, null, 'bat_buoc', 30, 'A', 'shared_rccb', 15,
  null, 'Cần xác minh',
  'Giả định MVP: hệ TT mọi mạch cuối qua RCD 30 mA loại A (bảo vệ chạm gián tiếp theo IEC 60364-4-41 mục 411.5); kỹ sư xác nhận IΔn theo điện trở nối đất thực tế',
  'TT'
)
on conflict (ma_quy_tac) do nothing;
