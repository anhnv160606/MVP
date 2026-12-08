-- =====================================================================
-- F010 — Cao độ lắp đặt theo loại thiết bị (quyết định người dùng 2026-12-01)
--
-- Thay cho một cao độ duy nhất mỗi loại phòng (quy_tac_phong.cao_do_lap_dat_m giữ lại làm dữ liệu
-- tham khảo, engine không dùng). Quy tắc chọn theo độ cụ thể:
--   (loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian) > (loai_thiet_bi, ma_lop_dau_cuoi, *)
--   > (loai_thiet_bi, *, loai_khong_gian) > (loai_thiet_bi, *, *)
-- vi_tri_lap: 'tuong' (cao độ tâm thiết bị so với sàn hoàn thiện), 'tran' (gắn trần: cao độ = trần
-- hoặc đáy sàn trên, cao_do_lap_dat_m NULL), 'san' (đặt sàn).
-- rong_m/cao_m/sau_m: kích thước khối biểu diễn trong layer IFC (không phải kích thước sản phẩm).
-- Giá trị seed là giả định MVP (U1): 'Cần xác minh' + 'Giả định MVP', liệt kê ở
-- docs/playbook-assumptions.md.
-- =====================================================================

create table quy_tac_cao_do_lap_dat (
  ma_quy_tac text primary key,
  loai_thiet_bi text not null check (loai_thiet_bi in (
    'outlet', 'light', 'switch', 'junction_box', 'appliance', 'isolator')),
  ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi),
  loai_khong_gian text,
  vi_tri_lap text not null check (vi_tri_lap in ('tuong', 'tran', 'san')),
  cao_do_lap_dat_m numeric check (cao_do_lap_dat_m >= 0),
  dung_sai_m numeric not null check (dung_sai_m >= 0),
  rong_m numeric not null check (rong_m > 0),
  cao_m numeric not null check (cao_m > 0),
  sau_m numeric not null check (sau_m > 0),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_cao_do_lap_dat_cao_do check (vi_tri_lap = 'tran' or cao_do_lap_dat_m is not null),
  constraint quy_tac_cao_do_lap_dat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
create unique index quy_tac_cao_do_lap_dat_khoa on quy_tac_cao_do_lap_dat (
  loai_thiet_bi, coalesce(ma_lop_dau_cuoi, ''), coalesce(loai_khong_gian, ''));
comment on table quy_tac_cao_do_lap_dat is 'Cao độ và vị trí lắp đặt theo loại thiết bị (tùy chọn theo lớp đầu cuối, loại phòng)';
comment on column quy_tac_cao_do_lap_dat.ma_quy_tac is 'Mã quy tắc';
comment on column quy_tac_cao_do_lap_dat.loai_thiet_bi is 'Loại thiết bị (DeviceType): outlet, light, switch, junction_box, appliance, isolator';
comment on column quy_tac_cao_do_lap_dat.ma_lop_dau_cuoi is 'Lớp đầu cuối áp dụng (NULL = mọi lớp)';
comment on column quy_tac_cao_do_lap_dat.loai_khong_gian is 'Loại không gian chuẩn hóa áp dụng (NULL = mọi phòng)';
comment on column quy_tac_cao_do_lap_dat.vi_tri_lap is 'Vị trí lắp: tuong (tường), tran (trần), san (sàn)';
comment on column quy_tac_cao_do_lap_dat.cao_do_lap_dat_m is 'Cao độ tâm thiết bị so với sàn hoàn thiện (m); NULL khi gắn trần';
comment on column quy_tac_cao_do_lap_dat.dung_sai_m is 'Dung sai cao độ khi kiểm tra (m)';
comment on column quy_tac_cao_do_lap_dat.rong_m is 'Chiều rộng khối biểu diễn IFC (m)';
comment on column quy_tac_cao_do_lap_dat.cao_m is 'Chiều cao khối biểu diễn IFC (m)';
comment on column quy_tac_cao_do_lap_dat.sau_m is 'Chiều sâu khối biểu diễn IFC (m)';
comment on column quy_tac_cao_do_lap_dat.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_cao_do_lap_dat.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

alter table quy_tac_cao_do_lap_dat enable row level security;
create policy "doc_playbook" on quy_tac_cao_do_lap_dat for select to authenticated using (true);
revoke all on public.quy_tac_cao_do_lap_dat from public, anon, authenticated, service_role;
grant select on public.quy_tac_cao_do_lap_dat to service_role, authenticated;

insert into quy_tac_cao_do_lap_dat (
  ma_quy_tac, loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian, vi_tri_lap, cao_do_lap_dat_m,
  dung_sai_m, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.loai, v.lop, null, v.vi_tri, v.cao_do, 0.05, v.rong, v.cao, v.sau, 'Cần xác minh',
       'Giả định MVP: ' || v.ly_do
from (values
  ('CDL-OUTLET', 'outlet', null, 'tuong', 0.4::numeric, 0.086::numeric, 0.086::numeric, 0.045::numeric,
   'ổ cắm chung cao 0,4 m (thông dụng nhà ở); dung sai 0,05 m; mặt 86×86 mm'),
  ('CDL-OUTLET-BEP', 'outlet', 'ĐIỂM-005', 'tuong', 1.1, 0.086, 0.086, 0.045,
   'ổ cắm bếp trên mặt bàn bếp (~0,85 m) cao 1,1 m'),
  ('CDL-SWITCH', 'switch', null, 'tuong', 1.25, 0.086, 0.086, 0.045,
   'công tắc cao 1,25 m (thông dụng nhà ở)'),
  ('CDL-LIGHT', 'light', null, 'tran', null, 0.3, 0.3, 0.08,
   'đèn gắn trần (cao độ = trần/đáy sàn trên); khối 300×300×80 mm'),
  ('CDL-JBOX', 'junction_box', null, 'tran', null, 0.1, 0.1, 0.06,
   'hộp nối trên trần; khối 100×100×60 mm'),
  ('CDL-APPLIANCE', 'appliance', null, 'tuong', 1.5, 0.4, 0.3, 0.2,
   'điểm cấp nguồn thiết bị cố định chung cao 1,5 m'),
  ('CDL-AC', 'appliance', 'ĐIỂM-006', 'tuong', 2.2, 0.8, 0.3, 0.2,
   'dàn lạnh điều hòa treo tường cao 2,2 m'),
  ('CDL-WH', 'appliance', 'ĐIỂM-007', 'tuong', 1.8, 0.4, 0.4, 0.4,
   'bình nước nóng treo tường cao 1,8 m (ngoài vùng ướt)'),
  ('CDL-PUMP', 'appliance', 'ĐIỂM-009', 'san', 0.0, 0.3, 0.3, 0.3,
   'máy bơm đặt sàn'),
  ('CDL-ISOLATOR', 'isolator', null, 'tuong', 1.4, 0.1, 0.1, 0.06,
   'cầu dao cách ly tại thiết bị cao 1,4 m')
) as v(ma, loai, lop, vi_tri, cao_do, rong, cao, sau, ly_do);
