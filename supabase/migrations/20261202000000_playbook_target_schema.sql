-- =====================================================================
-- F006 — Playbook đích: CẤU TRÚC (docs/architecture.md §14.2–§14.6)
--
-- File này chỉ tạo/sửa cấu trúc. Chuyển dữ liệu cũ, xóa bảng cũ và seed nằm ở
-- 20261202000001_playbook_target_data.sql (chạy ngay sau file này).
--
-- Quy ước bổ sung (ghi ở §14.2):
--   * Mọi bảng lớp tính toán có cột `ghi_chu_gia_dinh`: NULL = không có giá trị giả định;
--     khác NULL phải bắt đầu bằng 'Giả định MVP:' và dòng phải ở trạng thái 'Cần xác minh'
--     (quyết định U1 của người dùng, liệt kê trong docs/playbook-assumptions.md).
--   * Bảng cấu trúc lại (§14.6) tạo dưới tên `*_v2`; cột "bắt buộc" theo §14.6 chỉ bắt buộc khi
--     dòng KHÔNG ở trạng thái 'Cần xác minh' (dữ liệu cũ thiếu số được giữ, không xóa ngầm).
-- Playbook chỉ ghi qua migration: RLS chỉ cho `select` với `authenticated`.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Mở rộng domain trạng thái kiểm chứng (§14.2.3)
-- ---------------------------------------------------------------------
do $$
declare
  ten_rang_buoc text;
begin
  for ten_rang_buoc in
    select con.conname
    from pg_constraint con
    join pg_type t on t.oid = con.contypid
    where t.typname = 'trang_thai_kiem_chung'
  loop
    execute format('alter domain trang_thai_kiem_chung drop constraint %I', ten_rang_buoc);
  end loop;
end $$;

alter domain trang_thai_kiem_chung add constraint trang_thai_kiem_chung_check
  check (value in ('Tham khảo', 'Cần xác minh', 'Chờ phê duyệt', 'Đã phê duyệt'));

