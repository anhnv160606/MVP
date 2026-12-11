-- =====================================================================
-- F045 — Ổ cắm theo nội thất và quy tắc phòng (engines/devices/outlet_plan.py, docs/architecture.md §10.10)
--
-- Nguồn (tra cứu 2026-12-11, bảng tham số người dùng duyệt cùng ngày):
--   QCVN 12:2014/BXD 2.1.13.2 (ổ có cực nối đất), 2.1.13.3 (1,5 m nơi dành cho trẻ em trừ khi có biện pháp
--   bảo vệ), 2.10.2.4–2.10.2.9 (khu tắm: RCD 30 mA, IPX4, không ổ 230 V trong vùng 0/1/2), Phụ lục N;
--   TCVN 9206:2012 9.3 (2–4 ổ/phòng ở), 9.4 (bếp 2–4 ổ 15 A), 9.5 (ổ chịu nước trong phòng tắm), 9.6;
--   IEC 60364-7-701:2019 701.30.102–104 (vùng 1, vùng 2 rộng 0,6 m, sen không khay: bán kính 1,2 m);
--   bản vẽ điện kỹ sư của ctr.ifc (1. DIEN_NUOC.dwg): đầu giường 0,65 m hai bên, TV 0,4 + 1,2 m,
--   mặt bếp 1,2 m, hút mùi 1,7 m, tủ lạnh 0,4 m, lavabo 1,2 m, bàn thờ 1,4 m, hành lang 0,4 m.
-- Quyết định người dùng 2026-12-11: ổ chung 0,4 m; ổ WC chống nước 3 cực theo quy chuẩn; cách chậu rửa
--   0,6 m và cách bếp nấu 0,5 m theo thông lệ Việt Nam.
-- Giá trị thông lệ/bản vẽ: 'Cần xác minh' + 'Giả định MVP: ...'; giá trị lấy từ quy chuẩn: 'Tham khảo'.
--
-- nhan_dien_noi_that : nhận diện nội thất/thiết bị vệ sinh IFC theo từ khóa (không dấu, khớp theo từ)
-- quy_tac_o_cam_phong: loại phòng (từ khóa trên tên IfcSpace) → số ổ tối thiểu/mục tiêu, lớp đầu cuối
-- quy_tac_o_cam      : nội thất → điểm ổ cắm (bố trí, cạnh tựa tường, lệch, cao độ, loại ổ)
-- =====================================================================

