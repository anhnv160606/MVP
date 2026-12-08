-- =====================================================================
-- F038 — Tính toán chiếu sáng theo phương pháp quang thông (docs/architecture.md §10.5)
--
-- Quyết định người dùng 2026-12-08 (U1, sprint-contract.md Sprint 3): chưa có số liệu đã kiểm chứng
-- → mọi giá trị là GIẢ ĐỊNH MVP ('Cần xác minh' + 'Giả định MVP: ...'), liệt kê ở
-- docs/playbook-assumptions.md. Tham chiếu: TCVN 7114-1:2008 (ISO 8995-1, chiếu sáng nơi làm việc
-- trong nhà), QCVN 09:2017/BXD (mật độ công suất chiếu sáng LPD), thực hành thiết kế nhà ở.
--
-- den_chieu_sang      : catalog đèn (công suất, quang thông, kiểu phân bố, tỷ số khoảng cách tối đa)
-- he_so_su_dung_den   : hệ số sử dụng U theo kiểu phân bố và chỉ số phòng K (nội suy tuyến tính)
-- tieu_chuan_chieu_sang: độ rọi yêu cầu theo loại không gian; nhận diện phòng bằng từ khóa trên
--                        tên IfcSpace (Name/LongName, không dấu, khớp theo từ); một dòng mặc định.
-- =====================================================================

