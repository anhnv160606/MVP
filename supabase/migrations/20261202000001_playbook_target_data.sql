-- =====================================================================
-- F006 — Playbook đích: DỮ LIỆU (docs/architecture.md §14.3–§14.6)
--
-- 1. Chuyển dữ liệu cũ sang bảng cấu trúc lại (*_v2), gộp mo_dun_thiet_bi vào thiet_bi_dong_cat,
--    xóa bảng cũ, đổi tên *_v2. Giá trị text không chuyển được thành số → NULL và dòng đó
--    'Cần xác minh' (không xóa ngầm; text cũ giữ trong cột ghi_chu).
-- 2. Seed tối thiểu cho Phase 0–1 theo quyết định U1 (sprint-contract.md §3a): mọi giá trị giả định
--    nằm trong file này, dòng có giá trị giả định mang 'Cần xác minh' và ghi_chu_gia_dinh
--    'Giả định MVP: ...'. Danh sách đầy đủ: docs/playbook-assumptions.md.
-- =====================================================================

-- Chuyển text → numeric an toàn: '10', '10.5', '10,5' → số; mô tả ('Theo thiết bị') → NULL.
-- Khoảng giá trị ('10–16', '10-16') phải được xử lý tường minh → báo lỗi thay vì rơi im lặng.
create function pg_temp.chuyen_so(gia_tri text) returns numeric
language plpgsql immutable as $$
declare
  t text := btrim(gia_tri);
begin
  if t is null or t = '' then
    return null;
  end if;
  if t ~ '^[0-9]+([.,][0-9]+)?\s*[–-]\s*[0-9]+([.,][0-9]+)?$' then
    raise exception 'chuyen_so: khoảng giá trị "%" cần chọn giá trị tường minh trong migration', t;
  end if;
  if t ~ '^[0-9]+([.,][0-9]+)?$' then
    return replace(t, ',', '.')::numeric;
  end if;
  return null;
end $$;

-- ---------------------------------------------------------------------
-- 1. thiet_bi_dong_cat + mo_dun_thiet_bi → thiet_bi_dong_cat_v2
-- ---------------------------------------------------------------------
create temporary table tmp_tb as
select t.*,
       case t.loai_thiet_bi
         when 'Áptômát tép' then 'mcb'
         when 'Áptômát khối' then 'mccb'
         when 'Cầu dao chống rò' then 'rccb'
         when 'Áptômát kết hợp chống rò' then 'rcbo'
         when 'Cầu dao cách ly' then 'isolator'
       end as loai_moi
from thiet_bi_dong_cat t;

create temporary table tmp_md as
select m.*,
       case m.nhom_thiet_bi
         when 'Áptômát tép' then 'mcb'
         when 'Cầu dao chống dòng rò' then 'rccb'
         when 'Áptômát bảo vệ kết hợp' then 'rcbo'
         when 'Bộ cách ly nguồn một pha' then 'isolator'
         when 'Bộ cách ly nguồn ba pha' then 'isolator'
         when 'Thiết bị chống quá áp lan truyền một pha' then 'spd'
         when 'Thiết bị chống quá áp lan truyền ba pha' then 'spd'
         when 'Bộ đo điện năng nhiều chức năng' then 'meter'
       end as loai_moi
from mo_dun_thiet_bi m;

do $$
begin
  if exists (select 1 from tmp_tb where loai_moi is null) or exists (select 1 from tmp_md where loai_moi is null) then
    raise exception 'F006: có loại thiết bị cũ chưa được ánh xạ sang loai mới';
  end if;
end $$;

insert into thiet_bi_dong_cat_v2 (
  ma_thiet_bi, ten_hien_thi, loai, dong_dinh_muc_a, so_cuc, kha_nang_cat_ka, dong_ro_ma,
  so_mo_dun, dien_ap_dinh_muc_v, ghi_chu, tinh_trang_kiem_chung)
select
  upper(x.loai) || '-' || x.so_cuc || 'P' || coalesce('-' || trim_scale(x.dong_dinh_muc_a)::text || 'A', ''),
  x.ten_hien_thi, x.loai, x.dong_dinh_muc_a, x.so_cuc, x.kha_nang_cat_ka, x.dong_ro_ma,
  x.so_mo_dun, x.dien_ap_dinh_muc_v, x.ghi_chu,
  case
    when x.so_mo_dun is not null and x.dien_ap_dinh_muc_v is not null and x.tieu_chuan is not null
         and (x.loai in ('spd', 'meter') or x.dong_dinh_muc_a is not null)
         and (x.loai not in ('mcb', 'mccb', 'rcbo') or x.kha_nang_cat_ka is not null)
         and (x.loai not in ('rccb', 'rcbo') or (x.dong_ro_ma is not null and x.loai_rcd is not null))
      then x.trang_thai_cu
    else 'Cần xác minh'
  end