create table nhan_dien_noi_that (
  ma_quy_tac text primary key,
  loai_noi_that text not null,
  ten text not null,
  tu_khoa_nhan_dien text[] not null check (cardinality(tu_khoa_nhan_dien) > 0),
  uu_tien integer not null,
  tham_so_khoang_cach text,
  vung_tam text check (vung_tam in ('bon_tam', 'sen_khong_khay')),
  cao_chan_tuong boolean not null default false,
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint nhan_dien_noi_that_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table nhan_dien_noi_that is 'Nhận diện nội thất, thiết bị vệ sinh trong IFC kiến trúc để đặt ổ cắm theo nội thất';
comment on column nhan_dien_noi_that.loai_noi_that is 'Nhãn loại nội thất (giuong, ke_tivi, bep_nau, lavabo...), khóa sang quy_tac_o_cam';
comment on column nhan_dien_noi_that.tu_khoa_nhan_dien is 'Từ khóa (không dấu, khớp theo từ) trên Name/ObjectType/tên kiểu của phần tử';
comment on column nhan_dien_noi_that.uu_tien is 'Thứ tự xét (nhỏ trước); phần tử khớp dòng đầu tiên';
comment on column nhan_dien_noi_that.tham_so_khoang_cach is 'Mã tham_so_thiet_ke: ổ cắm phải cách nội thất này tối thiểu giá trị tham số';
comment on column nhan_dien_noi_that.cao_chan_tuong is 'Nội thất cao che kín tường (tủ lạnh, tủ quần áo): không đặt ổ phía sau ở mọi cao độ';
comment on column nhan_dien_noi_that.vung_tam is 'Phần tử tạo vùng khu tắm (QCVN 12 2.10.2): bon_tam (vùng 1 = bồn, vùng 2 rộng thêm) hoặc sen_khong_khay';

create table quy_tac_o_cam_phong (
  ma_quy_tac text primary key,
  loai_khong_gian text not null,
  tu_khoa_nhan_dien text[] not null default '{}',
  uu_tien integer not null,
  mac_dinh boolean not null default false,
  so_o_toi_thieu integer not null check (so_o_toi_thieu >= 0),
  so_o_muc_tieu integer not null,
  ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi),
  chong_nuoc boolean not null default false,
  cao_do_o_chung_m numeric check (cao_do_o_chung_m >= 0),
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_o_cam_phong_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh')),
  constraint quy_tac_o_cam_phong_so_o check (so_o_muc_tieu >= so_o_toi_thieu),
  constraint quy_tac_o_cam_phong_tu_khoa check (mac_dinh or cardinality(tu_khoa_nhan_dien) > 0)
);
create unique index quy_tac_o_cam_phong_mot_mac_dinh on quy_tac_o_cam_phong (mac_dinh) where mac_dinh;
comment on table quy_tac_o_cam_phong is 'Số vị trí ổ cắm tối thiểu/mục tiêu, lớp đầu cuối và yêu cầu chống nước theo loại phòng';
comment on column quy_tac_o_cam_phong.tu_khoa_nhan_dien is 'Từ khóa (không dấu, khớp theo từ) trên Name/LongName của IfcSpace';
comment on column quy_tac_o_cam_phong.so_o_toi_thieu is 'Số vị trí ổ cắm tối thiểu (ổ đôi tính một vị trí); thiếu → cảnh báo';
comment on column quy_tac_o_cam_phong.so_o_muc_tieu is 'Số vị trí mục tiêu; engine bổ sung ổ chung từ ứng viên tới số này';
comment on column quy_tac_o_cam_phong.cao_do_o_chung_m is 'Cao độ ổ bổ sung của phòng (m); NULL = theo quy_tac_cao_do_lap_dat';
comment on column quy_tac_o_cam_phong.chong_nuoc is 'Mọi ổ của phòng là loại chịu nước (IPX4) — khu tắm, ngoài trời';

