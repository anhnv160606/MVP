-- N7 (báo cáo chạy thử): kỹ sư thêm thiết bị bằng tay với lớp đầu cuối chưa có quy tắc cao độ điểm chờ
-- (junction_box) thì bị PLAYBOOK_MISSING_DATA lúc duyệt. Bổ sung quy tắc cho các lớp đã có cao độ ổ/đầu
-- chờ trong thiet_bi_cap_dien (lấy đúng cao độ đó). Lớp cửa cuốn (ĐIỂM-024) và rèm (ĐIỂM-026) đặt theo
-- mép trên cửa nên chưa có cao độ cố định: form Workbench cảnh báo trên lựa chọn.
insert into quy_tac_cao_do_lap_dat (
  ma_quy_tac, loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian, vi_tri_lap, cao_do_lap_dat_m,
  dung_sai_m, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select v.ma, 'junction_box', v.lop, null, 'tuong', v.cao_do, 0.05, 0.1, 0.1, 0.06, 'Cần xác minh',
       'Giả định MVP: ' || v.ly_do
from (values
  ('CDL-TP-BEP', 'ĐIỂM-005', 1.2::numeric, 'điểm chờ ổ cắm bếp trên mặt bếp, cao 1,2 m như ổ lò vi sóng'),
  ('CDL-TP-LIFT', 'ĐIỂM-014', 0.4, 'điểm chờ thang máy cao 0,4 m như đầu chờ thang máy'),
  ('CDL-TP-OVEN', 'ĐIỂM-016', 0.4, 'điểm chờ lò nướng cao 0,4 m như ổ lò nướng'),
  ('CDL-TP-HOOD', 'ĐIỂM-017', 1.7, 'điểm chờ máy hút mùi cao 1,7 m như ổ máy hút mùi'),
  ('CDL-TP-FRIDGE', 'ĐIỂM-018', 0.4, 'điểm chờ tủ lạnh cao 0,4 m như ổ tủ lạnh'),
  ('CDL-TP-DISH', 'ĐIỂM-019', 0.4, 'điểm chờ máy rửa bát cao 0,4 m như ổ máy rửa bát'),
  ('CDL-TP-FILTER', 'ĐIỂM-020', 0.4, 'điểm chờ máy lọc nước cao 0,4 m như ổ máy lọc nước'),
  ('CDL-TP-TOILET', 'ĐIỂM-021', 0.4, 'điểm chờ bồn cầu thông minh cao 0,4 m như ổ bồn cầu'),
  ('CDL-TP-MIRROR', 'ĐIỂM-023', 1.5, 'điểm chờ gương LED cao 1,5 m như đầu chờ gương'),
  ('CDL-TP-GATE', 'ĐIỂM-025', 0.4, 'điểm chờ cổng tự động cao 0,4 m như đầu chờ cổng')
) as v(ma, lop, cao_do, ly_do)
on conflict (ma_quy_tac) do nothing;