from (
  select
    coalesce(tb.loai_moi, md.loai_moi) as loai,
    coalesce(tb.ma_cau_hinh_mo_ta, md.ten_cau_hinh) as ten_hien_thi,
    coalesce(tb.dong_dinh_muc_a, md.dong_dinh_muc_goi_y_a)::numeric as dong_dinh_muc_a,
    coalesce(tb.so_cuc, md.so_cuc_goi_y) as so_cuc,
    coalesce(pg_temp.chuyen_so(tb.kha_nang_cat_ngan_mach_ka), pg_temp.chuyen_so(md.kha_nang_cat_ka)) as kha_nang_cat_ka,
    coalesce(pg_temp.chuyen_so(tb.dong_ro_dinh_muc_ma), pg_temp.chuyen_so(md.dong_ro_tac_dong_ma))::int as dong_ro_ma,
    round(md.be_rong_minh_hoa_mm / 17.5) as so_mo_dun,
    pg_temp.chuyen_so(tb.dien_ap_dinh_muc_v) as dien_ap_dinh_muc_v,
    null::text as tieu_chuan,
    null::text as loai_rcd,
    concat_ws('; ',
      case when tb.id is not null then
        'Điều kiện chọn: ' || tb.dieu_kien_chon
        || '; Điện áp (dữ liệu cũ): ' || tb.dien_ap_dinh_muc_v
        || '; Dòng rò (dữ liệu cũ): ' || tb.dong_ro_dinh_muc_ma
        || '; Khả năng cắt (dữ liệu cũ): ' || tb.kha_nang_cat_ngan_mach_ka
      end,
      case when md.id is not null then
        'Gộp từ mo_dun_thiet_bi «' || md.ten_cau_hinh || '»: ' || md.chuc_nang || '; ' || md.luu_y
        || coalesce('; Bề rộng minh họa: ' || md.be_rong_minh_hoa_mm || ' mm', '')
      end) as ghi_chu,
    coalesce(tb.tinh_trang_kiem_chung, md.tinh_trang_kiem_chung) as trang_thai_cu
  from tmp_tb tb
  full join tmp_md md
    on md.loai_moi = tb.loai_moi
   and md.so_cuc_goi_y = tb.so_cuc
   and md.dong_dinh_muc_goi_y_a = tb.dong_dinh_muc_a
) x;

-- Không mất dòng: v2 = thiết bị cũ + mô đun cũ − cặp đã gộp.
do $$
declare
  n_tb int; n_md int; n_gop int; n_v2 int; n_ghi_md int;
begin
  select count(*) into n_tb from tmp_tb;
  select count(*) into n_md from tmp_md;
  select count(*) into n_gop from tmp_tb tb join tmp_md md
    on md.loai_moi = tb.loai_moi and md.so_cuc_goi_y = tb.so_cuc and md.dong_dinh_muc_goi_y_a = tb.dong_dinh_muc_a;
  select count(*) into n_v2 from thiet_bi_dong_cat_v2;
  select count(*) into n_ghi_md from thiet_bi_dong_cat_v2 where ghi_chu like '%Gộp từ mo_dun_thiet_bi%';
  if n_v2 <> n_tb + n_md - n_gop or n_ghi_md <> n_md then
    raise exception 'F006: gộp thiết bị lệch (cũ %, mô đun %, gộp %, mới %, có nguồn mô đun %)',
      n_tb, n_md, n_gop, n_v2, n_ghi_md;
  end if;
end $$;

drop table tmp_tb;
drop table tmp_md;
drop table mo_dun_thiet_bi;
drop table thiet_bi_dong_cat;

-- ---------------------------------------------------------------------
-- 2. tu_phan_phoi → tu_phan_phoi_v2
-- ---------------------------------------------------------------------
insert into tu_phan_phoi_v2 (
  ma_tu, ten_hien_thi, vai_tro, so_pha, so_mo_dun, dong_thanh_cai_a, kieu_lap_dat,
  cap_bao_ve_ip, nha_san_xuat, ghi_chu, tinh_trang_kiem_chung)
select
  x.ma_tu, x.ten_hien_thi, x.vai_tro, x.so_pha, x.so_mo_dun, x.dong_thanh_cai_a, x.kieu_lap_dat,
  x.cap_bao_ve_ip, x.nha_san_xuat, x.ghi_chu,
  'Cần xác minh'  -- dữ liệu cũ không có kích thước rong_mm/cao_mm/sau_mm