create table quy_tac_o_cam (
  ma_quy_tac text primary key,
  loai_noi_that text not null,
  quy_tac_phong_ma text references quy_tac_o_cam_phong(ma_quy_tac),
  muc_dich text not null,
  bo_tri text not null check (bo_tri in ('hai_ben', 'mot_ben', 'giua')),
  canh_tua text not null check (canh_tua in ('ngan', 'dai', 'gan_nhat')),
  lech_m numeric not null check (lech_m >= 0),
  cao_do_m numeric not null check (cao_do_m >= 0),
  loai_o text not null check (loai_o in ('don', 'doi')),
  chong_nuoc boolean not null default false,
  mach_rieng boolean not null default false,
  bo_qua_khoang_cach boolean not null default false,
  ma_lop_dau_cuoi text references lop_dau_cuoi(ma_lop_dau_cuoi),
  so_hieu_van_ban text,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_o_cam_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_o_cam is 'Điểm ổ cắm sinh theo nội thất: bố trí quanh nội thất trên tường nó tựa vào';
comment on column quy_tac_o_cam.quy_tac_phong_ma is 'Chỉ áp dụng trong loại phòng này (NULL = mọi phòng)';
comment on column quy_tac_o_cam.bo_tri is 'hai_ben: một ổ mỗi bên nội thất; mot_ben: một ổ một bên; giua: giữa cạnh tựa tường';
comment on column quy_tac_o_cam.canh_tua is 'Cạnh nội thất tựa tường: ngan (đầu giường), dai (kệ TV, sofa), gan_nhat';
comment on column quy_tac_o_cam.lech_m is 'Khoảng cách dọc tường từ mép nội thất tới tâm ổ (giua: lệch khỏi tâm)';
comment on column quy_tac_o_cam.cao_do_m is 'Cao độ tâm ổ so với sàn hoàn thiện (m)';
comment on column quy_tac_o_cam.bo_qua_khoang_cach is 'Không xét khoảng cách tới chậu rửa/bếp nấu (ổ hút mùi trên cao, ổ trong tủ)';

do $$
declare t text;
begin
  foreach t in array array['nhan_dien_noi_that', 'quy_tac_o_cam_phong', 'quy_tac_o_cam'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy "doc_playbook" on %I for select to authenticated using (true)', t);
    execute format('revoke all on public.%I from public, anon, authenticated, service_role', t);
    execute format('grant select on public.%I to service_role, authenticated', t);
  end loop;
end $$;

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('BO_TRI_O_CAM_CACH_CHAU_RUA_M', 'bo_tri', 0.6, 'm',
   'Khoảng cách tối thiểu từ chậu rửa/lavabo tới tâm ổ cắm', null, 'Cần xác minh',
   'Giả định MVP: thông lệ thiết kế Việt Nam 0,6 m (người dùng chọn 2026-12-11; hướng dẫn Anh dùng 0,3 m)'),
  ('BO_TRI_O_CAM_CACH_BEP_NAU_M', 'bo_tri', 0.5, 'm',
   'Khoảng cách tối thiểu từ bếp nấu tới tâm ổ cắm (trừ ổ hút mùi, ổ trong tủ)', null, 'Cần xác minh',
   'Giả định MVP: thông lệ thiết kế Việt Nam 0,5 m (người dùng chọn 2026-12-11)'),
  ('BO_TRI_O_CAM_VUNG_2_M', 'bo_tri', 0.6, 'm',
   'Bề rộng vùng 2 khu tắm tính từ biên vùng 1 (bồn tắm); không đặt ổ 230 V trong vùng 0/1/2 (QCVN 12 2.10.2.9, Phụ lục N; IEC 60364-7-701:2019 701.30.104)',
   'QCVN 12:2014/BXD', 'Tham khảo', null),
  ('BO_TRI_O_CAM_VUNG_1_SEN_M', 'bo_tri', 1.2, 'm',
   'Bán kính vùng 1 quanh điểm cấp nước của sen không khay, không có vùng 2 (IEC 60364-7-701 701.30.3 / 2019: 701.30.103)',
   'TCVN 7447-7-701:2011', 'Tham khảo', null),
  ('BO_TRI_O_CAM_MAN_CHE_DUOI_M', 'bo_tri', 1.5, 'm',
   'Ổ cắm thấp hơn cao độ này dùng loại có màn che an toàn (QCVN 12 2.1.13.3)',
   'QCVN 12:2014/BXD', 'Tham khảo', null),
  ('BO_TRI_O_CAM_SAT_TUONG_M', 'bo_tri', 0.4, 'm',
   'Khe hở tối đa giữa cạnh nội thất và mặt tường để coi nội thất tựa vào tường đó', null, 'Cần xác minh',
   'Giả định MVP: 0,4 m (nội thất kê sát hoặc gần tường)'),
  ('BO_TRI_O_CAM_DICH_TOI_DA_M', 'bo_tri', 1.0, 'm',
   'Khoảng dịch tối đa dọc tường khỏi điểm neo theo nội thất khi điểm neo bị chặn', null, 'Cần xác minh',
   'Giả định MVP: 1,0 m');

insert into nhan_dien_noi_that (ma_quy_tac, loai_noi_that, ten, tu_khoa_nhan_dien, uu_tien,
  tham_so_khoang_cach, vung_tam, cao_chan_tuong, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.loai, v.ten, v.tu_khoa, v.uu_tien, v.kc, v.vung, v.cao, 'Cần xác minh', 'Giả định MVP: ' || v.ly_do
from (values
  ('NT-TAB-DAU-GIUONG', 'tab_dau_giuong', 'Tab đầu giường',
   array['tab dau giuong', 'tad dau giuong', 'tu dau giuong', 'ban dau giuong', 'nightstand', 'bedside'],
   10, null::text, null::text, false, 'xét trước giường vì tên chứa "giường"'),
  ('NT-GIUONG', 'giuong', 'Giường', array['giuong', 'bed'], 20, null, null, false, 'tên nội thất thông dụng'),
  ('NT-KE-TIVI', 'ke_tivi', 'Kệ tivi', array['ke tivi', 'ke tv', 'tivi', 'tv', 'television'], 30, null, null, false,
   'tên nội thất thông dụng'),
  ('NT-SOFA', 'sofa', 'Sofa, bộ bàn ghế phòng khách', array['sofa', 'couch', 'ban ghe'], 40, null, null, false,
   '"bàn ghế" chỉ dùng cho quy tắc phòng khách'),
  ('NT-BAN-LAM-VIEC', 'ban_lam_viec', 'Bàn làm việc, bàn học', array['ban lam viec', 'ban hoc', 'desk'], 50,
   null, null, false, 'tên nội thất thông dụng'),
  ('NT-BAN-THO', 'ban_tho', 'Bàn thờ', array['ban tho', 'altar'], 60, null, null, false, 'tên nội thất thông dụng'),
  ('NT-BEP-NAU', 'bep_nau', 'Bếp nấu', array['bep ga', 'bep tu', 'bep dien', 'bep hong ngoai', 'cooktop', 'hob', 'stove'],
   70, 'BO_TRI_O_CAM_CACH_BEP_NAU_M', null, false, 'không dùng từ "bếp" đơn lẻ (trùng "tủ bếp")'),
  ('NT-LAVABO', 'lavabo', 'Lavabo', array['lavabo', 'chau rua mat', 'basin', 'washbasin'], 80,
   'BO_TRI_O_CAM_CACH_CHAU_RUA_M', null, false, 'xét trước chậu rửa'),
  ('NT-CHAU-RUA', 'chau_rua', 'Chậu rửa bát', array['chau rua', 'sink'], 90, 'BO_TRI_O_CAM_CACH_CHAU_RUA_M', null,
   false, 'chậu rửa bếp'),
  ('NT-TU-QUAN-AO', 'tu_quan_ao', 'Tủ quần áo', array['tu quan ao', 'tu ao', 'wardrobe', 'closet'], 95, null, null,
   true, 'tủ cao che kín tường, không có ổ riêng'),
  ('NT-TU-LANH', 'tu_lanh', 'Tủ lạnh', array['tu lanh', 'tulanh', 'refrigerator', 'fridge'], 100, null, null, true,
   'tên nội thất thông dụng; tủ cao che kín tường'),
  ('NT-BON-TAM', 'bon_tam', 'Bồn tắm', array['bon tam', 'bathtub', 'bath'], 110, null, 'bon_tam', false,
   'vùng khu tắm theo QCVN 12 2.10.2'),
  ('NT-SEN-TAM', 'sen_tam', 'Sen tắm', array['sen tam', 'voi sen', 'shower'], 120, null, 'sen_khong_khay', false,
   'coi là sen không khay (an toàn hơn khi IFC không cho biết khay)')
) as v(ma, loai, ten, tu_khoa, uu_tien, kc, vung, cao, ly_do);

insert into quy_tac_o_cam_phong (ma_quy_tac, loai_khong_gian, tu_khoa_nhan_dien, uu_tien, mac_dinh,
  so_o_toi_thieu, so_o_muc_tieu, ma_lop_dau_cuoi, chong_nuoc, cao_do_o_chung_m, so_hieu_van_ban,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.loai, v.tu_khoa, v.uu_tien, v.mac_dinh, v.toi_thieu, v.muc_tieu, v.lop, v.nuoc, v.cao, v.vb,
       'Cần xác minh', 'Giả định MVP: ' || v.ly_do
from (values
  ('OCP-KHONG', 'Không bố trí ổ cắm',
   array['be', 'be nuoc', 'roof', 'mai', 'hop ky thuat', 'hkt', 'shaft', 'cau thang', 'stair'],
   10, false, 0, 0, null::text, false, null::numeric, null::text, 'bể nước, mái, hộp kỹ thuật, cầu thang không đặt ổ chung'),
  ('OCP-BAN-CONG', 'Ban công, sân, sân thượng',
   array['ban cong', 'logia', 'san thuong', 'san phoi', 'balcony', 'terrace'],
   20, false, 0, 1, 'ĐIỂM-003', true, 1.2, null, '1 ổ ngoài trời chịu nước (IP44 có mái che), cao 1,2 m (thông lệ 1,0–1,2 m)'),
  ('OCP-WC', 'Vệ sinh, phòng tắm', array['wc', 've sinh', 'phong tam', 'tam', 'toilet', 'bathroom'],
   30, false, 1, 1, 'ĐIỂM-003', true, 1.2, 'TCVN 9206:2012 9.5; QCVN 12:2014/BXD 2.10.2',
   'bản vẽ ctr.ifc: 1 ổ chống nước 1,2 m cạnh lavabo; ổ 3 cực theo QCVN 12 2.1.13.2'),
  ('OCP-BEP', 'Bếp, phòng ăn', array['bep', 'an', 'phong an', 'kitchen', 'dining', 'pantry'],
   40, false, 2, 6, 'ĐIỂM-005', false, null, 'TCVN 9206:2012 9.4', 'tối thiểu theo TCVN 9206 9.4; mục tiêu theo bản vẽ ctr.ifc'),
  ('OCP-NGU', 'Phòng ngủ', array['ngu', 'p ngu', 'phong ngu', 'bedroom', 'master'],
   50, false, 2, 4, 'ĐIỂM-004', false, null, 'TCVN 9206:2012 9.3', 'tối thiểu theo TCVN 9206 9.3; mục tiêu 4 theo bản vẽ ctr.ifc'),
  ('OCP-KHACH', 'Phòng khách, sinh hoạt chung', array['khach', 'phong khach', 'sinh hoat', 'living', 'family'],
   60, false, 2, 6, 'ĐIỂM-003', false, null, 'TCVN 9206:2012 9.3', 'tối thiểu theo TCVN 9206 9.3; mục tiêu 6 theo bản vẽ ctr.ifc'),
  ('OCP-THO', 'Phòng thờ', array['tho', 'gian tho', 'phong tho', 'altar'],
   70, false, 1, 3, 'ĐIỂM-003', false, null, null, 'bản vẽ ctr.ifc: 2 ổ bàn thờ + 1 ổ góc'),
  ('OCP-LAM-VIEC', 'Phòng làm việc, học', array['lam viec', 'phong hoc', 'hoc', 'office', 'study'],
   75, false, 2, 4, 'ĐIỂM-003', false, null, 'TCVN 9206:2012 9.3', 'tối thiểu theo TCVN 9206 9.3'),
  ('OCP-GIAO-THONG', 'Hành lang, sảnh', array['hanh lang', 'sanh', 'corridor', 'hall', 'entrance', 'lobby'],
   80, false, 1, 1, 'ĐIỂM-003', false, null, null, 'bản vẽ ctr.ifc: 1 ổ 0,4 m cho máy hút bụi'),
  ('OCP-GARA', 'Gara, để xe', array['gara', 'garage', 'de xe'],
   90, false, 1, 2, 'ĐIỂM-003', true, 1.2, null, 'gara 1–2 ổ chịu nước cao 1,2 m (tránh va chạm xe, như quy_tac_phong Gara)'),
  ('OCP-MAC-DINH', 'Phòng khác', array[]::text[],
   1000, true, 1, 2, 'ĐIỂM-003', false, null, null, 'phòng không nhận diện được: 1–2 ổ chung')
) as v(ma, loai, tu_khoa, uu_tien, mac_dinh, toi_thieu, muc_tieu, lop, nuoc, cao, vb, ly_do);

insert into quy_tac_o_cam (ma_quy_tac, loai_noi_that, quy_tac_phong_ma, muc_dich, bo_tri, canh_tua, lech_m,
  cao_do_m, loai_o, chong_nuoc, mach_rieng, bo_qua_khoang_cach, ma_lop_dau_cuoi, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
select v.ma, v.loai, v.phong, v.muc_dich, v.bo_tri, v.canh, v.lech, v.cao, v.o, v.nuoc, false, v.bo_qua, v.lop,
       'Cần xác minh', 'Giả định MVP: ' || v.ly_do
from (values
  ('OC-DAU-GIUONG', 'giuong', null::text, 'dau_giuong', 'hai_ben', 'ngan', 0.15::numeric, 0.65::numeric, 'doi',
   false, false, null::text, 'bản vẽ ctr.ifc: hai bên đầu giường 0,65 m; tâm cách mép giường 0,15 m'),
  ('OC-SOFA', 'sofa', 'OCP-KHACH', 'sofa', 'hai_ben', 'dai', 0.15, 0.4, 'doi', false, false, null,
   'bản vẽ ctr.ifc: hai đầu sofa 0,4 m'),
  ('OC-TIVI', 'ke_tivi', null, 'tivi', 'giua', 'dai', 0.3, 0.4, 'doi', false, false, null,
   'bản vẽ ctr.ifc: ổ sau kệ TV 0,4 m (lệch 0,3 m khỏi tâm để tách ổ TV treo)'),
  ('OC-TIVI-TREO', 'ke_tivi', null, 'tivi_treo', 'giua', 'dai', 0, 1.2, 'doi', false, false, null,
   'bản vẽ ctr.ifc: ổ TV treo tường 1,2 m'),
  ('OC-BAN-LAM-VIEC', 'ban_lam_viec', null, 'ban_lam_viec', 'giua', 'dai', 0, 0.9, 'doi', false, false, null,
   'thông lệ: ổ trên mặt bàn 0,7–1,0 m'),
  ('OC-BAN-THO', 'ban_tho', null, 'ban_tho', 'hai_ben', 'dai', 0.1, 1.4, 'doi', false, false, null,
   'bản vẽ ctr.ifc: hai ổ bàn thờ 1,4 m (đèn thờ)'),
  ('OC-MAT-BEP', 'bep_nau', null, 'mat_bep', 'hai_ben', 'dai', 0.5, 1.2, 'doi', false, false, 'ĐIỂM-005',
   'bản vẽ ctr.ifc: ổ mặt bếp 1,2 m; cách bếp nấu 0,5 m (thông lệ VN)'),
  ('OC-HUT-MUI', 'bep_nau', null, 'hut_mui', 'giua', 'dai', 0, 1.7, 'don', false, true, 'ĐIỂM-005',
   'bản vẽ ctr.ifc: ổ máy hút mùi 1,7 m trên trục bếp'),
  ('OC-TU-LANH', 'tu_lanh', null, 'tu_lanh', 'mot_ben', 'gan_nhat', 0.15, 0.4, 'don', false, false, null,
   'bản vẽ ctr.ifc: ổ tủ lạnh 0,4 m cạnh tủ'),
  ('OC-LAVABO', 'lavabo', null, 'lavabo', 'mot_ben', 'gan_nhat', 0.6, 1.2, 'doi', true, false, null,
   'bản vẽ ctr.ifc: ổ cạnh lavabo 1,2 m; cách chậu 0,6 m (thông lệ VN); chống nước 3 cực (QCVN 12 2.1.13.2)')
) as v(ma, loai, phong, muc_dich, bo_tri, canh, lech, cao, o, nuoc, bo_qua, lop, ly_do);
