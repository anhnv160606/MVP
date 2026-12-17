-- =====================================================================
-- M12–M15 — Bốn engine trong một lượt chạy (docs/architecture.md §10.14)
--
-- Quyết định người dùng 2026-12-16: gom chiếu sáng, thiết bị điện, ổ cắm chung, công tắc vào một lượt
-- chạy; dàn nóng liên kết dàn lạnh; bình nóng lạnh có loại công tắc riêng.
-- Mọi khoảng cách/cao độ là GIẢ ĐỊNH MVP — 'Cần xác minh', liệt kê ở docs/playbook-assumptions.md.
-- Mỗi dòng values nằm trên một dòng: tests/support/survey_seed.py đọc thẳng file này.
-- =====================================================================

create table thiet_bi_cap_dien (
  ma_quy_tac text primary key,
  ma_thiet_bi text not null,
  ten_thiet_bi text not null,
  muc_dich text not null,
  kieu_dau_noi text not null check (kieu_dau_noi in ('o_cam', 'dau_cho')),
  cach_tim text not null check (cach_tim in ('canh_moc', 'do_tuong', 'canh_cua', 'chi_ifc')),
  ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi),
  noi_that_moc text[] not null default '{}',
  bo_tri text not null check (bo_tri in ('mot_ben', 'giua')),
  canh_tua text not null check (canh_tua in ('ngan', 'dai', 'gan_nhat')),
  loai_cua text check (loai_cua in ('door', 'window')),
  lech_m numeric not null,
  cao_do_m numeric check (cao_do_m > 0),
  loai_o text not null check (loai_o in ('don', 'doi')),
  chong_nuoc boolean not null default false,
  mach_rieng boolean not null default false,
  bo_qua_khoang_cach boolean not null default false,
  tu_khoa_ifc text[] not null default '{}',
  noi_that_ifc text[] not null default '{}',
  nguon_yeu_cau text[] not null default '{}',
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint thiet_bi_cap_dien_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
  ,constraint thiet_bi_cap_dien_cua check ((cach_tim = 'canh_cua') = (loai_cua is not null and cao_do_m is null))
);
comment on table thiet_bi_cap_dien is 'Điểm cấp điện của từng thiết bị điện (M13): ổ cắm hay đầu chờ, cách tìm vị trí; một thiết bị có thể nhiều dòng';
comment on column thiet_bi_cap_dien.cach_tim is 'Khi thiết bị không có trong IFC: canh_moc = cạnh nội thất mốc, do_tuong = dò tường, canh_cua = mép trên cửa, chi_ifc = không tự đặt, báo kỹ sư';
comment on column thiet_bi_cap_dien.ma_lop_dau_cuoi is 'NULL = lớp ổ cắm của phòng (quy_tac_o_cam_phong)';
comment on column thiet_bi_cap_dien.noi_that_ifc is 'Loại nội thất (nhan_dien_noi_that) coi như thiết bị có sẵn trong IFC, ví dụ kệ tivi';
comment on column thiet_bi_cap_dien.nguon_yeu_cau is 'Mã câu hỏi hoặc câu_hỏi:lựa_chọn trong phiếu khảo sát';

alter table thiet_bi_cap_dien enable row level security;
create policy "doc_playbook" on thiet_bi_cap_dien for select to authenticated using (true);
revoke all on public.thiet_bi_cap_dien from public, anon, authenticated, service_role;
grant select on public.thiet_bi_cap_dien to service_role, authenticated;