create table den_chieu_sang (
  ma_den text primary key,
  ten text not null,
  kieu_phan_bo text not null,
  cong_suat_w numeric not null check (cong_suat_w > 0),
  quang_thong_lm numeric not null check (quang_thong_lm > 0),
  ty_le_khoang_cach_max numeric not null check (ty_le_khoang_cach_max > 0),
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint den_chieu_sang_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table den_chieu_sang is 'Catalog đèn dùng cho tính toán chiếu sáng (phương pháp quang thông)';
comment on column den_chieu_sang.kieu_phan_bo is 'Kiểu phân bố ánh sáng, khóa sang he_so_su_dung_den';
comment on column den_chieu_sang.ty_le_khoang_cach_max is 'Tỷ số khoảng cách đèn / độ cao treo trên mặt làm việc tối đa (SHR)';

create table he_so_su_dung_den (
  kieu_phan_bo text not null,
  chi_so_phong numeric not null check (chi_so_phong > 0),
  he_so_su_dung numeric not null check (he_so_su_dung > 0 and he_so_su_dung <= 1),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (kieu_phan_bo, chi_so_phong),
  constraint he_so_su_dung_den_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table he_so_su_dung_den is 'Hệ số sử dụng U theo chỉ số phòng K = a·b / (h·(a+b)), phản xạ trần/tường/sàn 0,7/0,5/0,2';

create table tieu_chuan_chieu_sang (
  ma_tieu_chuan text primary key,
  loai_khong_gian text not null,
  tu_khoa_nhan_dien text[] not null default '{}',
  uu_tien integer not null,
  mac_dinh boolean not null default false,
  do_roi_lux numeric not null check (do_roi_lux >= 0),
  do_cao_mat_lam_viec_m numeric not null check (do_cao_mat_lam_viec_m >= 0),
  he_so_suy_giam numeric not null check (he_so_suy_giam > 0 and he_so_suy_giam <= 1),
  mat_do_cong_suat_max_w_m2 numeric check (mat_do_cong_suat_max_w_m2 > 0),
  ma_den text not null references den_chieu_sang(ma_den),
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint tieu_chuan_chieu_sang_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh')),
  constraint tieu_chuan_chieu_sang_tu_khoa check (mac_dinh or cardinality(tu_khoa_nhan_dien) > 0)
);
create unique index tieu_chuan_chieu_sang_mot_mac_dinh on tieu_chuan_chieu_sang (mac_dinh) where mac_dinh;
comment on table tieu_chuan_chieu_sang is 'Độ rọi yêu cầu, hệ số suy giảm, LPD tối đa và đèn mặc định theo loại không gian';
comment on column tieu_chuan_chieu_sang.tu_khoa_nhan_dien is 'Từ khóa (không dấu, khớp theo từ) trên Name/LongName của IfcSpace';
comment on column tieu_chuan_chieu_sang.uu_tien is 'Thứ tự xét (nhỏ trước); dòng mặc định dùng khi không dòng nào khớp';
comment on column tieu_chuan_chieu_sang.do_roi_lux is 'Độ rọi trung bình duy trì yêu cầu trên mặt làm việc (lux); 0 = không bố trí chiếu sáng';

do $$
declare t text;
begin
  foreach t in array array['den_chieu_sang', 'he_so_su_dung_den', 'tieu_chuan_chieu_sang'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy "doc_playbook" on %I for select to authenticated using (true)', t);
    execute format('revoke all on public.%I from public, anon, authenticated, service_role', t);
    execute format('grant select on public.%I to service_role, authenticated', t);
  end loop;
end $$;

insert into den_chieu_sang (ma_den, ten, kieu_phan_bo, cong_suat_w, quang_thong_lm,
  ty_le_khoang_cach_max, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('DEN-DL-9W', 'Đèn LED downlight âm trần 9 W', 'truc_tiep_rong', 9, 900, 1.5, null, 'Cần xác minh',
   'Giả định MVP: downlight LED 9 W ~100 lm/W thông dụng; SHR 1,5 cho phân bố trực tiếp rộng'),
  ('DEN-DL-12W', 'Đèn LED downlight âm trần 12 W', 'truc_tiep_rong', 12, 1200, 1.5, null, 'Cần xác minh',
   'Giả định MVP: downlight LED 12 W ~100 lm/W thông dụng; SHR 1,5'),
  ('DEN-OP-18W', 'Đèn LED ốp trần 18 W', 'truc_tiep_rong', 18, 1800, 1.5, null, 'Cần xác minh',
   'Giả định MVP: đèn ốp trần LED 18 W ~100 lm/W; SHR 1,5');

insert into he_so_su_dung_den (kieu_phan_bo, chi_so_phong, he_so_su_dung, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select 'truc_tiep_rong', v.k, v.u, 'Cần xác minh',
       'Giả định MVP: bảng U điển hình đèn phân bố trực tiếp rộng, phản xạ trần/tường/sàn 0,7/0,5/0,2'
from (values (0.6::numeric, 0.43::numeric), (0.8, 0.52), (1.0, 0.58), (1.25, 0.64), (1.5, 0.68),
             (2.0, 0.74), (2.5, 0.78), (3.0, 0.81), (4.0, 0.85), (5.0, 0.87)) as v(k, u);

insert into tieu_chuan_chieu_sang (ma_tieu_chuan, loai_khong_gian, tu_khoa_nhan_dien, uu_tien, mac_dinh,
  do_roi_lux, do_cao_mat_lam_viec_m, he_so_suy_giam, mat_do_cong_suat_max_w_m2, ma_den, so_hieu_van_ban,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.loai, v.tu_khoa, v.uu_tien, v.mac_dinh, v.lux, v.mlv, v.mf, v.lpd, v.den, v.vb,
       'Cần xác minh', 'Giả định MVP: ' || v.ly_do
from (values
  ('CS-KHONG-CHIEU-SANG', 'Không bố trí chiếu sáng', array['be', 'be nuoc', 'roof', 'mai', 'hop ky thuat', 'hkt', 'shaft'],
   10, false, 0::numeric, 0::numeric, 0.8::numeric, null::numeric, 'DEN-DL-9W', null::text,
   'bể nước, mái, hộp kỹ thuật không tính chiếu sáng chung'),
  ('CS-BAN-CONG', 'Ban công, sân, sân thượng', array['ban cong', 'logia', 'san thuong', 'san phoi', 'san', 'balcony', 'terrace'],
   20, false, 50, 0, 0.7, 5, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'ngoài nhà có mái che 50 lux trên sàn; MF 0,7 (môi trường bẩn hơn); LPD 5 W/m²'),
  ('CS-WC', 'Vệ sinh, phòng tắm', array['wc', 've sinh', 'phong tam', 'tam', 'toilet', 'bathroom', 'restroom'],
   30, false, 100, 0, 0.7, 7, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'vệ sinh 100 lux trên sàn; MF 0,7 (ẩm); LPD 7 W/m²'),
  ('CS-BEP', 'Bếp, phòng ăn', array['bep', 'an', 'phong an', 'kitchen', 'dining', 'pantry'],
   40, false, 200, 0.85, 0.8, 9, 'DEN-DL-12W', 'TCVN 7114-1:2008',
   'bếp/ăn 200 lux trên mặt bàn 0,85 m; LPD 9 W/m²'),
  ('CS-NGU', 'Phòng ngủ', array['ngu', 'p ngu', 'phong ngu', 'bedroom', 'master'],
   50, false, 100, 0.75, 0.8, 7, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'phòng ngủ 100 lux trên mặt 0,75 m; LPD 7 W/m²'),
  ('CS-KHACH', 'Phòng khách, sinh hoạt chung', array['khach', 'phong khach', 'sinh hoat', 'living', 'family'],
   60, false, 150, 0.75, 0.8, 8, 'DEN-DL-12W', 'TCVN 7114-1:2008',
   'phòng khách 150 lux trên mặt 0,75 m; LPD 8 W/m²'),
  ('CS-THO', 'Phòng thờ', array['tho', 'gian tho', 'phong tho', 'altar'],
   70, false, 100, 0.75, 0.8, 7, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'phòng thờ 100 lux; LPD 7 W/m²'),
  ('CS-GIAO-THONG', 'Cầu thang, hành lang, sảnh', array['cau thang', 'thang', 'hanh lang', 'sanh', 'stair', 'stairs', 'corridor', 'hall', 'entrance', 'lobby'],
   80, false, 100, 0, 0.8, 5, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'giao thông 100 lux trên sàn; LPD 5 W/m²'),
  ('CS-LAM-VIEC', 'Phòng làm việc, học', array['lam viec', 'phong hoc', 'hoc', 'office', 'study'],
   90, false, 300, 0.75, 0.8, 10, 'DEN-OP-18W', 'TCVN 7114-1:2008',
   'làm việc/học 300 lux trên mặt bàn 0,75 m; LPD 10 W/m²'),
  ('CS-KHO', 'Kho, gara, giặt phơi', array['kho', 'gara', 'garage', 'de xe', 'giat', 'laundry', 'storage'],
   100, false, 100, 0, 0.8, 5, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'kho/gara/giặt 100 lux trên sàn; LPD 5 W/m²'),
  ('CS-MAC-DINH', 'Không gian khác (mặc định)', array[]::text[],
   1000, true, 100, 0.75, 0.8, 7, 'DEN-DL-9W', 'TCVN 7114-1:2008',
   'không gian không nhận diện được: 100 lux, LPD 7 W/m²')
) as v(ma, loai, tu_khoa, uu_tien, mac_dinh, lux, mlv, mf, lpd, den, vb, ly_do);
