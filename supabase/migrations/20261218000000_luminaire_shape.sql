-- =====================================================================
-- M18 — Kiểu lắp và kích thước đèn cho hình 3D (docs/architecture.md §6.5)
--
-- Chỉ dùng để vẽ (tab 3D và IFC), không vào tính toán chiếu sáng. Null → hình đèn ốp trần với kích thước
-- của quy_tac_cao_do_lap_dat. Chỉ thêm cột, không đổi số liệu đã có.
-- =====================================================================

alter table den_chieu_sang
  add column kieu_lap text check (kieu_lap in ('am_tran', 'op_tran')),
  add column duong_kinh_m numeric check (duong_kinh_m > 0),
  add column chieu_cao_m numeric check (chieu_cao_m > 0);
comment on column den_chieu_sang.kieu_lap is 'Kiểu lắp đèn: am_tran (âm trần), op_tran (ốp trần)';
comment on column den_chieu_sang.duong_kinh_m is 'Đường kính ngoài của đèn (m)';
comment on column den_chieu_sang.chieu_cao_m is 'Chiều cao đèn (m), gồm phần âm trần';

update den_chieu_sang as d
set kieu_lap = v.kieu, duong_kinh_m = v.duong_kinh, chieu_cao_m = v.cao
from (values
  ('DEN-DL-9W', 'am_tran', 0.11, 0.05),
  ('DEN-DL-12W', 'am_tran', 0.14, 0.05),
  ('DEN-OP-18W', 'op_tran', 0.30, 0.04)
) as v(ma, kieu, duong_kinh, cao)
where d.ma_den = v.ma;
