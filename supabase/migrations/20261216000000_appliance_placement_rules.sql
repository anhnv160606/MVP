-- =====================================================================
-- F051 — Điều hòa, bình nóng lạnh, quạt hút do engine đặt theo quy tắc hình học (docs/architecture.md §10.13)
--
-- Quyết định người dùng 2026-12-15: ba loại này rút khỏi LLM; máy bơm và thiết bị cố định khác giữ nguyên.
-- WC không còn chỗ ngoài vùng sen → nâng bình để đáy ≥ 2,25 m (giới hạn trên vùng 1, IEC 60364-7-701).
-- Khoảng cách/cao độ là GIẢ ĐỊNH MVP — 'Cần xác minh', liệt kê ở docs/playbook-assumptions.md.
-- =====================================================================

create table quy_tac_dat_thiet_bi (
  ma_quy_tac text primary key,
  nhom_thiet_bi text not null check (nhom_thiet_bi in ('dieu_hoa', 'binh_nong_lanh', 'quat_hut')),
  ten_thiet_bi text not null,
  ma_lop_dau_cuoi text not null references lop_dau_cuoi(ma_lop_dau_cuoi),
  uu_tien int not null,
  cach_lap text not null check (cach_lap in ('tuong', 'tran')),
  cao_do_m numeric check (cao_do_m > 0),
  cach_ben_m numeric not null check (cach_ben_m >= 0),
  cach_tran_m numeric not null check (cach_tran_m >= 0),
  trong_phia_truoc_m numeric not null check (trong_phia_truoc_m >= 0),
  cach_cung_loai_m numeric not null check (cach_cung_loai_m >= 0),
  cach_diem_cho_m numeric not null check (cach_diem_cho_m > 0),
  tranh_tren_cua boolean not null default false,
  tranh_vung_am boolean not null default true,
  chi_tuong_ngoai boolean not null default false,
  noi_that_moc text[] not null default '{}',
  noi_that_tranh text[] not null default '{}',
  ma_cau_hoi text references cau_hoi_khao_sat(ma_cau_hoi),
  gia_tri_cho_phep text[] not null default '{}',
  ap_dung_khi_chua_tra_loi boolean not null default true,
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_dat_thiet_bi_cao_do check ((cach_lap = 'tran') = (cao_do_m is null)),
  constraint quy_tac_dat_thiet_bi_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_dat_thiet_bi is 'Cách engine đặt thiết bị cố định (F051); nhiều quy tắc cùng lớp đầu cuối thử theo uu_tien';
comment on column quy_tac_dat_thiet_bi.cao_do_m is 'Cao độ tâm máy so với sàn hoàn thiện (m); NULL khi gắn trần';
comment on column quy_tac_dat_thiet_bi.cach_ben_m is 'Khoảng trống mỗi bên thân máy (m)';
comment on column quy_tac_dat_thiet_bi.cach_tran_m is 'Khoảng trống từ đỉnh máy tới trần (m)';
comment on column quy_tac_dat_thiet_bi.trong_phia_truoc_m is 'Khoảng trống phía trước máy để thổi gió/bảo trì (m)';
comment on column quy_tac_dat_thiet_bi.cach_cung_loai_m is 'Khoảng cách tối thiểu giữa hai máy cùng loại; máy gắn trần: cả tới đèn (m)';
comment on column quy_tac_dat_thiet_bi.cach_diem_cho_m is 'Từ mép máy tới tâm điểm chờ đặt bên cạnh (m)';
comment on column quy_tac_dat_thiet_bi.tranh_tren_cua is 'Không đặt phía trên cửa đi ở mọi cao độ';
comment on column quy_tac_dat_thiet_bi.tranh_vung_am is 'Không đặt trong vùng khu tắm khi đáy máy thấp hơn BO_TRI_VUNG_AM_CAO_M';
comment on column quy_tac_dat_thiet_bi.chi_tuong_ngoai is 'Chỉ đặt trên tường ngoài nhà';
comment on column quy_tac_dat_thiet_bi.noi_that_moc is 'Loại nội thất (nhan_dien_noi_that) cần đặt gần; dùng loại đầu tiên có trong phòng';
comment on column quy_tac_dat_thiet_bi.noi_that_tranh is 'Loại nội thất không thổi gió vào / không treo phía trên';
comment on column quy_tac_dat_thiet_bi.ma_cau_hoi is 'Câu hỏi khảo sát chọn kiểu máy; quy tắc áp dụng khi trả lời thuộc gia_tri_cho_phep';

alter table quy_tac_dat_thiet_bi enable row level security;
create policy "doc_playbook" on quy_tac_dat_thiet_bi for select to authenticated using (true);
revoke all on public.quy_tac_dat_thiet_bi from public, anon, authenticated, service_role;
grant select on public.quy_tac_dat_thiet_bi to service_role, authenticated;

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('BO_TRI_VUNG_AM_CAO_M', 'bo_tri', 2.25, 'm',
   'Giới hạn trên của vùng 1/2 khu tắm so với sàn; thiết bị có đáy từ cao độ này trở lên nằm ngoài vùng',
   'TCVN 7447-7-701:2011', 'Tham khảo', null)
on conflict (ma_tham_so) do nothing;

insert into nhan_dien_noi_that (ma_quy_tac, loai_noi_that, ten, tu_khoa_nhan_dien, uu_tien,
  tham_so_khoang_cach, vung_tam, cao_chan_tuong, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('NT-BON-CAU', 'bon_cau', 'Bồn cầu', array['bon cau', 'xi bet', 'toilet', 'water closet', 'wc pan'], 85,
   null, null, false, 'Cần xác minh', 'Giả định MVP: tên thiết bị vệ sinh thông dụng')
on conflict (ma_quy_tac) do nothing;

-- Quạt hút chưa có lớp đầu cuối: cấp điện chung mạch chiếu sáng (thông lệ nhà ở; WC vẫn có RCD theo RCD-WC).
insert into lop_dau_cuoi (ma_lop_dau_cuoi, ten_lop_dau_cuoi, lop_phu_tai_ma, kieu_cap_dien, nhom_mach,
  kieu_diem_ket_noi, khong_gian_ap_dung, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('ĐIỂM-015', 'Cấp điện quạt hút', 'TẢI-017', 'Một pha hai dây', 'Chiếu sáng', 'Đấu cố định',
   'Nhà vệ sinh, kho, phòng kín', 'Điểm chờ trên trần hoặc cạnh quạt gắn tường', 'Cần xác minh',
   'Giả định MVP: quạt hút công suất nhỏ đi chung mạch chiếu sáng của phòng')
on conflict (ma_lop_dau_cuoi) do nothing;

insert into quy_tac_doi_tuong (ma_quy_tac, ten_quy_tac, truong_ifc_doi_chieu, tu_khoa_nhan_dien,
  phuong_thuc_khop, lop_dau_cuoi_ma, khong_gian_thuong_gap, dieu_kien_bo_sung, xu_ly_canh_bao,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('NHẬN-018', 'quạt hút', 'Tên hoặc thuộc tính đối tượng', array['quạt hút', 'quạt thông gió', 'exhaust fan'],
   'Không phân biệt hoa thường', 'ĐIỂM-015', 'Nhà vệ sinh; kho', 'Cần kiểm tra không gian và tọa độ',
   'Quạt có sẵn trong IFC chỉ sinh điểm chờ, engine không đặt thêm', 'Cần xác minh',
   'Giả định MVP: tên quạt hút thường gặp')
on conflict (ma_quy_tac) do nothing;

insert into quy_tac_cao_do_lap_dat (
  ma_quy_tac, loai_thiet_bi, ma_lop_dau_cuoi, loai_khong_gian, vi_tri_lap, cao_do_lap_dat_m,
  dung_sai_m, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('CDL-FAN', 'appliance', 'ĐIỂM-015', null, 'tran', null, 0.05, 0.3, 0.2, 0.3, 'Cần xác minh',
   'Giả định MVP: quạt hút âm trần; khối 300×300×200 mm'),
  ('CDL-TP-FAN', 'junction_box', 'ĐIỂM-015', null, 'tran', null, 0.05, 0.1, 0.1, 0.06, 'Cần xác minh',
   'Giả định MVP: điểm chờ quạt hút trên trần cạnh quạt')
on conflict (ma_quy_tac) do nothing;

insert into quy_tac_dat_thiet_bi (ma_quy_tac, nhom_thiet_bi, ten_thiet_bi, ma_lop_dau_cuoi, uu_tien,
  cach_lap, cao_do_m, cach_ben_m, cach_tran_m, trong_phia_truoc_m, cach_cung_loai_m, cach_diem_cho_m,
  tranh_tren_cua, tranh_vung_am, chi_tuong_ngoai, noi_that_moc, noi_that_tranh,
  ma_cau_hoi, gia_tri_cho_phep, ap_dung_khi_chua_tra_loi, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('DTB-NL-THAP', 'binh_nong_lanh', 'Bình nóng lạnh', 'ĐIỂM-007', 10, 'tuong', 1.8, 0.1, 0.15, 0.4, 0.6, 0.1,
   true, true, false, array['sen_tam', 'bon_tam', 'lavabo', 'chau_rua'], array['bon_cau'],
   'P.binh_nong_lanh', array['gian_tiep_15', 'gian_tiep_20', 'gian_tiep_30', 'truc_tiep'], true,
   'TCVN 7447-7-701:2011', 'Cần xác minh',
   'Giả định MVP: treo 1,8 m ngoài vùng khu tắm, gần sen nhất, không ở trên cửa/bồn cầu'),
  ('DTB-NL-CAO', 'binh_nong_lanh', 'Bình nóng lạnh', 'ĐIỂM-007', 20, 'tuong', 2.45, 0.1, 0.05, 0.4, 0.6, 0.1,
   true, true, false, array['sen_tam', 'bon_tam', 'lavabo', 'chau_rua'], array['bon_cau'],
   'P.binh_nong_lanh', array['gian_tiep_15', 'gian_tiep_20', 'gian_tiep_30', 'truc_tiep'], true,
   'TCVN 7447-7-701:2011', 'Cần xác minh',
   'Giả định MVP: WC nhỏ hết chỗ ngoài vùng sen → đáy bình 2,25 m (người dùng chọn 2026-12-15)'),
  ('DTB-DH-TUONG', 'dieu_hoa', 'Điều hòa', 'ĐIỂM-006', 30, 'tuong', 2.2, 0.15, 0.1, 1.5, 2.0, 0.1,
   false, true, false, '{}', array['giuong', 'ban_tho', 'bep_nau'],
   'KS.2_2.loai_dieu_hoa', array['treo_tuong', 'multi'], true, null, 'Cần xác minh',
   'Giả định MVP: dàn lạnh treo tường 2,2 m, trống 1,5 m phía trước, hạn chế thổi vào giường/bàn thờ/bếp nấu'),
  ('DTB-QH-TRAN', 'quat_hut', 'Quạt hút', 'ĐIỂM-015', 40, 'tran', null, 0.15, 0, 0, 0.4, 0.1,
   false, true, false, array['sen_tam', 'bon_tam', 'bon_cau', 'bep_nau'], '{}',
   'KS.2_4.kieu_quat_hut', array['am_tran'], true, null, 'Cần xác minh',
   'Giả định MVP: quạt âm trần gần nguồn ẩm/mùi, xa cửa đi, cách đèn 0,4 m'),
  ('DTB-QH-TUONG', 'quat_hut', 'Quạt hút', 'ĐIỂM-015', 50, 'tuong', 2.45, 0.1, 0.05, 0.3, 1.0, 0.1,
   false, true, true, array['sen_tam', 'bon_tam', 'bon_cau', 'bep_nau'], '{}',
   'KS.2_4.kieu_quat_hut', array['gan_tuong'], false, null, 'Cần xác minh',
   'Giả định MVP: quạt gắn tường ngoài nhà, đáy trên vùng khu tắm');