create table den_theo_loai_tran (
  loai_tran text primary key,
  ma_den text not null references den_chieu_sang(ma_den),
  den_giu_nguyen text[] not null default '{}',
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint den_theo_loai_tran_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table den_theo_loai_tran is 'Đèn theo câu trả lời P.loai_tran (M14); đèn mặc định của phòng nằm trong den_giu_nguyen thì giữ';

alter table den_theo_loai_tran enable row level security;
create policy "doc_playbook" on den_theo_loai_tran for select to authenticated using (true);
revoke all on public.den_theo_loai_tran from public, anon, authenticated, service_role;
grant select on public.den_theo_loai_tran to service_role, authenticated;

create table loai_cong_tac (
  ma_loai text primary key,
  ten text not null,
  nhom text not null check (nhom in ('thuong', 'dao_chieu', 'binh_nong_lanh')),
  ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi),
  so_cuc int not null check (so_cuc > 0),
  den_bao boolean not null,
  dong_dinh_muc_a numeric not null check (dong_dinh_muc_a > 0),
  so_nut_toi_da int not null check (so_nut_toi_da > 0),
  cao_do_m numeric not null check (cao_do_m > 0),
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint loai_cong_tac_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table loai_cong_tac is 'Loại công tắc engine dùng (M15); bình nóng lạnh có loại riêng 2 cực, có đèn báo';

alter table loai_cong_tac enable row level security;
create policy "doc_playbook" on loai_cong_tac for select to authenticated using (true);
revoke all on public.loai_cong_tac from public, anon, authenticated, service_role;
grant select on public.loai_cong_tac to service_role, authenticated;

create table quy_tac_cong_tac_phong (
  ma_quy_tac text primary key,
  loai_khong_gian text not null,
  tu_khoa_nhan_dien text[] not null default '{}',
  uu_tien int not null,
  mac_dinh boolean not null default false,
  vai_tro text not null check (vai_tro in ('o', 'loi_di', 've_sinh', 'phu', 'cau_thang')),
  dat_ngoai_cua boolean not null default false,
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_cong_tac_phong_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_cong_tac_phong is 'Vai trò phòng khi chọn cửa chính và chỗ đặt công tắc (M15)';

alter table quy_tac_cong_tac_phong enable row level security;
create policy "doc_playbook" on quy_tac_cong_tac_phong for select to authenticated using (true);
revoke all on public.quy_tac_cong_tac_phong from public, anon, authenticated, service_role;
grant select on public.quy_tac_cong_tac_phong to service_role, authenticated;

alter table quy_tac_dat_thiet_bi drop constraint quy_tac_dat_thiet_bi_nhom_thiet_bi_check;
alter table quy_tac_dat_thiet_bi add constraint quy_tac_dat_thiet_bi_nhom_thiet_bi_check
  check (nhom_thiet_bi in ('dieu_hoa', 'binh_nong_lanh', 'quat_hut', 'den_suoi', 'dan_nong'));

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('BO_TRI_GAN_PHONG_TOI_DA_M', 'bo_tri', 3.0, 'm', 'Thiết bị IFC nằm ngoài mọi phòng: gán phòng cùng tầng gần nhất trong khoảng này', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_TREN_MEP_CUA_M', 'bo_tri', 0.1, 'm', 'Điểm cấp điện rèm/cửa cuốn cao hơn mép trên cửa', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_DEN_CACH_VACH_M', 'bo_tri', 0.3, 'm', 'Tâm đèn cách vách ngăn trong phòng tối thiểu', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('CHIEU_SANG_DEN_TOI_DA_MOI_NHOM', 'bo_tri', 6, 'đèn', 'Quá số đèn này thì chia nhóm công tắc theo hàng song song cửa sổ', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_CONG_TAC_DICH_TOI_DA_M', 'bo_tri', 1.5, 'm', 'Dịch công tắc ra xa mép cửa tối đa khi bị chặn', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_CONG_TAC_CACH_NHAU_M', 'bo_tri', 0.1, 'm', 'Khoảng cách tâm hai mặt công tắc/ổ cắm cùng cao độ', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_CONG_TAC_CACH_GOC_M', 'bo_tri', 0.1, 'm', 'Tâm công tắc cách góc tường tối thiểu', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('BO_TRI_LOI_MO_TOI_THIEU_M', 'bo_tri', 0.7, 'm', 'Đoạn biên phòng không có tường dài từ mức này coi là lối mở', 'Cần xác minh', 'Giả định MVP: thông lệ thiết kế nhà ở'),
  ('DIEU_HOA_TY_LE_CS_DAN_LANH_PCT', 'phan_mach', 5, '%', 'Phần công suất bộ điều hòa thuộc dàn lạnh; phần còn lại thuộc dàn nóng', 'Cần xác minh', 'Giả định MVP: dàn lạnh chỉ có quạt và mạch điều khiển')
on conflict (ma_tham_so) do nothing;

insert into nhan_dien_noi_that (ma_quy_tac, loai_noi_that, ten, tu_khoa_nhan_dien, uu_tien, tham_so_khoang_cach, vung_tam, cao_chan_tuong, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('NT-TEC-NUOC', 'tec_nuoc', 'Téc/bể nước', array['tec nuoc', 'bon nuoc', 'be nuoc', 'water tank']::text[], 90, null, null, false, 'Cần xác minh', 'Giả định MVP: mốc đặt đầu chờ máy bơm')
on conflict (ma_quy_tac) do nothing;

insert into lop_dau_cuoi (ma_lop_dau_cuoi, ten_lop_dau_cuoi, lop_phu_tai_ma, kieu_cap_dien, nhom_mach, kieu_diem_ket_noi, khong_gian_ap_dung, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('ĐIỂM-016', 'Ổ cắm lò nướng', 'TẢI-009', 'Một pha hai dây', 'Bếp điện', 'Ổ cắm', 'Bếp', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-017', 'Ổ cắm máy hút mùi', 'TẢI-013', 'Một pha hai dây', 'Ổ cắm bếp', 'Ổ cắm', 'Bếp', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-018', 'Ổ cắm tủ lạnh', 'TẢI-014', 'Một pha hai dây', 'Ổ cắm bếp', 'Ổ cắm', 'Bếp', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-019', 'Ổ cắm máy rửa bát', 'TẢI-022', 'Một pha hai dây', 'Bếp điện', 'Ổ cắm', 'Bếp', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-020', 'Ổ cắm máy lọc nước', 'TẢI-023', 'Một pha hai dây', 'Ổ cắm bếp', 'Ổ cắm', 'Bếp', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-021', 'Ổ cắm bồn cầu thông minh', 'TẢI-024', 'Một pha hai dây', 'Nguồn phụ trợ', 'Ổ cắm chống nước', 'Nhà vệ sinh', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-022', 'Cấp điện đèn sưởi', 'TẢI-025', 'Một pha hai dây', 'Nguồn phụ trợ', 'Đấu cố định', 'Nhà vệ sinh', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-023', 'Cấp điện gương LED', 'TẢI-026', 'Một pha hai dây', 'Chiếu sáng', 'Đấu cố định', 'Nhà vệ sinh', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-024', 'Cấp điện cửa cuốn', 'TẢI-027', 'Một pha hai dây', 'Nguồn phụ trợ', 'Đấu cố định', 'Gara', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-025', 'Cấp điện cổng tự động', 'TẢI-028', 'Một pha hai dây', 'Nguồn phụ trợ', 'Đấu cố định', 'Sân, cổng', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-026', 'Ổ cắm rèm tự động', 'TẢI-029', 'Một pha hai dây', 'Nguồn phụ trợ', 'Ổ cắm', 'Phòng ngủ, phòng khách', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng'),
  ('ĐIỂM-027', 'Cấp điện dàn nóng', 'TẢI-006', 'Một pha hai dây', 'Điều hòa', 'Đấu cố định', 'Ban công, sân thượng, mặt ngoài', 'Engine thiết bị điện đặt (M13)', 'Cần xác minh', 'Giả định MVP: nhóm mạch theo công suất và khu vực dùng')
on conflict (ma_lop_dau_cuoi) do nothing;

insert into quy_tac_doi_tuong (ma_quy_tac, ten_quy_tac, truong_ifc_doi_chieu, tu_khoa_nhan_dien, phuong_thuc_khop, lop_dau_cuoi_ma, khong_gian_thuong_gap, dieu_kien_bo_sung, xu_ly_canh_bao, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('NHẬN-019', 'đèn sưởi', 'Tên hoặc thuộc tính đối tượng', array['đèn sưởi', 'heat lamp']::text[], 'Không phân biệt hoa thường', 'ĐIỂM-022', 'Nhà vệ sinh', 'Cần kiểm tra không gian và tọa độ', 'Máy có sẵn trong IFC chỉ sinh điểm chờ', 'Cần xác minh', 'Giả định MVP: tên thiết bị thường gặp'),
  ('NHẬN-020', 'dàn nóng', 'Tên hoặc thuộc tính đối tượng', array['dàn nóng', 'cục nóng', 'outdoor unit', 'condensing unit']::text[], 'Không phân biệt hoa thường', 'ĐIỂM-027', 'Ban công; sân thượng', 'Cần kiểm tra không gian và tọa độ', 'Máy có sẵn trong IFC chỉ sinh điểm chờ', 'Cần xác minh', 'Giả định MVP: tên thiết bị thường gặp')
on conflict (ma_quy_tac) do nothing;

insert into quy_tac_cao_do_lap_dat (ma_quy_tac, loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian, vi_tri_lap, cao_do_lap_dat_m, dung_sai_m, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('CDL-SUOI', 'appliance', 'ĐIỂM-022', null, 'tuong', 2.4, 0.05, 0.4, 0.25, 0.15, 'Cần xác minh', 'Giả định MVP: đèn sưởi 400×250×150 mm, đáy trên vùng khu tắm'),
  ('CDL-TP-SUOI', 'junction_box', 'ĐIỂM-022', null, 'tuong', 2.4, 0.05, 0.1, 0.1, 0.06, 'Cần xác minh', 'Giả định MVP: điểm chờ cạnh đèn sưởi'),
  ('CDL-ODU', 'appliance', 'ĐIỂM-027', null, 'tuong', 0.4, 0.05, 0.8, 0.6, 0.3, 'Cần xác minh', 'Giả định MVP: dàn nóng 800×600×300 mm, kê cao 0,1 m'),
  ('CDL-TP-ODU', 'junction_box', 'ĐIỂM-027', null, 'tuong', 0.4, 0.05, 0.1, 0.1, 0.06, 'Cần xác minh', 'Giả định MVP: điểm chờ cạnh dàn nóng')
on conflict (ma_quy_tac) do nothing;

insert into quy_tac_dat_thiet_bi (ma_quy_tac, nhom_thiet_bi, ten_thiet_bi, ma_lop_dau_cuoi, uu_tien, cach_lap, cao_do_m, cach_ben_m, cach_tran_m, trong_phia_truoc_m, cach_cung_loai_m, cach_diem_cho_m, tranh_tren_cua, tranh_vung_am, chi_tuong_ngoai, noi_that_moc, noi_that_tranh, ma_cau_hoi, gia_tri_cho_phep, ap_dung_khi_chua_tra_loi, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('DTB-SUOI', 'den_suoi', 'Đèn sưởi', 'ĐIỂM-022', 25, 'tuong', 2.4, 0.1, 0.05, 0.4, 1.0, 0.1, false, true, false, array['sen_tam', 'bon_tam']::text[], '{}'::text[], null, '{}'::text[], true, 'TCVN 7447-7-701:2011', 'Cần xác minh', 'Giả định MVP: đáy đèn sưởi trên vùng khu tắm, gần sen nhất'),
  ('DTB-DN-SAN', 'dan_nong', 'Dàn nóng', 'ĐIỂM-027', 60, 'tuong', 0.4, 0.2, 0, 0.6, 1.0, 0.1, false, false, false, '{}'::text[], '{}'::text[], 'KS.2_3.vi_tri_dan_nong', array['ban_cong', 'logia', 'san_thuong']::text[], true, null, 'Cần xác minh', 'Giả định MVP: dàn nóng kê sàn sát tường, trống 0,6 m phía trước để thổi gió'),
  ('DTB-DN-MAT-NGOAI', 'dan_nong', 'Dàn nóng', 'ĐIỂM-027', 70, 'tuong', 2.2, 0.2, 0, 0.6, 1.0, 0.1, true, false, true, '{}'::text[], '{}'::text[], 'KS.2_3.vi_tri_dan_nong', array['treo_mat_ngoai']::text[], false, null, 'Cần xác minh', 'Giả định MVP: dàn nóng treo mặt ngoài tường ngoài, tránh cửa')
on conflict (ma_quy_tac) do nothing;

-- TV, tủ lạnh, hút mùi chuyển từ quy_tac_o_cam sang danh mục thiết bị điện.
insert into thiet_bi_cap_dien (ma_quy_tac, ma_thiet_bi, ten_thiet_bi, muc_dich, kieu_dau_noi, cach_tim, ma_lop_dau_cuoi, noi_that_moc, bo_tri, canh_tua, loai_cua, lech_m, cao_do_m, loai_o, chong_nuoc, mach_rieng, bo_qua_khoang_cach, tu_khoa_ifc, noi_that_ifc, nguon_yeu_cau, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('CD-TIVI', 'tivi', 'Tivi', 'tivi', 'o_cam', 'canh_moc', null, array['ke_tivi']::text[], 'giua', 'dai', null, 0.3, 0.4, 'doi', false, false, false, array['tivi', 'ti vi', 'television']::text[], array['ke_tivi']::text[], array['P.so_tivi']::text[], 'Cần xác minh', 'Giả định MVP: ổ sau kệ TV 0,4 m, lệch 0,3 m khỏi tâm'),
  ('CD-TIVI-TREO', 'tivi', 'Tivi', 'tivi_treo', 'o_cam', 'canh_moc', null, array['ke_tivi']::text[], 'giua', 'dai', null, 0, 1.2, 'doi', false, false, false, array['tivi', 'ti vi', 'television']::text[], array['ke_tivi']::text[], array['P.so_tivi']::text[], 'Cần xác minh', 'Giả định MVP: ổ TV treo tường 1,2 m'),
  ('CD-TU-LANH', 'tu_lanh', 'Tủ lạnh', 'tu_lanh', 'o_cam', 'chi_ifc', 'ĐIỂM-018', '{}'::text[], 'mot_ben', 'gan_nhat', null, 0.15, 0.4, 'don', false, false, false, array['tu lanh', 'refrigerator', 'fridge']::text[], array['tu_lanh']::text[], array['P.thiet_bi_khac:tu_lanh']::text[], 'Cần xác minh', 'Giả định MVP: ổ tủ lạnh 0,4 m cạnh tủ'),
  ('CD-HUT-MUI', 'may_hut_mui', 'Máy hút mùi', 'may_hut_mui', 'o_cam', 'canh_moc', 'ĐIỂM-017', array['bep_nau']::text[], 'giua', 'dai', null, 0, 1.7, 'don', false, false, true, array['hut mui', 'range hood']::text[], array['bep_nau']::text[], array['P.thiet_bi_khac:may_hut_mui']::text[], 'Cần xác minh', 'Giả định MVP: ổ hút mùi 1,7 m trên trục bếp'),
  ('CD-BEP-TU', 'bep_tu', 'Bếp từ', 'bep_tu', 'dau_cho', 'canh_moc', 'ĐIỂM-008', array['bep_nau']::text[], 'giua', 'dai', null, 0, 0.6, 'don', false, true, true, array['bep tu', 'bep dien', 'induction hob', 'cooktop']::text[], '{}'::text[], array['P.thiet_bi_khac:bep_tu']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ trong tủ dưới bếp nấu'),
  ('CD-LO-NUONG', 'lo_nuong', 'Lò nướng', 'lo_nuong', 'o_cam', 'canh_moc', 'ĐIỂM-016', array['bep_nau']::text[], 'mot_ben', 'dai', null, 0.3, 0.4, 'don', false, true, true, array['lo nuong', 'oven']::text[], '{}'::text[], array['P.thiet_bi_khac:lo_nuong']::text[], 'Cần xác minh', 'Giả định MVP: ổ trong tủ dưới cạnh bếp nấu'),
  ('CD-LO-VI-SONG', 'lo_vi_song', 'Lò vi sóng', 'lo_vi_song', 'o_cam', 'canh_moc', 'ĐIỂM-005', array['bep_nau']::text[], 'mot_ben', 'dai', null, 0.8, 1.2, 'don', false, false, false, array['lo vi song', 'microwave']::text[], '{}'::text[], array['P.thiet_bi_khac:lo_vi_song']::text[], 'Cần xác minh', 'Giả định MVP: ổ trên mặt bàn bếp'),
  ('CD-RUA-BAT', 'may_rua_bat', 'Máy rửa bát', 'may_rua_bat', 'o_cam', 'canh_moc', 'ĐIỂM-019', array['chau_rua']::text[], 'mot_ben', 'gan_nhat', null, 0.6, 0.4, 'don', false, true, false, array['may rua bat', 'dishwasher']::text[], '{}'::text[], array['P.thiet_bi_khac:may_rua_bat']::text[], 'Cần xác minh', 'Giả định MVP: ổ cạnh chậu rửa bát, cách chậu 0,6 m'),
  ('CD-LOC-NUOC', 'may_loc_nuoc', 'Máy lọc nước', 'may_loc_nuoc', 'o_cam', 'canh_moc', 'ĐIỂM-020', array['chau_rua']::text[], 'mot_ben', 'gan_nhat', null, 0.6, 0.4, 'don', false, false, false, array['may loc nuoc', 'water purifier']::text[], '{}'::text[], array['P.thiet_bi_khac:may_loc_nuoc']::text[], 'Cần xác minh', 'Giả định MVP: ổ cạnh chậu rửa bát, cách chậu 0,6 m'),
  ('CD-MAY-GIAT', 'may_giat', 'Máy giặt', 'may_giat', 'o_cam', 'chi_ifc', 'ĐIỂM-010', '{}'::text[], 'mot_ben', 'gan_nhat', null, 0.15, 1.2, 'don', true, true, false, array['may giat', 'washing machine', 'washer']::text[], '{}'::text[], array['P.thiet_bi_khac:may_giat']::text[], 'Cần xác minh', 'Giả định MVP: ổ chống nước cạnh máy, trên nắp máy'),
  ('CD-MAY-SAY', 'may_say', 'Máy sấy', 'may_say', 'o_cam', 'chi_ifc', 'ĐIỂM-011', '{}'::text[], 'mot_ben', 'gan_nhat', null, 0.15, 1.2, 'don', true, true, false, array['may say', 'dryer']::text[], '{}'::text[], array['P.thiet_bi_khac:may_say']::text[], 'Cần xác minh', 'Giả định MVP: ổ chống nước cạnh máy'),
  ('CD-BON-CAU-TM', 'bon_cau_thong_minh', 'Bồn cầu thông minh', 'bon_cau_thong_minh', 'o_cam', 'canh_moc', 'ĐIỂM-021', array['bon_cau']::text[], 'mot_ben', 'gan_nhat', null, 0.25, 0.4, 'don', true, false, false, array['bon cau thong minh', 'smart toilet']::text[], '{}'::text[], array['P.thiet_bi_khac:bon_cau_thong_minh']::text[], 'Cần xác minh', 'Giả định MVP: ổ chống nước cạnh bồn cầu, ngoài vùng tắm'),
  ('CD-GUONG-LED', 'guong_led', 'Gương LED', 'guong_led', 'dau_cho', 'canh_moc', 'ĐIỂM-023', array['lavabo']::text[], 'giua', 'gan_nhat', null, 0, 1.5, 'don', false, false, true, array['guong led', 'guong den']::text[], '{}'::text[], array['P.thiet_bi_khac:guong_led']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ sau gương, giữa lavabo'),
  ('CD-BOM-DAY-CAO', 'bom_day_cao', 'Bơm đẩy cao', 'bom_day_cao', 'dau_cho', 'canh_moc', 'ĐIỂM-009', array['tec_nuoc']::text[], 'mot_ben', 'gan_nhat', null, 0.3, 0.4, 'don', false, true, false, array['may bom', 'bom day cao', 'water pump']::text[], '{}'::text[], array['P.thiet_bi_khac:bom_day_cao']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ cạnh bể/máy bơm'),
  ('CD-BOM-TANG-AP', 'bom_tang_ap', 'Bơm tăng áp', 'bom_tang_ap', 'dau_cho', 'canh_moc', 'ĐIỂM-009', array['tec_nuoc']::text[], 'mot_ben', 'gan_nhat', null, 0.3, 0.4, 'don', false, true, false, array['bom tang ap', 'may bom tang ap', 'booster pump']::text[], '{}'::text[], array['P.thiet_bi_khac:bom_tang_ap']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ cạnh téc/máy bơm'),
  ('CD-CUA-CUON', 'cua_cuon', 'Cửa cuốn', 'cua_cuon', 'dau_cho', 'canh_cua', 'ĐIỂM-024', '{}'::text[], 'mot_ben', 'gan_nhat', 'door', 0, null, 'don', false, false, false, array['mo to cua cuon', 'rolling shutter motor']::text[], '{}'::text[], array['P.thiet_bi_khac:cua_cuon']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ ở đầu mép trên cửa rộng nhất'),
  ('CD-REM', 'rem_tu_dong', 'Rèm tự động', 'rem_tu_dong', 'o_cam', 'canh_cua', 'ĐIỂM-026', '{}'::text[], 'mot_ben', 'gan_nhat', 'window', 0, null, 'don', false, false, false, array['rem tu dong', 'curtain motor']::text[], '{}'::text[], array['P.thiet_bi_khac:rem_tu_dong']::text[], 'Cần xác minh', 'Giả định MVP: ổ ở đầu mép trên cửa sổ'),
  ('CD-CONG', 'cong_tu_dong', 'Cổng tự động', 'cong_tu_dong', 'dau_cho', 'chi_ifc', 'ĐIỂM-025', '{}'::text[], 'mot_ben', 'gan_nhat', null, 0.15, 0.4, 'don', false, false, false, array['cong tu dong', 'gate motor']::text[], '{}'::text[], array['P.thiet_bi_khac:cong_tu_dong']::text[], 'Cần xác minh', 'Giả định MVP: chỉ đặt khi có trong IFC'),
  ('CD-THANG-MAY', 'thang_may', 'Thang máy', 'thang_may', 'dau_cho', 'chi_ifc', 'ĐIỂM-014', '{}'::text[], 'mot_ben', 'gan_nhat', null, 0.15, 0.4, 'don', false, true, false, array['thang may', 'elevator', 'lift']::text[], '{}'::text[], array['P.thiet_bi_khac:thang_may']::text[], 'Cần xác minh', 'Giả định MVP: chỉ đặt khi có trong IFC'),
  ('CD-SAC-O-TO', 'sac_o_to_dien', 'Sạc ô tô điện', 'sac_o_to_dien', 'dau_cho', 'do_tuong', 'ĐIỂM-013', '{}'::text[], 'giua', 'gan_nhat', null, 0, 1.2, 'don', false, true, false, array['sac o to', 'tru sac', 'ev charger']::text[], '{}'::text[], array['P.thiet_bi_khac:sac_o_to_dien']::text[], 'Cần xác minh', 'Giả định MVP: đầu chờ trên tường gara'),
  ('CD-SAC-XE-MAY', 'sac_xe_may_dien', 'Sạc xe máy điện', 'sac_xe_may_dien', 'o_cam', 'do_tuong', 'ĐIỂM-013', '{}'::text[], 'giua', 'gan_nhat', null, 0, 1.2, 'don', true, true, false, array['sac xe may']::text[], '{}'::text[], array['P.thiet_bi_khac:sac_xe_may_dien']::text[], 'Cần xác minh', 'Giả định MVP: ổ chống nước trên tường gara')
on conflict (ma_quy_tac) do nothing;

delete from quy_tac_o_cam where ma_quy_tac in ('OC-TIVI', 'OC-TIVI-TREO', 'OC-TU-LANH', 'OC-HUT-MUI');

insert into den_theo_loai_tran (loai_tran, ma_den, den_giu_nguyen, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('be_tong', 'DEN-OP-18W', array['DEN-OP-18W']::text[], 'Cần xác minh', 'Giả định MVP: trần bê tông không khoét được → đèn ốp trần'),
  ('thach_cao_phang', 'DEN-DL-12W', array['DEN-DL-9W', 'DEN-DL-12W']::text[], 'Cần xác minh', 'Giả định MVP: trần thạch cao → đèn âm trần'),
  ('thach_cao_giat_cap', 'DEN-DL-12W', array['DEN-DL-9W', 'DEN-DL-12W']::text[], 'Cần xác minh', 'Giả định MVP: trần thạch cao → đèn âm trần'),
  ('thach_cao_chong_am', 'DEN-DL-9W', array['DEN-DL-9W', 'DEN-DL-12W']::text[], 'Cần xác minh', 'Giả định MVP: trần thạch cao chống ẩm → đèn âm trần'),
  ('ngoai_troi', 'DEN-OP-18W', array['DEN-OP-18W']::text[], 'Cần xác minh', 'Giả định MVP: ngoài trời → đèn ốp')
on conflict (loai_tran) do nothing;

insert into loai_cong_tac (ma_loai, ten, nhom, ma_lop_dau_cuoi, so_cuc, den_bao, dong_dinh_muc_a, so_nut_toi_da, cao_do_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('CT-THUONG', 'Công tắc', 'thuong', 'ĐIỂM-002', 1, false, 10, 4, 1.25, 'Cần xác minh', 'Giả định MVP: mặt tối đa 4 nút'),
  ('CT-DAO-CHIEU', 'Công tắc đảo chiều', 'dao_chieu', 'ĐIỂM-002', 1, false, 10, 3, 1.25, 'Cần xác minh', 'Giả định MVP: dùng cho cầu thang'),
  ('CT-BINH-NL', 'Công tắc bình nóng lạnh', 'binh_nong_lanh', 'ĐIỂM-002', 2, true, 20, 1, 1.25, 'Cần xác minh', 'Giả định MVP: 2 cực, có đèn báo, 20 A cho bình ≤ 3,5 kW')
on conflict (ma_loai) do nothing;

insert into quy_tac_cong_tac_phong (ma_quy_tac, loai_khong_gian, tu_khoa_nhan_dien, uu_tien, mac_dinh, vai_tro, dat_ngoai_cua, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('CTP-VE-SINH', 'Nhà vệ sinh', array['wc', 've sinh', 'toilet', 'nha tam', 'phong tam', 'bathroom']::text[], 10, false, 've_sinh', true, 'Cần xác minh', 'Giả định MVP: công tắc WC ở ngoài cửa (người dùng chốt 2026-12-16)'),
  ('CTP-CAU-THANG', 'Cầu thang', array['cau thang', 'thang bo', 'stair', 'stairs', 'staircase']::text[], 20, false, 'cau_thang', false, 'Cần xác minh', 'Giả định MVP: đảo chiều ở chân và đầu thang'),
  ('CTP-PHU', 'Phòng phụ', array['kho', 'ban cong', 'logia', 'lo gia', 'loggia', 'san thuong', 'balcony', 'terrace', 'ky thuat', 'be', 'storage']::text[], 30, false, 'phu', false, 'Cần xác minh', 'Giả định MVP: cửa sang phòng phụ không phải cửa chính'),
  ('CTP-LOI-DI', 'Lối đi chung', array['hanh lang', 'sanh', 'hall', 'corridor', 'loi di', 'tien sanh', 'lobby']::text[], 40, false, 'loi_di', false, 'Cần xác minh', 'Giả định MVP: cửa từ lối đi chung là cửa chính'),
  ('CTP-MAC-DINH', 'Phòng ở', '{}'::text[], 1000, true, 'o', false, 'Cần xác minh', 'Giả định MVP: mọi phòng còn lại')
on conflict (ma_quy_tac) do nothing;