from (
  select
    t.ma_tu_goi_y as ma_tu,
    t.loai_tu || ' ' || lower(t.so_pha) || ' ' || t.dong_danh_dinh_goi_y_a || ' A, '
      || t.so_vi_tri_mo_dun || ' mô đun' as ten_hien_thi,
    case t.loai_tu
      when 'Tủ điện chính' then array['main']
      when 'Tủ điện tầng' then array['storey']
    end as vai_tro,
    case t.so_pha when 'Một pha' then 1 when 'Ba pha' then 3 end as so_pha,
    t.so_vi_tri_mo_dun as so_mo_dun,
    t.dong_danh_dinh_goi_y_a::numeric as dong_thanh_cai_a,
    case t.kieu_lap_dat when 'Âm tường' then 'recessed' when 'Nổi' then 'surface' end as kieu_lap_dat,
    case when t.cap_bao_ve_vo ~ '^IP[0-9X]{2}$' then t.cap_bao_ve_vo end as cap_bao_ve_ip,
    nullif(t.nha_cung_cap, 'Chưa chỉ định') as nha_san_xuat,
    concat_ws('; ', t.ghi_chu,
      'Thứ tự ưu tiên (dữ liệu cũ): ' || t.thu_tu_uu_tien,
      'Kiểu dây: ' || t.kieu_day_lam_viec,
      'Điện áp (dữ liệu cũ): ' || t.dien_ap_dinh_muc_v,
      'Kiểu lắp đặt (dữ liệu cũ): ' || t.kieu_lap_dat,
      'Cấp bảo vệ vỏ (dữ liệu cũ): ' || t.cap_bao_ve_vo,
      'Thiết bị bảo vệ chính: ' || t.thiet_bi_bao_ve_chinh,
      'Khả năng chịu ngắn mạch (dữ liệu cũ): ' || t.kha_nang_chiu_ngan_mach) as ghi_chu
  from tu_phan_phoi t
) x;

do $$
begin
  if (select count(*) from tu_phan_phoi_v2) <> (select count(*) from tu_phan_phoi) then
    raise exception 'F006: chuyển tu_phan_phoi lệch số dòng';
  end if;
end $$;

drop table tu_phan_phoi;

-- ---------------------------------------------------------------------
-- 3. danh_muc_day_cap → danh_muc_day_cap_v2
-- ---------------------------------------------------------------------
do $$
begin
  -- Cột dòng mang tải cũ bị bỏ (Iz chuyển sang kha_nang_mang_dong_cap); không được làm mất số liệu.
  if exists (select 1 from danh_muc_day_cap where dong_mang_tai_sau_hieu_chinh_a is not null) then
    raise exception 'F006: danh_muc_day_cap có dong_mang_tai_sau_hieu_chinh_a khác NULL, cần chuyển tường minh';
  end if;
end $$;

insert into danh_muc_day_cap_v2 (
  ma_cap, ten_hien_thi, vat_lieu, cach_dien, so_loi, tiet_dien_pha_mm2, dien_ap_danh_dinh,
  ghi_chu, tinh_trang_kiem_chung)
select
  x.ma_cap,
  x.vat_lieu || '/' || x.cach_dien || ' ' || lower(x.cau_tao) || ' '
    || replace(trim_scale(x.tiet_dien_pha_mm2)::text, '.', ',') || ' mm²',
  x.vat_lieu, x.cach_dien, x.so_loi, x.tiet_dien_pha_mm2, x.dien_ap_danh_dinh, x.ghi_chu,
  'Cần xác minh'  -- dữ liệu cũ không có đường kính ngoài, điện trở, nhiệt độ làm việc, hệ số k
from (
  select
    c.ma_cau_hinh as ma_cap,
    case c.vat_lieu_ruot_dan when 'Đồng' then 'Cu' when 'Nhôm' then 'Al' end as vat_lieu,
    case c.loai_cach_dien when 'Cách điện nhựa PVC' then 'PVC' when 'Cách điện XLPE' then 'XLPE' end as cach_dien,
    c.cau_tao,
    case c.cau_tao when 'Dây đơn trong ống' then 1 end as so_loi,
    c.tiet_dien_danh_dinh_mm2 as tiet_dien_pha_mm2,
    case when c.dien_ap_danh_dinh_cap_v ~ '[0-9]' then c.dien_ap_danh_dinh_cap_v end as dien_ap_danh_dinh,
    concat_ws('; ',
      'Cấu tạo: ' || c.cau_tao,
      c.luu_y_lua_chon,
      'Điện áp (dữ liệu cũ): ' || c.dien_ap_danh_dinh_cap_v,
      'Phương pháp lắp đặt (dữ liệu cũ): ' || c.phuong_phap_lap_dat,
      'Tình trạng tính toán (dữ liệu cũ): ' || c.tinh_trang_tinh_toan) as ghi_chu
  from danh_muc_day_cap c
) x;

do $$
begin
  if (select count(*) from danh_muc_day_cap_v2) <> (select count(*) from danh_muc_day_cap) then
    raise exception 'F006: chuyển danh_muc_day_cap lệch số dòng';
  end if;
end $$;

drop table danh_muc_day_cap;

-- ---------------------------------------------------------------------
-- 4. Đổi tên *_v2 → tên đích, đổi tên ràng buộc, comment
-- ---------------------------------------------------------------------
alter table thiet_bi_dong_cat_v2 rename to thiet_bi_dong_cat;
alter table tu_phan_phoi_v2 rename to tu_phan_phoi;
alter table danh_muc_day_cap_v2 rename to danh_muc_day_cap;

do $$
declare
  r record;
