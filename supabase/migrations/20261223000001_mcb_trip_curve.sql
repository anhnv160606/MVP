-- Đường cong cắt của MCB: loại C (người dùng chốt 2026-12-23, chưa theo catalogue của hãng).
-- Cáp trục (feeder) không có quy_tac_phan_mach để lấy đường cong mặc định và thường không có RCD, nên
-- MCB để NULL thì không xác định được dòng cắt tức thời → DISCONNECTION_NOT_ASSURED.
-- Mọi quy tắc mạch đang mặc định C nên mạch nhánh không đổi lựa chọn. Chỉ điền ô NULL.

update thiet_bi_dong_cat
set duong_cong = 'C',
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = coalesce(ghi_chu_gia_dinh, 'Giả định MVP:')
      || ' Đường cong cắt C (người dùng chốt 2026-12-23), cần đối chiếu catalogue thiết bị thật.'
where loai = 'mcb' and duong_cong is null;
