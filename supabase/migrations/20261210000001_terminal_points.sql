-- =====================================================================
-- F039 — Điểm chờ (junction_box) cho thiết bị dùng điện cố định (docs/architecture.md §10.6)
--
-- Bộ sinh điểm chờ (engines/terminals/points.py) chỉ sinh điểm chờ cho lớp đầu cuối có quy tắc cao độ
-- RIÊNG cho junction_box (dòng dưới đây); đèn/công tắc/ổ cắm không có dòng nên không sinh.
-- Giá trị là GIẢ ĐỊNH MVP (U1, sprint 3) — 'Cần xác minh', liệt kê ở docs/playbook-assumptions.md.
-- =====================================================================

insert into quy_tac_cao_do_lap_dat (
  ma_quy_tac, loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian, vi_tri_lap, cao_do_lap_dat_m,
  dung_sai_m, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, 'junction_box', v.lop, null, 'tuong', v.cao_do, 0.05, 0.1, 0.1, 0.06, 'Cần xác minh',
       'Giả định MVP: ' || v.ly_do
from (values
  ('CDL-TP-AC', 'ĐIỂM-006', 2.2::numeric, 'điểm chờ điều hòa cạnh dàn lạnh, cao 2,2 m'),
  ('CDL-TP-WH', 'ĐIỂM-007', 1.8, 'điểm chờ bình nóng lạnh cao 1,8 m (ngoài vùng ướt)'),
  ('CDL-TP-HOB', 'ĐIỂM-008', 0.6, 'điểm chờ bếp từ trong tủ bếp dưới, cao 0,6 m'),
  ('CDL-TP-PUMP', 'ĐIỂM-009', 0.4, 'điểm chờ máy bơm cao 0,4 m cạnh máy'),
  ('CDL-TP-WASH', 'ĐIỂM-010', 1.2, 'điểm chờ máy giặt cao 1,2 m (trên nắp máy)'),
  ('CDL-TP-DRY', 'ĐIỂM-011', 1.2, 'điểm chờ máy sấy cao 1,2 m'),
  ('CDL-TP-NET', 'ĐIỂM-012', 0.4, 'điểm chờ nguồn thiết bị mạng/camera cao 0,4 m'),
  ('CDL-TP-EV', 'ĐIỂM-013', 1.2, 'điểm chờ bộ sạc xe điện cao 1,2 m')
) as v(ma, lop, cao_do, ly_do)
where exists (select 1 from lop_dau_cuoi l where l.ma_lop_dau_cuoi = v.lop);