begin
  for r in
    select rel.relname as bang, con.conname as ten
    from pg_constraint con
    join pg_class rel on rel.oid = con.conrelid
    join pg_namespace ns on ns.oid = rel.relnamespace
    where ns.nspname = 'public'
      and rel.relname in ('thiet_bi_dong_cat', 'tu_phan_phoi', 'danh_muc_day_cap')
      and con.conname like rel.relname || '_v2_%'
  loop
    execute format('alter table %I rename constraint %I to %I',
      r.bang, r.ten, replace(r.ten, r.bang || '_v2_', r.bang || '_'));
  end loop;
end $$;

comment on table thiet_bi_dong_cat is 'Thiết bị đóng cắt và bảo vệ (MCB, MCCB, RCCB, RCBO, cầu dao cách ly, SPD, đồng hồ) — đã gộp mo_dun_thiet_bi';
comment on column thiet_bi_dong_cat.ma_thiet_bi is 'Mã thiết bị, ví dụ MCB-1P-16A';
comment on column thiet_bi_dong_cat.ten_hien_thi is 'Tên hiển thị';
comment on column thiet_bi_dong_cat.loai is 'Loại: mcb, mccb, rccb, rcbo, isolator, spd, meter';
comment on column thiet_bi_dong_cat.dong_dinh_muc_a is 'Dòng định mức In (A)';
comment on column thiet_bi_dong_cat.so_cuc is 'Số cực';
comment on column thiet_bi_dong_cat.duong_cong is 'Đường cong cắt: B, C, D';
comment on column thiet_bi_dong_cat.kha_nang_cat_ka is 'Khả năng cắt Icn (MCB/RCBO) hoặc Icu (MCCB) (kA)';
comment on column thiet_bi_dong_cat.i2_a is 'Dòng tác động quy ước I2 (A), MCCB';
comment on column thiet_bi_dong_cat.dong_ro_ma is 'Dòng rò tác động IΔn (mA)';
comment on column thiet_bi_dong_cat.loai_rcd is 'Loại RCD: AC, A, F, B';
comment on column thiet_bi_dong_cat.so_mo_dun is 'Bề rộng theo mô đun 17,5 mm';
comment on column thiet_bi_dong_cat.i2t_cho_qua_a2s is 'Năng lượng cho qua I²t (A²s)';
comment on column thiet_bi_dong_cat.dien_ap_dinh_muc_v is 'Điện áp định mức (V)';
comment on column thiet_bi_dong_cat.tieu_chuan is 'Tiêu chuẩn sản phẩm, ví dụ IEC 60898-1';
comment on column thiet_bi_dong_cat.nha_san_xuat is 'Nhà sản xuất';
comment on column thiet_bi_dong_cat.ma_san_pham is 'Mã sản phẩm của hãng';
comment on column thiet_bi_dong_cat.ghi_chu is 'Ghi chú (gồm text gốc của dữ liệu cũ)';
comment on column thiet_bi_dong_cat.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column thiet_bi_dong_cat.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

comment on table tu_phan_phoi is 'Catalog tủ phân phối';
comment on column tu_phan_phoi.ma_tu is 'Mã tủ';
comment on column tu_phan_phoi.ten_hien_thi is 'Tên hiển thị';
comment on column tu_phan_phoi.vai_tro is 'Vai trò áp dụng: main, storey, sub';
comment on column tu_phan_phoi.so_pha is 'Số pha';
comment on column tu_phan_phoi.so_mo_dun is 'Số vị trí mô đun';
comment on column tu_phan_phoi.dong_thanh_cai_a is 'Dòng định mức thanh cái / tủ (A)';
comment on column tu_phan_phoi.kieu_lap_dat is 'Kiểu lắp đặt: recessed, surface';
comment on column tu_phan_phoi.rong_mm is 'Chiều rộng (mm)';
comment on column tu_phan_phoi.cao_mm is 'Chiều cao (mm)';
comment on column tu_phan_phoi.sau_mm is 'Chiều sâu (mm)';
comment on column tu_phan_phoi.cap_bao_ve_ip is 'Cấp bảo vệ vỏ IP';
comment on column tu_phan_phoi.nha_san_xuat is 'Nhà sản xuất';
comment on column tu_phan_phoi.ma_san_pham is 'Mã sản phẩm của hãng';
comment on column tu_phan_phoi.ghi_chu is 'Ghi chú (gồm text gốc của dữ liệu cũ)';
comment on column tu_phan_phoi.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column tu_phan_phoi.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