-- ---------------------------------------------------------------------
-- 2. Bảng mới — tham số và quy tắc (§14.4)
-- ---------------------------------------------------------------------
create table nguon_cap (
  ma_nguon text primary key,
  ten text not null,
  so_pha int not null check (so_pha in (1, 3)),
  dien_ap_pha_v numeric not null,
  dien_ap_day_v numeric not null,
  tan_so_hz numeric not null,
  he_thong_noi_dat text not null check (he_thong_noi_dat in ('TT', 'TN-C-S', 'TN-S')),
  ik3_diem_dau_noi_ka numeric,
  cong_suat_ba_kva numeric,
  uk_pct numeric,
  r_nguon_mohm numeric,
  x_nguon_mohm numeric,
  dien_tro_noi_dat_ra_ohm numeric,
  cong_suat_toi_da_kw numeric,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint nguon_cap_du_lieu_ngan_mach check (
    ik3_diem_dau_noi_ka is not null or cong_suat_ba_kva is not null
    or (r_nguon_mohm is not null and x_nguon_mohm is not null)),
  constraint nguon_cap_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table nguon_cap is 'Nguồn cấp điện (điểm đấu nối lưới hạ áp): số pha, điện áp, hệ nối đất, dữ liệu ngắn mạch';
comment on column nguon_cap.ma_nguon is 'Mã nguồn cấp, ví dụ LUOI-1P-TT';
comment on column nguon_cap.ten is 'Tên hiển thị';
comment on column nguon_cap.so_pha is 'Số pha (1 hoặc 3)';
comment on column nguon_cap.dien_ap_pha_v is 'Điện áp pha – trung tính U0 (V)';
comment on column nguon_cap.dien_ap_day_v is 'Điện áp dây Un (V); bằng U0 với nguồn 1 pha';
comment on column nguon_cap.tan_so_hz is 'Tần số (Hz)';
comment on column nguon_cap.he_thong_noi_dat is 'Hệ thống nối đất: TT, TN-C-S, TN-S';
comment on column nguon_cap.ik3_diem_dau_noi_ka is 'Dòng ngắn mạch 3 pha tại điểm đấu nối (kA), nếu điện lực cung cấp';
comment on column nguon_cap.cong_suat_ba_kva is 'Công suất máy biến áp lưới (kVA), dùng khi không có Ik3';
comment on column nguon_cap.uk_pct is 'Điện áp ngắn mạch máy biến áp (%)';
comment on column nguon_cap.r_nguon_mohm is 'Điện trở nguồn quy về điểm đấu nối (mΩ)';
comment on column nguon_cap.x_nguon_mohm is 'Điện kháng nguồn quy về điểm đấu nối (mΩ)';
comment on column nguon_cap.dien_tro_noi_dat_ra_ohm is 'Điện trở nối đất RA của hệ TT (Ω)';
comment on column nguon_cap.cong_suat_toi_da_kw is 'Công suất đăng ký/cho phép tối đa (kW)';
comment on column nguon_cap.ghi_chu is 'Ghi chú';
comment on column nguon_cap.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column nguon_cap.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table tham_so_thiet_ke (
  ma_tham_so text primary key,
  nhom text not null check (nhom in (
    'sut_ap', 'ngan_mach', 'phan_mach', 'tuyen_day', 'du_phong', 'vi_tri_tu', 'lap_day', 'vong_lap')),
  gia_tri_so numeric,
  gia_tri_text text,
  don_vi text,
  mo_ta text not null,
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint tham_so_thiet_ke_co_gia_tri check (gia_tri_so is not null or gia_tri_text is not null),
  constraint tham_so_thiet_ke_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table tham_so_thiet_ke is 'Tham số thiết kế dùng chung cho engine (ngưỡng, hệ số, dự phòng, khoảng cách)';
comment on column tham_so_thiet_ke.ma_tham_so is 'Mã tham số, ví dụ SUT_AP_MAX_CHIEU_SANG_PCT';
comment on column tham_so_thiet_ke.nhom is 'Nhóm tham số';
comment on column tham_so_thiet_ke.gia_tri_so is 'Giá trị số (đơn vị ở cột don_vi và hậu tố mã)';
comment on column tham_so_thiet_ke.gia_tri_text is 'Giá trị dạng chữ (ví dụ true/false)';
comment on column tham_so_thiet_ke.don_vi is 'Đơn vị';
comment on column tham_so_thiet_ke.mo_ta is 'Mô tả';
comment on column tham_so_thiet_ke.so_hieu_van_ban is 'Văn bản tiêu chuẩn nguồn';
comment on column tham_so_thiet_ke.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column tham_so_thiet_ke.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table quy_tac_phan_mach (
  nhom_mach text primary key,
  loai_mach text not null check (loai_mach in ('lighting', 'socket', 'dedicated')),
  mach_rieng boolean not null,
  so_diem_toi_da int,
  cong_suat_toi_da_w numeric,
  he_so_nhu_cau numeric,
  he_so_cong_suat_mac_dinh numeric,
  tiet_dien_pha_toi_thieu_mm2 numeric not null,
  in_toi_thieu_a numeric,
  duong_cong_mac_dinh text check (duong_cong_mac_dinh in ('B', 'C', 'D')),
  duong_cong_cho_phep text[] not null,
  gioi_han_sut_ap_pct numeric,
  cho_phep_tron_nhom text[],
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_phan_mach_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_phan_mach is 'Quy tắc phân mạch theo nhóm mạch (khớp lop_dau_cuoi.nhom_mach)';
comment on column quy_tac_phan_mach.nhom_mach is 'Nhóm mạch (khớp lop_dau_cuoi.nhom_mach)';
comment on column quy_tac_phan_mach.loai_mach is 'Loại mạch: lighting, socket, dedicated';
comment on column quy_tac_phan_mach.mach_rieng is 'Mỗi thiết bị một mạch riêng';
comment on column quy_tac_phan_mach.so_diem_toi_da is 'Số điểm tối đa mỗi mạch (NULL khi mạch riêng)';
comment on column quy_tac_phan_mach.cong_suat_toi_da_w is 'Công suất tối đa mỗi mạch (W)';
comment on column quy_tac_phan_mach.he_so_nhu_cau is 'Hệ số nhu cầu ks của mạch';
comment on column quy_tac_phan_mach.he_so_cong_suat_mac_dinh is 'Hệ số công suất mặc định';
comment on column quy_tac_phan_mach.tiet_dien_pha_toi_thieu_mm2 is 'Tiết diện dây pha tối thiểu (mm²)';
comment on column quy_tac_phan_mach.in_toi_thieu_a is 'Dòng định mức thiết bị bảo vệ tối thiểu (A)';
comment on column quy_tac_phan_mach.duong_cong_mac_dinh is 'Đường cong cắt mặc định (B/C/D)';
comment on column quy_tac_phan_mach.duong_cong_cho_phep is 'Các đường cong cắt cho phép';
comment on column quy_tac_phan_mach.gioi_han_sut_ap_pct is 'Giới hạn sụt áp riêng (%); NULL → dùng tham số chung';
comment on column quy_tac_phan_mach.cho_phep_tron_nhom is 'Các nhóm mạch được gom chung';
comment on column quy_tac_phan_mach.so_hieu_van_ban is 'Văn bản tiêu chuẩn nguồn';
comment on column quy_tac_phan_mach.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_phan_mach.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table quy_tac_bao_ve_dong_ro (
  ma_quy_tac text primary key,
  nhom_mach text references quy_tac_phan_mach(nhom_mach),
  loai_khong_gian text,
  muc_yeu_cau text not null check (muc_yeu_cau in ('bat_buoc', 'khuyen_nghi', 'khong')),
  idn_ma int,
  loai_rcd text check (loai_rcd in ('AC', 'A', 'F', 'B')),
  cach_thuc_hien text not null check (cach_thuc_hien in ('shared_rccb', 'per_circuit_rcbo')),
  uu_tien int not null,
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_bao_ve_dong_ro_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_bao_ve_dong_ro is 'Quy tắc yêu cầu bảo vệ chống dòng rò theo nhóm mạch / loại không gian';
comment on column quy_tac_bao_ve_dong_ro.ma_quy_tac is 'Mã quy tắc';
comment on column quy_tac_bao_ve_dong_ro.nhom_mach is 'Nhóm mạch áp dụng (NULL = mọi nhóm)';
comment on column quy_tac_bao_ve_dong_ro.loai_khong_gian is 'Loại không gian áp dụng (NULL = mọi phòng)';
comment on column quy_tac_bao_ve_dong_ro.muc_yeu_cau is 'Mức yêu cầu: bat_buoc, khuyen_nghi, khong';
comment on column quy_tac_bao_ve_dong_ro.idn_ma is 'Dòng rò tác động IΔn (mA)';
comment on column quy_tac_bao_ve_dong_ro.loai_rcd is 'Loại RCD: AC, A, F, B';
comment on column quy_tac_bao_ve_dong_ro.cach_thuc_hien is 'Cách thực hiện: RCCB dùng chung hoặc RCBO từng mạch';
comment on column quy_tac_bao_ve_dong_ro.uu_tien is 'Ưu tiên (quy tắc cụ thể hơn có ưu tiên cao hơn)';
comment on column quy_tac_bao_ve_dong_ro.so_hieu_van_ban is 'Văn bản tiêu chuẩn nguồn';
comment on column quy_tac_bao_ve_dong_ro.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_bao_ve_dong_ro.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table quy_tac_vi_tri_tu (
  ma_quy_tac text primary key,
  vai_tro_tu text not null check (vai_tro_tu in ('main', 'storey', 'sub', 'all')),
  loai_khong_gian text not null,
  cho_phep boolean not null,
  diem_phat numeric not null default 0,
  khoang_cach_toi_thieu_cua_m numeric,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_vi_tri_tu_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_vi_tri_tu is 'Quy tắc vị trí đặt tủ điện theo loại không gian';
comment on column quy_tac_vi_tri_tu.ma_quy_tac is 'Mã quy tắc';
comment on column quy_tac_vi_tri_tu.vai_tro_tu is 'Vai trò tủ: main, storey, sub, all';
comment on column quy_tac_vi_tri_tu.loai_khong_gian is 'Loại không gian';
comment on column quy_tac_vi_tri_tu.cho_phep is 'Cho phép đặt tủ';
comment on column quy_tac_vi_tri_tu.diem_phat is 'Điểm phạt khi đặt tủ ở đây';
comment on column quy_tac_vi_tri_tu.khoang_cach_toi_thieu_cua_m is 'Khoảng cách tối thiểu tới cửa (m)';
comment on column quy_tac_vi_tri_tu.ghi_chu is 'Ghi chú';
comment on column quy_tac_vi_tri_tu.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_vi_tri_tu.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table kich_thuoc_tu_du_kien (
  vai_tro_tu text not null,
  so_pha int not null,
  kieu_lap_dat text not null check (kieu_lap_dat in ('recessed', 'surface')),
  rong_m numeric not null,
  cao_m numeric not null,
  sau_m numeric not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (vai_tro_tu, so_pha, kieu_lap_dat),
  constraint kich_thuoc_tu_du_kien_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table kich_thuoc_tu_du_kien is 'Kích thước tủ dự kiến (dùng ở Phase 2 trước khi chọn tủ thật)';
comment on column kich_thuoc_tu_du_kien.vai_tro_tu is 'Vai trò tủ';
comment on column kich_thuoc_tu_du_kien.so_pha is 'Số pha';
comment on column kich_thuoc_tu_du_kien.kieu_lap_dat is 'Kiểu lắp đặt: recessed (âm tường), surface (nổi)';
comment on column kich_thuoc_tu_du_kien.rong_m is 'Chiều rộng (m)';
comment on column kich_thuoc_tu_du_kien.cao_m is 'Chiều cao (m)';
comment on column kich_thuoc_tu_du_kien.sau_m is 'Chiều sâu (m)';
comment on column kich_thuoc_tu_du_kien.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column kich_thuoc_tu_du_kien.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table quy_tac_tuyen_day (
  vung text primary key,
  cho_phep boolean not null,
  he_so_chi_phi numeric not null,
  nhiet_do_moi_truong_c numeric,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_tuyen_day_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_tuyen_day is 'Quy tắc đi tuyến theo vùng (SegmentZone hoặc space:<loai_khong_gian>)';
comment on column quy_tac_tuyen_day.vung is 'Vùng: giá trị SegmentZone hoặc space:<loai_khong_gian>';
comment on column quy_tac_tuyen_day.cho_phep is 'Cho phép đi tuyến';
comment on column quy_tac_tuyen_day.he_so_chi_phi is 'Hệ số chi phí cạnh đồ thị';
comment on column quy_tac_tuyen_day.nhiet_do_moi_truong_c is 'Nhiệt độ môi trường (°C) cho hệ số nhiệt độ';
comment on column quy_tac_tuyen_day.ghi_chu is 'Ghi chú';
comment on column quy_tac_tuyen_day.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_tuyen_day.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- ---------------------------------------------------------------------
-- 3. Bảng mới — cáp và lắp đặt (§14.5)
-- ---------------------------------------------------------------------
create table phuong_phap_lap_dat (
  ma_phuong_phap text primary key check (ma_phuong_phap in ('A1', 'A2', 'B1', 'B2', 'C', 'D1', 'D2', 'E', 'F')),
  mo_ta text not null,
  vung_ap_dung text[] not null,
  kieu_ong_mang text[] not null,
  kieu_lap text[] not null,
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint phuong_phap_lap_dat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table phuong_phap_lap_dat is 'Phương pháp lắp đặt cáp (TCVN 7447-5-52 / IEC 60364-5-52)';
comment on column phuong_phap_lap_dat.ma_phuong_phap is 'Mã phương pháp: A1, A2, B1, B2, C, D1, D2, E, F';
comment on column phuong_phap_lap_dat.mo_ta is 'Mô tả';
comment on column phuong_phap_lap_dat.vung_ap_dung is 'Vùng tuyến áp dụng (SegmentZone)';
comment on column phuong_phap_lap_dat.kieu_ong_mang is 'Kiểu ống/máng: conduit, tray, trunking, none';
comment on column phuong_phap_lap_dat.kieu_lap is 'Kiểu lắp (ContainmentRun.install)';
comment on column phuong_phap_lap_dat.so_hieu_van_ban is 'Văn bản tiêu chuẩn nguồn';
comment on column phuong_phap_lap_dat.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column phuong_phap_lap_dat.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table kha_nang_mang_dong_cap (
  vat_lieu text not null check (vat_lieu in ('Cu', 'Al')),
  cach_dien text not null check (cach_dien in ('PVC', 'XLPE')),
  so_loi_mang_tai int not null check (so_loi_mang_tai in (2, 3)),
  ma_phuong_phap text not null references phuong_phap_lap_dat(ma_phuong_phap),
  tiet_dien_mm2 numeric not null,
  iz_a numeric not null,
  so_hieu_van_ban text references nguon_tieu_chuan(so_hieu_van_ban),
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (vat_lieu, cach_dien, so_loi_mang_tai, ma_phuong_phap, tiet_dien_mm2),
  constraint kha_nang_mang_dong_cap_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table kha_nang_mang_dong_cap is 'Khả năng mang dòng Iz của cáp ở nhiệt độ chuẩn (bảng tiêu chuẩn, kỹ sư nhập)';
comment on column kha_nang_mang_dong_cap.vat_lieu is 'Vật liệu ruột dẫn: Cu, Al';
comment on column kha_nang_mang_dong_cap.cach_dien is 'Cách điện: PVC, XLPE';
comment on column kha_nang_mang_dong_cap.so_loi_mang_tai is 'Số lõi mang tải: 2 hoặc 3';
comment on column kha_nang_mang_dong_cap.ma_phuong_phap is 'Phương pháp lắp đặt';
comment on column kha_nang_mang_dong_cap.tiet_dien_mm2 is 'Tiết diện (mm²)';
comment on column kha_nang_mang_dong_cap.iz_a is 'Khả năng mang dòng Iz (A) ở 30 °C không khí';
comment on column kha_nang_mang_dong_cap.so_hieu_van_ban is 'Văn bản tiêu chuẩn nguồn';
comment on column kha_nang_mang_dong_cap.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column kha_nang_mang_dong_cap.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table he_so_hieu_chinh_nhiet_do (
  cach_dien text not null,
  moi_truong text not null check (moi_truong in ('khong_khi', 'dat')),
  nhiet_do_c numeric not null,
  he_so numeric not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (cach_dien, moi_truong, nhiet_do_c),
  constraint he_so_hieu_chinh_nhiet_do_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table he_so_hieu_chinh_nhiet_do is 'Hệ số hiệu chỉnh khả năng mang dòng theo nhiệt độ môi trường';
comment on column he_so_hieu_chinh_nhiet_do.cach_dien is 'Cách điện';
comment on column he_so_hieu_chinh_nhiet_do.moi_truong is 'Môi trường: khong_khi, dat';
comment on column he_so_hieu_chinh_nhiet_do.nhiet_do_c is 'Nhiệt độ môi trường (°C)';
comment on column he_so_hieu_chinh_nhiet_do.he_so is 'Hệ số hiệu chỉnh';
comment on column he_so_hieu_chinh_nhiet_do.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column he_so_hieu_chinh_nhiet_do.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table he_so_nhom_mach (
  kieu_bo_tri text not null,
  so_mach int not null,
  he_so numeric not null,
  ma_phuong_phap text[] not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (kieu_bo_tri, so_mach),
  constraint he_so_nhom_mach_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table he_so_nhom_mach is 'Hệ số giảm khả năng mang dòng khi nhiều mạch đi chung';
comment on column he_so_nhom_mach.kieu_bo_tri is 'Kiểu bố trí: bo_chung_ong, mot_lop_tren_tuong, mot_lop_tren_mang, ...';
comment on column he_so_nhom_mach.so_mach is 'Số mạch đi chung';
comment on column he_so_nhom_mach.he_so is 'Hệ số nhóm';
comment on column he_so_nhom_mach.ma_phuong_phap is 'Các phương pháp lắp đặt áp dụng';
comment on column he_so_nhom_mach.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column he_so_nhom_mach.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- ---------------------------------------------------------------------
-- 4. Bảng cấu trúc lại (§14.6) — tạo dưới tên *_v2, file data chép dữ liệu rồi đổi tên
-- ---------------------------------------------------------------------
create table danh_muc_day_cap_v2 (
  ma_cap text primary key,
  ten_hien_thi text not null,
  vat_lieu text not null check (vat_lieu in ('Cu', 'Al')),
  cach_dien text not null check (cach_dien in ('PVC', 'XLPE')),
  so_loi int check (so_loi between 1 and 5),
  tiet_dien_pha_mm2 numeric not null,
  tiet_dien_trung_tinh_mm2 numeric,
  tiet_dien_pe_mm2 numeric,
  duong_kinh_ngoai_mm numeric,
  r20_ohm_km numeric,
  x_ohm_km numeric,
  nhiet_do_lam_viec_max_c numeric,
  he_so_k numeric,
  dien_ap_danh_dinh text,
  nha_san_xuat text,
  ma_san_pham text,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint danh_muc_day_cap_du_so_lieu check (
    tinh_trang_kiem_chung = 'Cần xác minh'
    or (so_loi is not null and duong_kinh_ngoai_mm is not null and r20_ohm_km is not null
        and nhiet_do_lam_viec_max_c is not null and he_so_k is not null
        and dien_ap_danh_dinh is not null)),
  constraint danh_muc_day_cap_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);

create table thiet_bi_dong_cat_v2 (
  ma_thiet_bi text primary key,
  ten_hien_thi text not null,
  loai text not null check (loai in ('mcb', 'mccb', 'rccb', 'rcbo', 'isolator', 'spd', 'meter')),
  dong_dinh_muc_a numeric,
  so_cuc int not null check (so_cuc between 1 and 4),
  duong_cong text check (duong_cong in ('B', 'C', 'D')),
  kha_nang_cat_ka numeric,
  i2_a numeric,
  dong_ro_ma int,
  loai_rcd text check (loai_rcd in ('AC', 'A', 'F', 'B')),
  so_mo_dun numeric,
  i2t_cho_qua_a2s numeric,
  dien_ap_dinh_muc_v numeric,
  tieu_chuan text,
  nha_san_xuat text,
  ma_san_pham text,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint thiet_bi_dong_cat_du_so_lieu check (
    tinh_trang_kiem_chung = 'Cần xác minh'
    or (so_mo_dun is not null and dien_ap_dinh_muc_v is not null and tieu_chuan is not null
        and (loai in ('spd', 'meter') or dong_dinh_muc_a is not null)
        and (loai not in ('mcb', 'mccb', 'rcbo') or kha_nang_cat_ka is not null)
        and (loai not in ('rccb', 'rcbo') or (dong_ro_ma is not null and loai_rcd is not null)))),
  constraint thiet_bi_dong_cat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);

create table tu_phan_phoi_v2 (
  ma_tu text primary key,
  ten_hien_thi text not null,
  vai_tro text[] not null check (vai_tro <@ array['main', 'storey', 'sub']::text[] and cardinality(vai_tro) > 0),
  so_pha int not null check (so_pha in (1, 3)),
  so_mo_dun int,
  dong_thanh_cai_a numeric,
  kieu_lap_dat text check (kieu_lap_dat in ('recessed', 'surface')),
  rong_mm numeric,
  cao_mm numeric,
  sau_mm numeric,
  cap_bao_ve_ip text,
  nha_san_xuat text,
  ma_san_pham text,
  ghi_chu text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint tu_phan_phoi_du_so_lieu check (
    tinh_trang_kiem_chung = 'Cần xác minh'
    or (so_mo_dun is not null and dong_thanh_cai_a is not null and kieu_lap_dat is not null
        and rong_mm is not null and cao_mm is not null and sau_mm is not null)),
  constraint tu_phan_phoi_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);

create table ong_luon_day (
  ma_ong text primary key,
  loai text not null,
  duong_kinh_ngoai_mm numeric not null,
  duong_kinh_trong_mm numeric not null,
  kieu_lap text[] not null,
  ban_kinh_uon_min_mm numeric,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint ong_luon_day_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table ong_luon_day is 'Catalog ống luồn dây';
comment on column ong_luon_day.ma_ong is 'Mã ống, ví dụ ONG-PVC-D20';
comment on column ong_luon_day.loai is 'Loại ống: PVC cứng, ruột gà, HDPE xoắn';
comment on column ong_luon_day.duong_kinh_ngoai_mm is 'Đường kính ngoài (mm)';
comment on column ong_luon_day.duong_kinh_trong_mm is 'Đường kính trong (mm)';
comment on column ong_luon_day.kieu_lap is 'Kiểu lắp áp dụng (ContainmentRun.install)';
comment on column ong_luon_day.ban_kinh_uon_min_mm is 'Bán kính uốn nhỏ nhất (mm)';
comment on column ong_luon_day.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column ong_luon_day.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table mang_cap (
  ma_mang text primary key,
  loai text not null check (loai in ('tray', 'trunking', 'ladder')),
  rong_mm numeric not null,
  cao_mm numeric not null,
  dien_tich_huu_ich_mm2 numeric not null,
  vat_lieu text,
  kieu_lap text[] not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint mang_cap_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table mang_cap is 'Catalog máng/thang cáp';
comment on column mang_cap.ma_mang is 'Mã máng, ví dụ MANG-100x50';
comment on column mang_cap.loai is 'Loại: tray, trunking, ladder';
comment on column mang_cap.rong_mm is 'Chiều rộng (mm)';
comment on column mang_cap.cao_mm is 'Chiều cao (mm)';
comment on column mang_cap.dien_tich_huu_ich_mm2 is 'Diện tích hữu ích (mm²)';
comment on column mang_cap.vat_lieu is 'Vật liệu';
comment on column mang_cap.kieu_lap is 'Kiểu lắp áp dụng';
comment on column mang_cap.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column mang_cap.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

create table phu_kien_tuyen (
  ma_phu_kien text primary key,
  ap_dung_cho text not null check (ap_dung_cho in ('conduit', 'tray', 'trunking', 'cable', 'device')),
  loai text not null,
  kich_thuoc_tham_chieu text not null,
  don_vi text not null,
  quy_tac_dinh_muc text,
  dinh_muc_so numeric,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint phu_kien_tuyen_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table phu_kien_tuyen is 'Phụ kiện tuyến (co, tê, hộp nối, kẹp, đầu cosse) cho BOQ';
comment on column phu_kien_tuyen.ma_phu_kien is 'Mã phụ kiện';
comment on column phu_kien_tuyen.ap_dung_cho is 'Áp dụng cho: conduit, tray, trunking, cable, device';
comment on column phu_kien_tuyen.loai is 'Loại phụ kiện';
comment on column phu_kien_tuyen.kich_thuoc_tham_chieu is 'Kích thước tham chiếu (khớp ma_ong / ma_mang / ma_cap)';
comment on column phu_kien_tuyen.don_vi is 'Đơn vị: cái, bộ, m';
comment on column phu_kien_tuyen.quy_tac_dinh_muc is 'Quy tắc định mức, ví dụ 1 kẹp / 0,6 m ống';
comment on column phu_kien_tuyen.dinh_muc_so is 'Định mức dạng số';
comment on column phu_kien_tuyen.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column phu_kien_tuyen.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- ---------------------------------------------------------------------
-- 5. Cột mới trên bảng giữ lại (§14.3)
-- ---------------------------------------------------------------------
alter table cau_hinh_cong_trinh
  add column ma_nguon_mac_dinh text references nguon_cap(ma_nguon),
  add column ghi_chu_gia_dinh text,
  add constraint cau_hinh_cong_trinh_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and trang_thai_du_lieu = 'Cần xác minh'));
-- Cột cũ chứa mô tả ('Theo đơn vị điện lực'), không phải số: bỏ hậu tố đơn vị (§0.2).
alter table cau_hinh_cong_trinh rename column dien_ap_goi_y_v to dien_ap_goi_y;
comment on column cau_hinh_cong_trinh.ma_nguon_mac_dinh is 'Nguồn cấp mặc định gợi ý cho bảng hỏi (FK nguon_cap)';
comment on column cau_hinh_cong_trinh.dien_ap_goi_y is 'Điện áp gợi ý (mô tả)';
comment on column cau_hinh_cong_trinh.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

alter table lop_phu_tai
  add column he_so_cong_suat numeric check (he_so_cong_suat > 0 and he_so_cong_suat <= 1),
  add column so_pha int check (so_pha in (1, 3)),
  add column ghi_chu_gia_dinh text,
  add constraint lop_phu_tai_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'));
comment on column lop_phu_tai.he_so_cong_suat is 'Hệ số công suất cos φ';
comment on column lop_phu_tai.so_pha is 'Số pha cấp điện (1 hoặc 3)';
comment on column lop_phu_tai.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

alter table lop_dau_cuoi
  add column ghi_chu_gia_dinh text,
  add constraint lop_dau_cuoi_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'));
comment on column lop_dau_cuoi.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- Dòng nhận diện không gian (hộp kỹ thuật, cầu thang) không gán lớp đầu cuối (ObjectRule.terminal_class_id = None).
alter table quy_tac_doi_tuong
  alter column lop_dau_cuoi_ma drop not null,
  add column ghi_chu_gia_dinh text,
  add constraint quy_tac_doi_tuong_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'));
comment on column quy_tac_doi_tuong.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

alter table quy_tac_phong
  add column cao_do_lap_dat_m numeric check (cao_do_lap_dat_m >= 0),
  add column tinh_trang_kiem_chung trang_thai_kiem_chung,
  add column ghi_chu_gia_dinh text,
  add constraint quy_tac_phong_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'));
comment on column quy_tac_phong.cao_do_lap_dat_m is 'Cao độ lắp đặt mặc định của thiết bị gắn tường trong phòng, tính từ sàn hoàn thiện (m)';
comment on column quy_tac_phong.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column quy_tac_phong.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

alter table dau_noi_dien
  add column ghi_chu_gia_dinh text,
  add constraint dau_noi_dien_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'));
comment on column dau_noi_dien.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- ---------------------------------------------------------------------
-- 6. RLS: chỉ đọc cho authenticated (ghi playbook chỉ qua migration)
-- ---------------------------------------------------------------------
do $$
declare
  ten_bang text;
begin
  foreach ten_bang in array array[
    'nguon_cap', 'tham_so_thiet_ke', 'quy_tac_phan_mach', 'quy_tac_bao_ve_dong_ro',
    'quy_tac_vi_tri_tu', 'kich_thuoc_tu_du_kien', 'quy_tac_tuyen_day', 'phuong_phap_lap_dat',
    'kha_nang_mang_dong_cap', 'he_so_hieu_chinh_nhiet_do', 'he_so_nhom_mach',
    'danh_muc_day_cap_v2', 'thiet_bi_dong_cat_v2', 'tu_phan_phoi_v2',
    'ong_luon_day', 'mang_cap', 'phu_kien_tuyen']
  loop
    execute format('alter table %I enable row level security', ten_bang);
    execute format('create policy "doc_playbook" on %I for select to authenticated using (true)', ten_bang);
  end loop;
end $$;
