-- Không đặt tủ điện trong hộp kỹ thuật (người dùng chốt 2026-12-23).
-- Trước đây hộp là vị trí ưu tiên (0 điểm phạt) nên tủ tầng bị xếp vào trong lòng hộp, khó đấu nối và bảo trì.
-- Hộp vẫn là điểm trục: engine tìm vị trí tủ ở phòng khác gần hộp nhất (distance_to_riser).

update quy_tac_vi_tri_tu
set cho_phep = false,
    ghi_chu = 'Lòng hộp hẹp, khó đấu nối và bảo trì; đặt tủ bên ngoài, gần hộp',
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: không đặt tủ trong hộp kỹ thuật (người dùng chốt 2026-12-23)'
where ma_quy_tac = 'VTT-HKT';