comment on table danh_muc_day_cap is 'Catalog dây cáp (cấu tạo, tiết diện, điện trở, đường kính)';
comment on column danh_muc_day_cap.ma_cap is 'Mã cáp';
comment on column danh_muc_day_cap.ten_hien_thi is 'Tên hiển thị';
comment on column danh_muc_day_cap.vat_lieu is 'Vật liệu ruột dẫn: Cu, Al';
comment on column danh_muc_day_cap.cach_dien is 'Cách điện: PVC, XLPE';
comment on column danh_muc_day_cap.so_loi is 'Số lõi';
comment on column danh_muc_day_cap.tiet_dien_pha_mm2 is 'Tiết diện dây pha (mm²)';
comment on column danh_muc_day_cap.tiet_dien_trung_tinh_mm2 is 'Tiết diện dây trung tính (mm²)';
comment on column danh_muc_day_cap.tiet_dien_pe_mm2 is 'Tiết diện dây bảo vệ PE (mm²)';
comment on column danh_muc_day_cap.duong_kinh_ngoai_mm is 'Đường kính ngoài (mm)';
comment on column danh_muc_day_cap.r20_ohm_km is 'Điện trở ruột dẫn ở 20 °C (Ω/km)';
comment on column danh_muc_day_cap.x_ohm_km is 'Điện kháng (Ω/km)';
comment on column danh_muc_day_cap.nhiet_do_lam_viec_max_c is 'Nhiệt độ làm việc lớn nhất (°C)';
comment on column danh_muc_day_cap.he_so_k is 'Hệ số k kiểm tra ổn định nhiệt';
comment on column danh_muc_day_cap.dien_ap_danh_dinh is 'Điện áp danh định, ví dụ 450/750 V';
comment on column danh_muc_day_cap.nha_san_xuat is 'Nhà sản xuất';
comment on column danh_muc_day_cap.ma_san_pham is 'Mã sản phẩm của hãng';
comment on column danh_muc_day_cap.ghi_chu is 'Ghi chú (gồm text gốc của dữ liệu cũ)';
comment on column danh_muc_day_cap.tinh_trang_kiem_chung is 'Tình trạng kiểm chứng';
comment on column danh_muc_day_cap.ghi_chu_gia_dinh is 'Ghi chú giá trị giả định (Giả định MVP: ...), NULL nếu không có';

-- ---------------------------------------------------------------------
-- 5. dau_noi_dien.dong_dien_cho_phep_a: text → numeric
-- ---------------------------------------------------------------------
update dau_noi_dien
set tinh_trang_kiem_chung = 'Cần xác minh',
    luu_y = luu_y || '; Dòng điện cho phép (dữ liệu cũ): ' || dong_dien_cho_phep_a
where pg_temp.chuyen_so(dong_dien_cho_phep_a) is null;

alter table dau_noi_dien
  alter column dong_dien_cho_phep_a drop not null,
  alter column dong_dien_cho_phep_a type numeric using pg_temp.chuyen_so(dong_dien_cho_phep_a);

-- ---------------------------------------------------------------------
-- 6. quy_tac_phong: trạng thái kiểm chứng + cao độ lắp đặt (giả định U1)
-- ---------------------------------------------------------------------
update quy_tac_phong q
set cao_do_lap_dat_m = v.cao_do_m,
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: cao_do_lap_dat_m = ' || v.cao_do_m || ' m — ' || v.ly_do
from (values
  ('Phòng khách', 0.4, 'cao độ ổ cắm thông dụng nhà ở; dữ liệu cũ chỉ mô tả "Theo chiều cao công tắc/ổ cắm được chọn"'),
  ('Phòng ngủ', 0.4, 'cao độ ổ cắm thông dụng nhà ở; dữ liệu cũ chỉ mô tả "Theo nội thất và an toàn"'),
  ('Phòng bếp', 1.1, 'ổ cắm trên mặt bàn bếp (~0,85 m) + khoảng cách tới mặt bàn; dữ liệu cũ "Tránh nước, nguồn nhiệt"'),
  ('Nhà vệ sinh', 1.5, 'đặt cao, xa vùng ướt (TCVN 7447-7-701 phân vùng); dữ liệu cũ "Theo thiết kế và vùng bảo vệ"'),
  ('Cầu thang', 1.2, 'cao độ công tắc thông dụng; cầu thang chủ yếu có đèn và công tắc'),
  ('Sân thượng', 1.2, 'đặt cao tránh nước đọng; dữ liệu cũ "Theo cấp bảo vệ môi trường"'),
  ('Gara', 1.2, 'tránh va chạm xe và nước rửa; dữ liệu cũ "Theo an toàn lắp đặt"'),
  ('Phòng thờ', 0.4, 'cao độ ổ cắm thông dụng nhà ở; dữ liệu cũ "Tránh gần vật liệu dễ cháy"'),
  ('Khu giặt', 1.2, 'đặt cao tránh nước sàn; dữ liệu cũ "Theo điều kiện ẩm"')
) as v(loai_khong_gian, cao_do_m, ly_do)
where q.loai_khong_gian = v.loai_khong_gian;

-- Phòng không giả định (engine hiện không dùng): giữ NULL, trạng thái theo loại dữ liệu cũ.
update quy_tac_phong set tinh_trang_kiem_chung = 'Tham khảo' where tinh_trang_kiem_chung is null;
alter table quy_tac_phong alter column tinh_trang_kiem_chung set not null;

