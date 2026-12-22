-- L6 (báo cáo chạy thử): ổ cắm ở hành lang, WC, gara... mang tên "Ổ cắm phòng khách".
-- Nguyên nhân: quy_tac_o_cam_phong dùng ĐIỂM-003 (phụ tải TẢI-002) làm lớp ổ cắm chung cho mọi loại
-- phòng trừ bếp và phòng ngủ, nhưng tên lớp lại gắn với phòng khách. Tên thiết bị lấy từ tên lớp
-- (engines/devices/names.py), nên đổi tên hiển thị cho đúng phạm vi dùng. Mã lớp, công suất, hệ số
-- giữ nguyên; chỉ đổi tên.
update lop_dau_cuoi set ten_lop_dau_cuoi = 'Ổ cắm chung' where ma_lop_dau_cuoi = 'ĐIỂM-003';
update lop_phu_tai set ten_lop_phu_tai = 'Ổ cắm chung' where ma_lop_phu_tai = 'TẢI-002';
