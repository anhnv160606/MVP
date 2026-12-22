-- V7 (báo cáo chạy thử): CB điều hòa chọn 6 A cho Ib = 5,63 A (94 % định mức) vì nhóm mạch động cơ
-- không có in_toi_thieu_a. Máy nén, bơm, máy giặt có dòng khởi động lớn: đặt CB tối thiểu 16 A
-- (thông lệ nhà ở cho mạch riêng dây 2,5 mm²; Iz của dây vẫn được engine kiểm, thiếu thì tăng dây).
-- Chỉ điền ô đang trống, không đè giá trị kỹ sư đã sửa.
update quy_tac_phan_mach
set in_toi_thieu_a = 16,
    ghi_chu_gia_dinh = ghi_chu_gia_dinh || '; CB ≥ 16 A cho tải động cơ (dòng khởi động), cần xác minh'
where nhom_mach in ('Điều hòa', 'Máy bơm', 'Giặt sấy') and in_toi_thieu_a is null;