-- ---------------------------------------------------------------------
-- 7. lop_phu_tai: hệ số công suất, số pha (giả định U1)
-- ---------------------------------------------------------------------
update lop_phu_tai l
set he_so_cong_suat = v.pf,
    so_pha = v.so_pha,
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: he_so_cong_suat = ' || v.pf || ', so_pha = ' || v.so_pha || ' — ' || v.ly_do
from (values
  ('TẢI-001', 0.9, 1, 'đèn LED có driver; tải 1 pha'),
  ('TẢI-002', 0.9, 1, 'ổ cắm sinh hoạt hỗn hợp điện tử; tải 1 pha'),
  ('TẢI-003', 0.9, 1, 'ổ cắm sinh hoạt hỗn hợp điện tử; tải 1 pha'),
  ('TẢI-004', 0.9, 1, 'ổ cắm bếp nhỏ (ấm, lò vi sóng, máy pha); tải 1 pha'),
  ('TẢI-005', 0.9, 1, 'ổ cắm thiết bị điện tử; tải 1 pha'),
  ('TẢI-006', 0.85, 1, 'máy nén điều hòa dân dụng; tải 1 pha'),
  ('TẢI-007', 1.0, 1, 'tải điện trở thuần; tải 1 pha'),
  ('TẢI-008', 0.95, 1, 'bếp từ có bộ biến tần; chọn 1 pha (dữ liệu cũ "1 pha hoặc 3 pha", nhà phố phổ biến 1 pha)'),
  ('TẢI-009', 1.0, 1, 'tải điện trở thuần; tải 1 pha'),
  ('TẢI-010', 0.8, 1, 'động cơ gia dụng; tải 1 pha'),
  ('TẢI-011', 1.0, 1, 'gia nhiệt điện trở chiếm phần lớn công suất; tải 1 pha'),
  ('TẢI-012', 0.8, 1, 'động cơ bơm nhỏ; tải 1 pha'),
  ('TẢI-013', 0.8, 1, 'động cơ gia dụng; tải 1 pha'),
  ('TẢI-014', 0.8, 1, 'máy nén tủ lạnh; tải 1 pha'),
  ('TẢI-015', 0.9, 1, 'nguồn xung thiết bị điện tử; tải 1 pha'),
  ('TẢI-016', 0.9, 1, 'nguồn xung thiết bị điện tử; tải 1 pha'),
  ('TẢI-017', 0.8, 1, 'động cơ quạt nhỏ; tải 1 pha'),
  ('TẢI-018', 0.8, 1, 'động cơ quạt nhỏ; tải 1 pha'),
  ('TẢI-019', 0.8, 1, 'động cơ thang máy; chọn 1 pha (dữ liệu cũ "1 pha hoặc 3 pha", thang gia đình phổ biến 1 pha)'),
  ('TẢI-020', 0.95, 1, 'bộ sạc có hiệu chỉnh hệ số công suất; chọn 1 pha (dữ liệu cũ "1 pha hoặc 3 pha", bộ sạc gia đình ≤ 7,4 kW phổ biến 1 pha)')
) as v(ma, pf, so_pha, ly_do)
where l.ma_lop_phu_tai = v.ma;
-- TẢI-021 (điện mặt trời) là nguồn phát, ngoài phạm vi MVP: để NULL.

-- ---------------------------------------------------------------------
-- 8. quy_tac_doi_tuong: nhận diện hộp kỹ thuật, cầu thang (giả định U1)
-- ---------------------------------------------------------------------
insert into quy_tac_doi_tuong (
  ma_quy_tac, ten_quy_tac, truong_ifc_doi_chieu, tu_khoa_nhan_dien, phuong_thuc_khop, lop_dau_cuoi_ma,
  khong_gian_thuong_gap, dieu_kien_bo_sung, xu_ly_canh_bao, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('NHẬN-016', 'hộp kỹ thuật', 'IfcSpace: Name, LongName, ObjectType',
   array['hộp kỹ thuật', 'hộp gen', 'gen kỹ thuật', 'trục kỹ thuật', 'hkt', 'shaft', 'riser', 'technical shaft'],
   'Không phân biệt hoa thường', null, 'Hộp kỹ thuật',
   'Không gian nhận diện là trục đứng kỹ thuật (shaft_space_ids)',
   'Không nhận diện được hộp kỹ thuật → GEOMETRY_MISSING (warning)',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp trong IFC kiến trúc; playbook cũ chưa có quy tắc nhận diện hộp kỹ thuật'),
  ('NHẬN-017', 'cầu thang', 'IfcSpace: Name, LongName, ObjectType; lớp IfcStair',
   array['cầu thang', 'thang bộ', 'lồng thang', 'stair', 'stairs', 'staircase', 'stairwell'],
   'Không phân biệt hoa thường', null, 'Cầu thang',
   'Không gian hoặc phần tử cầu thang (ứng viên trục đi dây cạnh tường cầu thang)',
   'Không nhận diện được cầu thang → GEOMETRY_MISSING (warning)',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp trong IFC kiến trúc; playbook cũ chưa có quy tắc nhận diện cầu thang');

-- ---------------------------------------------------------------------
-- 9. nguon_cap (giả định U1)
-- ---------------------------------------------------------------------
insert into nguon_cap (
  ma_nguon, ten, so_pha, dien_ap_pha_v, dien_ap_day_v, tan_so_hz, he_thong_noi_dat,
  ik3_diem_dau_noi_ka, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('LUOI-1P-TT', 'Lưới hạ áp 1 pha, hệ TT', 1, 230, 230, 50, 'TT', 6,
   'Thay bằng số liệu thỏa thuận đấu nối của điện lực', 'Cần xác minh',
   'Giả định MVP: dien_ap_pha_v = 230, dien_ap_day_v = 230, tan_so_hz = 50 theo điện áp danh định TCVN 7995 (IEC 60038); ik3_diem_dau_noi_ka = 6 là mức điển hình lưới hạ áp khu dân cư, chưa có số liệu điện lực'),
  ('LUOI-1P-TNCS', 'Lưới hạ áp 1 pha, hệ TN-C-S', 1, 230, 230, 50, 'TN-C-S', 6,
   'Thay bằng số liệu thỏa thuận đấu nối của điện lực', 'Cần xác minh',
   'Giả định MVP: dien_ap_pha_v = 230, dien_ap_day_v = 230, tan_so_hz = 50 theo điện áp danh định TCVN 7995 (IEC 60038); ik3_diem_dau_noi_ka = 6 là mức điển hình lưới hạ áp khu dân cư, chưa có số liệu điện lực'),
  ('LUOI-3P-TT', 'Lưới hạ áp 3 pha 4 dây, hệ TT', 3, 230, 400, 50, 'TT', 10,
   'Thay bằng số liệu thỏa thuận đấu nối của điện lực', 'Cần xác minh',
   'Giả định MVP: dien_ap_pha_v = 230, dien_ap_day_v = 400, tan_so_hz = 50 theo điện áp danh định TCVN 7995 (IEC 60038); ik3_diem_dau_noi_ka = 10 là mức điển hình lưới hạ áp 3 pha, chưa có số liệu điện lực'),
  ('LUOI-3P-TNCS', 'Lưới hạ áp 3 pha 4 dây, hệ TN-C-S', 3, 230, 400, 50, 'TN-C-S', 10,
   'Thay bằng số liệu thỏa thuận đấu nối của điện lực', 'Cần xác minh',
   'Giả định MVP: dien_ap_pha_v = 230, dien_ap_day_v = 400, tan_so_hz = 50 theo điện áp danh định TCVN 7995 (IEC 60038); ik3_diem_dau_noi_ka = 10 là mức điển hình lưới hạ áp 3 pha, chưa có số liệu điện lực');

-- ---------------------------------------------------------------------
-- 10. tham_so_thiet_ke (giá trị đề xuất §14.4, giả định U1)
--     HE_SO_DONG_THOI_TU_TANG / _TU_TONG / _NHOM_RCD: "kỹ sư nhập" → KHÔNG seed (engine báo PLAYBOOK_MISSING_DATA).
-- ---------------------------------------------------------------------
insert into tham_so_thiet_ke (
  ma_tham_so, nhom, gia_tri_so, gia_tri_text, don_vi, mo_ta, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.nhom, v.so, v.text_, v.don_vi, v.mo_ta, 'Cần xác minh',
       'Giả định MVP: giá trị đề xuất ở docs/architecture.md §14.4, chưa được kỹ sư xác nhận'
from (values
  ('SUT_AP_MAX_CHIEU_SANG_PCT', 'sut_ap', 3::numeric, null, '%', 'Sụt áp cho phép lớn nhất mạch chiếu sáng, tính từ điểm đấu nối'),
  ('SUT_AP_MAX_KHAC_PCT', 'sut_ap', 5, null, '%', 'Sụt áp cho phép lớn nhất mạch khác chiếu sáng, tính từ điểm đấu nối'),
  ('SUT_AP_PHAN_BO_TRUC_PCT', 'sut_ap', 1.5, null, '%', 'Phần sụt áp phân bổ cho tuyến trục (feeder)'),
  ('RHO_CU_LAM_VIEC_OHM_MM2_M', 'sut_ap', 0.0225, null, 'Ω·mm²/m', 'Điện trở suất đồng ở nhiệt độ làm việc (tính sụt áp)'),
  ('RHO_AL_LAM_VIEC_OHM_MM2_M', 'sut_ap', 0.036, null, 'Ω·mm²/m', 'Điện trở suất nhôm ở nhiệt độ làm việc (tính sụt áp)'),
  ('RHO_CU_20_OHM_MM2_M', 'ngan_mach', 0.0178, null, 'Ω·mm²/m', 'Điện trở suất đồng ở 20 °C (tính ngắn mạch)'),
  ('RHO_AL_20_OHM_MM2_M', 'ngan_mach', 0.0287, null, 'Ω·mm²/m', 'Điện trở suất nhôm ở 20 °C (tính ngắn mạch)'),
  ('LAMBDA_MAC_DINH_OHM_M', 'sut_ap', 0.00008, null, 'Ω/m', 'Điện kháng đơn vị mặc định của cáp'),
  ('HE_SO_C_MAX', 'ngan_mach', 1.05, null, null, 'Hệ số điện áp c max (dòng ngắn mạch lớn nhất)'),
  ('HE_SO_C_MIN', 'ngan_mach', 0.95, null, null, 'Hệ số điện áp c min (dòng ngắn mạch nhỏ nhất)'),
  ('HE_SO_RHO_NGAN_MACH', 'ngan_mach', 1.5, null, null, 'Hệ số tăng điện trở khi ngắn mạch (nhiệt độ ruột dẫn)'),
  ('HE_SO_CAT_TUC_THOI_B', 'ngan_mach', 5, null, '× In', 'Bội số dòng cắt tức thời đường cong B'),
  ('HE_SO_CAT_TUC_THOI_C', 'ngan_mach', 10, null, '× In', 'Bội số dòng cắt tức thời đường cong C'),
  ('HE_SO_CAT_TUC_THOI_D', 'ngan_mach', 20, null, '× In', 'Bội số dòng cắt tức thời đường cong D'),
  ('TIET_DIEN_TOI_DA_MACH_NHANH_MM2', 'sut_ap', 10, null, 'mm²', 'Tiết diện lớn nhất khi tự tăng cho mạch nhánh'),
  ('TIET_DIEN_TOI_DA_FEEDER_MM2', 'sut_ap', 35, null, 'mm²', 'Tiết diện lớn nhất khi tự tăng cho tuyến trục'),
  ('LECH_PHA_MAX_PCT', 'phan_mach', 15, null, '%', 'Độ lệch pha cho phép lớn nhất khi cân pha'),
  ('SO_MACH_DU_PHONG_MOI_TU', 'du_phong', 1, null, 'mạch', 'Số mạch dự phòng mỗi tủ'),
  ('SO_MACH_TOI_DA_MOI_RCCB', 'phan_mach', 6, null, 'mạch', 'Số mạch tối đa sau một RCCB dùng chung'),
  ('TI_LE_CHON_LOC', 'phan_mach', 1.6, null, null, 'Tỉ lệ dòng định mức tối thiểu giữa thiết bị bảo vệ trên và dưới (chọn lọc)'),
  ('DU_PHONG_MO_DUN_PCT', 'du_phong', 20, null, '%', 'Dự phòng số mô đun của tủ'),
  ('DU_PHONG_DAU_TU_M', 'du_phong', 0.5, null, 'm', 'Chiều dài dự phòng tại đầu tủ'),
  ('DU_PHONG_DAU_THIET_BI_M', 'du_phong', 0.3, null, 'm', 'Chiều dài dự phòng tại đầu thiết bị'),
  ('DU_PHONG_CHIEU_DAI_PCT', 'du_phong', 5, null, '%', 'Dự phòng chiều dài cáp theo tỉ lệ'),
  ('CAO_DO_DAY_TU_M', 'vi_tri_tu', 1.5, null, 'm', 'Cao độ đáy tủ điện so với sàn hoàn thiện'),
  ('BUOC_QUET_VI_TRI_TU_M', 'vi_tri_tu', 0.1, null, 'm', 'Bước quét vị trí ứng viên đặt tủ trên tường'),
  ('LOP_TRAT_TOI_THIEU_M', 'vi_tri_tu', 0.03, null, 'm', 'Chiều dày lớp trát tối thiểu còn lại sau tủ âm tường'),
  ('KHOANG_HO_TRAN_M', 'tuyen_day', 0.1, null, 'm', 'Khoảng cách tuyến cáp dưới trần'),
  ('CACH_DAY_SAN_M', 'tuyen_day', 0.15, null, 'm', 'Khoảng cách tuyến cáp tới đáy sàn trên'),
  ('BUOC_LUOI_TUYEN_M', 'tuyen_day', 0.3, null, 'm', 'Bước lưới đồ thị đi tuyến'),
  ('CACH_TUONG_M', 'tuyen_day', 0.1, null, 'm', 'Khoảng cách tuyến cáp tới tường'),
  ('KHOANG_CACH_VAT_CAN_M', 'tuyen_day', 0.05, null, 'm', 'Khoảng cách an toàn tới vật cản'),
  ('SO_MACH_TOI_THIEU_DUNG_MANG', 'tuyen_day', 4, null, 'mạch', 'Số mạch đi chung tối thiểu để gom máng'),
  ('HE_SO_LAP_DAY_ONG_PCT', 'lap_day', 40, null, '%', 'Hệ số lấp đầy tối đa của ống luồn'),
  ('HE_SO_LAP_DAY_MANG_PCT', 'lap_day', 50, null, '%', 'Hệ số lấp đầy tối đa của máng'),
  ('HE_SO_DUONG_KINH_ONG', 'lap_day', 1.5, null, null, 'Tỉ lệ đường kính trong ống / đường kính cáp lớn nhất'),
  ('TU_TONG_KIEM_TU_TANG', 'phan_mach', null, 'true', null, 'Tủ tổng được kiêm tủ tầng (tầng đặt tủ tổng)'),
  ('SO_VONG_LAP_TOI_DA', 'vong_lap', 10, null, 'lần', 'Số vòng lặp tối đa của sizing')
) as v(ma, nhom, so, text_, don_vi, mo_ta);
