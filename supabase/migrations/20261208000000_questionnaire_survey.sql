-- =====================================================================
-- Bảng hỏi Phase 0 theo phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)
-- Quyết định người dùng 2026-12-08 (docs/architecture.md §9.4):
--   * Bảng hỏi hỏi đúng các mục của phiếu: phần đầu phiếu, 23 mục I–VII (sheet 1) và bảng kê
--     thiết bị theo từng phòng (sheet 2). Người dùng trả lời bằng lựa chọn hoặc số nguyên.
--   * Câu hỏi, lựa chọn, công suất quy đổi và quy tắc điền sẵn từ IFC nằm trong playbook
--     (không hard-code trong code). Không đọc Excel lúc runtime: nội dung phiếu chép vào đây.
--   * Mục khảo sát chép nguyên văn phiếu → 'Tham khảo'. Cấu trúc câu hỏi, lựa chọn, công suất,
--     quy tắc nhận diện là giả định MVP → 'Cần xác minh' + ghi_chu_gia_dinh.
--   * Lớp phụ tải mới (TẢI-022..029) cho thiết bị phiếu hỏi mà playbook cũ chưa có.
-- Chỉ thêm mới; không sửa migration cũ. Mọi insert dùng on conflict do nothing.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Bảng
-- ---------------------------------------------------------------------
create table muc_khao_sat (
  ma_muc text primary key,
  phan text not null,
  thu_tu_phan int not null,
  hang_muc text not null,
  cau_hoi_chi_tiet text not null,
  muc_dich text not null,
  thu_tu int not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint muc_khao_sat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table muc_khao_sat is 'Mục khảo sát (sheet 1 phiếu khảo sát thiết kế điện dân dụng)';
comment on column muc_khao_sat.ma_muc is 'STT mục trên phiếu (1.1 … 7.2)';
comment on column muc_khao_sat.phan is 'Phần của phiếu (I … VII)';
comment on column muc_khao_sat.hang_muc is 'Hạng mục khảo sát';
comment on column muc_khao_sat.cau_hoi_chi_tiet is 'Câu hỏi chi tiết cần làm rõ';
comment on column muc_khao_sat.muc_dich is 'Mục đích thiết kế kỹ thuật';

create table cau_hoi_khao_sat (
  ma_cau_hoi text primary key,
  ma_muc text references muc_khao_sat(ma_muc),
  pham_vi text not null check (pham_vi in ('thong_tin_chung', 'cong_trinh', 'phong')),
  noi_dung text not null,
  cot_bang_ke text,
  kieu_tra_loi text not null check (kieu_tra_loi in (
    'chon_mot', 'chon_nhieu', 'so_nguyen', 'so_luong_theo_lua_chon', 'van_ban', 'ngay', 'phong')),
  gia_tri_min int,
  gia_tri_max int,
  don_vi text,
  bat_buoc boolean not null default false,
  thu_tu int not null,
  lop_phu_tai_ma text references lop_phu_tai(ma_lop_phu_tai),
  cong_suat_tu_cau_hoi text,
  ghi_de_cho text,
  hien_khi jsonb,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint cau_hoi_khao_sat_muc check ((pham_vi = 'thong_tin_chung') = (ma_muc is null) or pham_vi = 'phong'),
  constraint cau_hoi_khao_sat_min_max check (gia_tri_min is null or gia_tri_max is null or gia_tri_min <= gia_tri_max),
  constraint cau_hoi_khao_sat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table cau_hoi_khao_sat is 'Câu hỏi con của phiếu khảo sát: phần đầu phiếu, mục I–VII, cột bảng kê theo phòng';
comment on column cau_hoi_khao_sat.pham_vi is 'thong_tin_chung: đầu phiếu; cong_trinh: cả công trình; phong: từng phòng (bảng kê sheet 2)';
comment on column cau_hoi_khao_sat.cot_bang_ke is 'Cột của bảng kê chi tiết theo phòng (sheet 2) mà câu hỏi thuộc về';
comment on column cau_hoi_khao_sat.kieu_tra_loi is 'chon_mot | chon_nhieu | so_nguyen | so_luong_theo_lua_chon (số nguyên cho từng lựa chọn) | van_ban | ngay | phong (chọn một phòng IFC)';
comment on column cau_hoi_khao_sat.lop_phu_tai_ma is 'Câu số lượng sinh yêu cầu tải lớp này';
comment on column cau_hoi_khao_sat.cong_suat_tu_cau_hoi is 'Câu (cùng phòng) có lựa chọn mang cong_suat_w cho yêu cầu tải của câu số lượng này';
comment on column cau_hoi_khao_sat.ghi_de_cho is 'Đích ghi đè dạng ma_cau_hoi:gia_tri: công suất (don_vi kW/W hoặc lựa chọn có cong_suat_w) hoặc số pha (lựa chọn có so_pha) của yêu cầu tải sinh từ lựa chọn đó';
comment on column cau_hoi_khao_sat.hien_khi is 'Điều kiện hiển thị: {"cau_hoi": ma, "co_mot_trong": [gia_tri]} hoặc {"cau_hoi": ma, "lon_hon": n}';

create table lua_chon_khao_sat (
  ma_cau_hoi text not null references cau_hoi_khao_sat(ma_cau_hoi),
  gia_tri text not null,
  nhan text not null,
  thu_tu int not null,
  ma_muc text references muc_khao_sat(ma_muc),
  lop_phu_tai_ma text references lop_phu_tai(ma_lop_phu_tai),
  cong_suat_w numeric check (cong_suat_w > 0),
  so_pha int check (so_pha in (1, 3)),
  dien_tich_toi_da_m2 numeric check (dien_tich_toi_da_m2 > 0),
  tu_khoa_phong text[] not null default '{}',
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  primary key (ma_cau_hoi, gia_tri),
  constraint lua_chon_khao_sat_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table lua_chon_khao_sat is 'Lựa chọn của câu hỏi khảo sát';
comment on column lua_chon_khao_sat.ma_muc is 'Mục phiếu mà lựa chọn thuộc về (bảng kê thiết bị theo phòng)';
comment on column lua_chon_khao_sat.cong_suat_w is 'Công suất quy đổi cho yêu cầu tải (W)';
comment on column lua_chon_khao_sat.dien_tich_toi_da_m2 is 'Gợi ý theo diện tích phòng: lựa chọn nhỏ nhất có dien_tich_toi_da_m2 >= diện tích';
comment on column lua_chon_khao_sat.tu_khoa_phong is 'Từ khóa tên phòng IFC để điền sẵn kiểu theo_phong';

create table quy_tac_dien_san (
  ma_quy_tac text primary key,
  ten_quy_tac text not null,
  doi_tuong text not null check (doi_tuong in ('phan_tu', 'phong', 'ca_hai', 'mo_hinh')),
  lop_ifc text[] not null default '{}',
  nhom_tu_khoa jsonb not null default '[]'::jsonb,
  tu_khoa_loai_tru text[] not null default '{}',
  ma_cau_hoi text not null references cau_hoi_khao_sat(ma_cau_hoi),
  cach_dien text not null check (cach_dien in (
    'chon', 'them', 'dem', 'theo_phong', 'theo_dien_tich', 'phong_chua', 'so_tang', 'tong_dien_tich', 'ten_du_an')),
  gia_tri text,
  muc_do text not null check (muc_do in ('ifc', 'goi_y')),
  thu_tu int not null,
  ghi_chu text not null,
  tinh_trang_kiem_chung trang_thai_kiem_chung not null,
  ghi_chu_gia_dinh text,
  constraint quy_tac_dien_san_gia_dinh check (
    ghi_chu_gia_dinh is null
    or (ghi_chu_gia_dinh like 'Giả định MVP:%' and tinh_trang_kiem_chung = 'Cần xác minh'))
);
comment on table quy_tac_dien_san is 'Quy tắc điền sẵn câu trả lời khảo sát từ IFC kiến trúc';
comment on column quy_tac_dien_san.nhom_tu_khoa is 'Mảng các nhóm từ khóa; mọi nhóm phải khớp ít nhất một đối tượng trong phạm vi (phòng hoặc công trình). So khớp không phân biệt hoa thường, bỏ dấu, theo ranh giới chữ';
comment on column quy_tac_dien_san.tu_khoa_loai_tru is 'Đối tượng khớp một từ khóa loại trừ thì bỏ qua';
comment on column quy_tac_dien_san.cach_dien is 'chon | them | dem | theo_phong | theo_dien_tich | phong_chua | so_tang | tong_dien_tich | ten_du_an';
comment on column quy_tac_dien_san.muc_do is 'ifc: thấy trực tiếp trong IFC; goi_y: suy luận, người dùng phải xác nhận';

alter table muc_khao_sat enable row level security;
alter table cau_hoi_khao_sat enable row level security;
alter table lua_chon_khao_sat enable row level security;
alter table quy_tac_dien_san enable row level security;
create policy "doc_playbook" on muc_khao_sat for select to authenticated using (true);
create policy "doc_playbook" on cau_hoi_khao_sat for select to authenticated using (true);
create policy "doc_playbook" on lua_chon_khao_sat for select to authenticated using (true);
create policy "doc_playbook" on quy_tac_dien_san for select to authenticated using (true);

do $$
declare
  ten_bang text;
begin
  foreach ten_bang in array array['muc_khao_sat', 'cau_hoi_khao_sat', 'lua_chon_khao_sat', 'quy_tac_dien_san']
  loop
    execute format('revoke all on public.%I from public, anon, authenticated, service_role', ten_bang);
    execute format('grant select on public.%I to service_role, authenticated', ten_bang);
  end loop;
end $$;

-- ---------------------------------------------------------------------
-- 2. lop_phu_tai: thiết bị phiếu hỏi mà playbook chưa có
-- ---------------------------------------------------------------------
insert into lop_phu_tai (ma_lop_phu_tai, ten_lop_phu_tai, nhom_phu_tai, cong_suat_min_w, cong_suat_max_w, co_so_xac_dinh_chinh, he_so_nhu_cau, don_vi_khoi_luong, ghi_chu_ky_thuat, nguon_quy_tac, tinh_trang_kiem_chung, he_so_cong_suat, so_pha, ghi_chu_gia_dinh) values
  ('TẢI-022', 'Máy rửa bát', 'Gia nhiệt', 1200, 2400, 'Theo nhãn điện máy', 0.5, 'Theo thiết bị hoặc phòng', 'Gia nhiệt nước chiếm phần lớn công suất', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.95, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 1200–2400 W, he_so_nhu_cau 0.5, he_so_cong_suat 0.95, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-023', 'Máy lọc nước', 'Thiết bị gia dụng', 20, 150, 'Theo nhãn điện máy', 1, 'Theo thiết bị hoặc phòng', 'Bơm và đèn UV công suất nhỏ', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.9, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 20–150 W, he_so_nhu_cau 1, he_so_cong_suat 0.9, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-024', 'Bồn cầu thông minh', 'Thiết bị gia dụng', 300, 1500, 'Theo nhãn điện máy', 0.5, 'Theo thiết bị hoặc phòng', 'Sưởi nước và nắp; ổ cắm chống nước cạnh bồn cầu', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.95, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 300–1500 W, he_so_nhu_cau 0.5, he_so_cong_suat 0.95, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-025', 'Đèn sưởi nhà tắm', 'Gia nhiệt', 600, 1500, 'Theo nhãn điện máy', 0.7, 'Theo thiết bị hoặc phòng', 'Bóng sưởi hồng ngoại, tải điện trở', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 1, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 600–1500 W, he_so_nhu_cau 0.7, he_so_cong_suat 1, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-026', 'Gương đèn LED', 'Thiết bị gia dụng', 10, 100, 'Theo nhãn điện máy', 1, 'Theo thiết bị hoặc phòng', 'Đèn LED và cảm ứng', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.9, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 10–100 W, he_so_nhu_cau 1, he_so_cong_suat 0.9, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-027', 'Cửa cuốn', 'Động cơ', 200, 800, 'Theo nhãn điện máy', 0.3, 'Theo thiết bị hoặc phòng', 'Động cơ chạy ngắn hạn', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.8, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 200–800 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-028', 'Cổng tự động', 'Động cơ', 150, 600, 'Theo nhãn điện máy', 0.3, 'Theo thiết bị hoặc phòng', 'Động cơ chạy ngắn hạn', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.8, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 150–600 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm)'),
  ('TẢI-029', 'Rèm tự động', 'Động cơ gia dụng', 30, 200, 'Theo nhãn điện máy', 0.3, 'Theo thiết bị hoặc phòng', 'Động cơ rèm; ổ cắm trên hộp rèm', 'Phiếu khảo sát 2026-12-08', 'Cần xác minh', 0.8, 1, 'Giả định MVP: thiết bị phiếu khảo sát; khoảng 30–200 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm)')
on conflict (ma_lop_phu_tai) do nothing;

-- ---------------------------------------------------------------------
-- 3. muc_khao_sat (nguyên văn sheet 1)
-- ---------------------------------------------------------------------
insert into muc_khao_sat (ma_muc, phan, thu_tu_phan, hang_muc, cau_hoi_chi_tiet, muc_dich, thu_tu, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('1.1', 'I. THÔNG TIN CHUNG & NGUỒN ĐIỆN CẤP', 1, 'Nguồn điện lưới', 'Công trình xin cấp điện 1 pha (220V) hay 3 pha (380V)? Công suất đăng ký công tơ dự kiến bao nhiêu?', 'Tính toán tổng phụ tải, chọn CB tổng, tiết diện cáp trục đứng và cân pha (nếu 3 pha).', 1, 'Tham khảo', null),
  ('1.2', 'I. THÔNG TIN CHUNG & NGUỒN ĐIỆN CẤP', 1, 'Mặt bằng nội thất', 'Đã có bản vẽ bố trí vật dụng nội thất (giường, tủ, sofa, bàn ăn, kệ bếp, bàn làm việc) chốt phương án chưa?', 'Xác định chính xác cao độ, vị trí ổ cắm, công tắc và đèn để tránh bị đồ nội thất che khuất hoặc gây chói.', 2, 'Tham khảo', null),
  ('1.3', 'I. THÔNG TIN CHUNG & NGUỒN ĐIỆN CẤP', 1, 'Trần và kết cấu', 'Các phòng dùng trần bê tông sơn trực tiếp hay đóng trần thạch cao (trần phẳng hay trần giật cấp)?', 'Lựa chọn chủng loại đèn (âm trần downlight, đèn hắt khe, đèn ốp nổi) và tuyến ống đi trên trần.', 3, 'Tham khảo', null),
  ('1.4', 'I. THÔNG TIN CHUNG & NGUỒN ĐIỆN CẤP', 1, 'Nguồn dự phòng', 'Nhà có sử dụng máy phát điện, bộ lưu điện (UPS) hoặc điện năng lượng mặt trời không? Cần duy trì điện cho thiết bị nào khi mất điện?', 'Bố trí tủ chuyển nguồn tự động (ATS) và tách riêng các tuyến tải ưu tiên.', 4, 'Tham khảo', null),
  ('2.1', 'II. HỆ THỐNG ĐIỀU HÒA KHÔNG KHÍ & THÔNG GIÓ', 2, 'Phạm vi lắp đặt', 'Những phòng/khu vực nào lắp điều hòa (Phòng ngủ, phòng khách, phòng bếp/ăn, phòng thờ...)?', 'Xác định số lượng tuyến dây nguồn độc lập và CB bảo vệ tại tủ điện tầng.', 5, 'Tham khảo', null),
  ('2.2', 'II. HỆ THỐNG ĐIỀU HÒA KHÔNG KHÍ & THÔNG GIÓ', 2, 'Chủng loại & Công suất', 'Lắp loại treo tường cục bộ, âm trần nối ống gió, cassette hay hệ thống Multi? Dự kiến công suất (BTU/HP) từng phòng?', 'Tính tiết diện dây dẫn (2.5mm² hay 4.0mm²), chọn vị trí cấp nguồn (tại dàn nóng hay dàn lạnh).', 6, 'Tham khảo', null),
  ('2.3', 'II. HỆ THỐNG ĐIỀU HÒA KHÔNG KHÍ & THÔNG GIÓ', 2, 'Vị trí dàn nóng', 'Dàn nóng dự kiến đặt tập trung ở đâu (ban công, logia, sân thượng hay treo mặt ngoài)?', 'Bố trí đầu chờ dây nguồn, ống đồng dẫn gas và ống thoát nước ngưng.', 7, 'Tham khảo', null),
  ('2.4', 'II. HỆ THỐNG ĐIỀU HÒA KHÔNG KHÍ & THÔNG GIÓ', 2, 'Thông gió & Hút mùi', 'Các phòng vệ sinh, kho, phòng kín có lắp quạt hút âm trần/gắn tường không? Dùng chung công tắc đèn hay bật tắt riêng?', 'Đặt đầu chờ trên trần WC và bố trí hạt công tắc điều khiển.', 8, 'Tham khảo', null),
  ('3.1', 'III. HỆ THỐNG CẤP NƯỚC NÓNG & BƠM NƯỚC', 3, 'Thiết bị nước nóng', 'Nhà dùng bình nóng lạnh gián tiếp (từng phòng WC), máy nước nóng trực tiếp, hay máy nước nóng năng lượng mặt trời / Heat Pump?', 'Bố trí đầu chờ điện công suất lớn (2.5mm² - 4.0mm²), dây tiếp địa và công tắc 2 cực ngoài cửa WC.', 9, 'Tham khảo', null),
  ('3.2', 'III. HỆ THỐNG CẤP NƯỚC NÓNG & BƠM NƯỚC', 3, 'Máy bơm cấp nước', 'Nhà có dùng máy bơm đẩy cao (từ bể ngầm lên bồn mái) và/hoặc bơm tăng áp không? Công suất bơm dự kiến bao nhiêu HP?', 'Bố trí đầu chờ điện cho bơm và đi sẵn tuyến dây tín hiệu phao điện tự động lên bồn mái.', 10, 'Tham khảo', null),
  ('3.3', 'III. HỆ THỐNG CẤP NƯỚC NÓNG & BƠM NƯỚC', 3, 'Thiết bị lọc & Xử lý', 'Có lắp hệ thống lọc nước tổng đầu nguồn hoặc máy lọc nước uống tại bếp/tầng không?', 'Chừa sẵn ổ cắm chống ẩm tại khu vực kỹ thuật nước và dưới chậu rửa bếp.', 11, 'Tham khảo', null),
  ('4.1', 'IV. THIẾT BỊ BẾP & GIA DỤNG CÔNG SUẤT LỚN', 4, 'Khu vực bếp', 'Bếp sử dụng bếp từ (mấy vùng nấu, tổng công suất bao nhiêu kW) hay bếp gas? Có dùng lò nướng, lò vi sóng, máy hút mùi, máy rửa bát, tủ lạnh lớn?', 'Tách riêng các tuyến dây tiết diện lớn (2.5mm² - 6.0mm²) và CB riêng cho bếp từ, lò nướng; bố trí ổ cắm đúng khoang tủ bếp.', 12, 'Tham khảo', null),
  ('4.2', 'IV. THIẾT BỊ BẾP & GIA DỤNG CÔNG SUẤT LỚN', 4, 'Khu vực giặt phơi', 'Máy giặt và máy sấy đặt ở đâu (sân thượng, ban công hay phòng giặt riêng)? Dùng chung hay xếp chồng lên nhau?', 'Bố trí cụm ổ cắm đôi chống nước và dây tiếp địa an toàn tại khu giặt.', 13, 'Tham khảo', null),
  ('4.3', 'IV. THIẾT BỊ BẾP & GIA DỤNG CÔNG SUẤT LỚN', 4, 'Thiết bị WC hiện đại', 'Có lắp bồn cầu thông minh (nắp rửa điện tử), đèn sưởi nhà tắm, hoặc gương đèn LED cảm ứng không?', 'Bố trí ổ cắm có nắp che chống nước cạnh bồn cầu, đầu chờ trên trần/tường WC.', 14, 'Tham khảo', null),
  ('5.1', 'V. CHIẾU SÁNG, ĐIỀU KHIỂN & THIẾT BỊ ĐẶC THÙ NHÀ PHỐ', 5, 'Chiếu sáng trang trí', 'Ngoài đèn chiếu sáng chính, chủ nhà có yêu cầu đèn chùm, đèn thả bàn ăn, đèn rọi tranh, đèn hắt tủ, đèn cầu thang cảm ứng, đèn sân vườn/cổng?', 'Tính toán công suất chiếu sáng, bố trí đầu chờ dây đèn và vị trí công tắc đảo chiều (2 chiều) cho cầu thang, phòng ngủ.', 15, 'Tham khảo', null),
  ('5.2', 'V. CHIẾU SÁNG, ĐIỀU KHIỂN & THIẾT BỊ ĐẶC THÙ NHÀ PHỐ', 5, 'Hệ thống cơ điện khác', 'Nhà có lắp cửa cuốn, cổng tự động, thang máy gia đình, hoặc rèm tự động không?', 'Bố trí đầu chờ nguồn động lực (1 pha/3 pha cho thang máy), đầu chờ hộp điều khiển cửa cuốn và ổ cắm trên hộp rèm.', 16, 'Tham khảo', null),
  ('5.3', 'V. CHIẾU SÁNG, ĐIỀU KHIỂN & THIẾT BỊ ĐẶC THÙ NHÀ PHỐ', 5, 'Sạc xe điện', 'Khu vực gara/sân để xe có cần bố trí ổ cắm riêng hoặc bộ sạc cho xe máy điện / ô tô điện không?', 'Dự phòng công suất và kéo sẵn tuyến dây chịu tải cao ra khu vực để xe.', 17, 'Tham khảo', null),
  ('6.1', 'VI. HỆ THỐNG ĐIỆN NHẸ (ELV), AN NINH & CHỐNG SÉT', 6, 'Mạng Internet & Tivi', 'Vị trí đặt Modem nhà mạng tổng ở đâu? Những phòng nào cần cổng mạng LAN âm tường, vị trí đặt bộ phát Wi-Fi các tầng và vị trí treo Tivi?', 'Đi ống luồn dây mạng (Cat6) và cáp đồng trục riêng biệt với ống điện động lực để tránh nhiễu.', 18, 'Tham khảo', null),
  ('6.2', 'VI. HỆ THỐNG ĐIỆN NHẸ (ELV), AN NINH & CHỐNG SÉT', 6, 'An ninh & Liên lạc', 'Có lắp Camera quan sát (cổng, sân, hành lang, sân thượng), chuông cửa có hình (Doorphone), khóa cửa vân tay hay báo trộm/báo cháy?', 'Đặt sẵn đầu chờ cáp mạng/nguồn tại các góc treo camera, cổng nhà và tủ trung tâm an ninh.', 19, 'Tham khảo', null),
  ('6.3', 'VI. HỆ THỐNG ĐIỆN NHẸ (ELV), AN NINH & CHỐNG SÉT', 6, 'Nhà thông minh', 'Có dự định lắp thiết bị Smart Home (công tắc thông minh điều khiển qua điện thoại/giọng nói) không?', 'Bắt buộc kéo đủ cả dây nguội (N) xuống tất cả các hộp đế âm công tắc.', 20, 'Tham khảo', null),
  ('6.4', 'VI. HỆ THỐNG ĐIỆN NHẸ (ELV), AN NINH & CHỐNG SÉT', 6, 'Tiếp địa & Chống sét', 'Công trình có làm hệ thống tiếp địa an toàn và kim thu sét trên mái không?', 'Thiết kế bãi tiếp địa, hộp kiểm tra tiếp địa và kéo dây nối đất (PE) tới các ổ cắm 3 chấu, thiết bị vỏ kim loại.', 21, 'Tham khảo', null),
  ('7.1', 'VII. CHỦNG LOẠI VẬT TƯ & TIẾN ĐỘ', 7, 'Thương hiệu vật tư', 'Chủ nhà ưu tiên sử dụng hãng thiết bị nào cho công tắc/ổ cắm (Panasonic, Schneider, Sino...), CB đóng cắt (Schneider, LS, Panasonic...), dây dẫn (Cadivi...)?', 'Lập bảng thống kê vật tư (BOQ) và chọn kích thước đế âm tương thích (đế chữ nhật chuẩn Mỹ hay đế vuông chuẩn Anh/Châu Âu).', 22, 'Tham khảo', null),
  ('7.2', 'VII. CHỦNG LOẠI VẬT TƯ & TIẾN ĐỘ', 7, 'Hồ sơ bàn giao', 'Chủ nhà cần bộ bản vẽ mức độ nào (chỉ mặt bằng bố trí thiết bị, hay đầy đủ sơ đồ nguyên lý tủ điện, chi tiết lắp đặt và bảng bóc tách khối lượng)?', 'Thống nhất phạm vi công việc và tiến độ bàn giao hồ sơ thiết kế.', 23, 'Tham khảo', null)
on conflict (ma_muc) do nothing;

-- ---------------------------------------------------------------------
-- 4. cau_hoi_khao_sat
-- ---------------------------------------------------------------------
insert into cau_hoi_khao_sat (ma_cau_hoi, ma_muc, pham_vi, noi_dung, cot_bang_ke, kieu_tra_loi, gia_tri_min, gia_tri_max, don_vi, bat_buoc, thu_tu, lop_phu_tai_ma, cong_suat_tu_cau_hoi, ghi_de_cho, hien_khi, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('TT.ten_cong_trinh', null, 'thong_tin_chung', 'Tên công trình / Dự án', null, 'van_ban', null, null, null, false, 10, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.chu_dau_tu', null, 'thong_tin_chung', 'Chủ đầu tư', null, 'van_ban', null, null, null, false, 20, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.dia_diem', null, 'thong_tin_chung', 'Địa điểm xây dựng', null, 'van_ban', null, null, null, false, 30, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.so_tang', null, 'thong_tin_chung', 'Số tầng', null, 'so_nguyen', 1, 10, 'tầng', false, 40, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.dien_tich_san_m2', null, 'thong_tin_chung', 'Diện tích sàn', null, 'so_nguyen', 1, 5000, 'm²', false, 50, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.don_vi_thiet_ke', null, 'thong_tin_chung', 'Đơn vị / KTS thiết kế', null, 'van_ban', null, null, null, false, 60, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('TT.ngay_khao_sat', null, 'thong_tin_chung', 'Ngày khảo sát', null, 'ngay', null, null, null, false, 70, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('supply.phases', '1.1', 'cong_trinh', 'Công trình xin cấp điện 1 pha hay 3 pha?', null, 'chon_mot', null, null, null, true, 80, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.1_1.cong_suat_dang_ky_kw', '1.1', 'cong_trinh', 'Công suất đăng ký công tơ dự kiến', null, 'so_nguyen', 1, 200, 'kW', false, 90, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('supply.earthing_system', '1.1', 'cong_trinh', 'Hệ nối đất (kỹ sư điền, nếu biết)', null, 'chon_mot', null, null, null, false, 100, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.1_2.ban_ve_noi_that', '1.2', 'cong_trinh', 'Bản vẽ bố trí nội thất', null, 'chon_mot', null, null, null, false, 110, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.loai_tran', '1.3', 'phong', 'Loại trần', 'Loại trần (Bê tông / Thạch cao)', 'chon_mot', null, null, null, false, 1070, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.1_4.nguon_du_phong', '1.4', 'cong_trinh', 'Nguồn dự phòng sử dụng', null, 'chon_nhieu', null, null, null, false, 130, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.1_4.tai_uu_tien', '1.4', 'cong_trinh', 'Thiết bị cần duy trì điện khi mất điện', null, 'chon_nhieu', null, null, null, false, 140, null, null, null, '{"cau_hoi":"KS.1_4.nguon_du_phong","co_mot_trong":["may_phat","ups","dien_mat_troi"]}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.dieu_hoa_so_luong', '2.1', 'phong', 'Số điều hòa', 'Điều hòa (Số lượng & Công suất BTU)', 'so_nguyen', 0, 6, null, false, 1010, 'TẢI-006', 'P.dieu_hoa_cong_suat', null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.dieu_hoa_cong_suat', '2.2', 'phong', 'Công suất mỗi điều hòa', 'Điều hòa (Số lượng & Công suất BTU)', 'chon_mot', null, null, null, false, 1020, null, null, null, '{"cau_hoi":"P.dieu_hoa_so_luong","lon_hon":0}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.2_2.loai_dieu_hoa', '2.2', 'cong_trinh', 'Loại điều hòa', null, 'chon_nhieu', null, null, null, false, 170, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.2_3.vi_tri_dan_nong', '2.3', 'cong_trinh', 'Vị trí đặt dàn nóng', null, 'chon_nhieu', null, null, null, false, 180, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.2_4.kieu_quat_hut', '2.4', 'cong_trinh', 'Kiểu quạt hút', null, 'chon_mot', null, null, null, false, 190, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.2_4.dieu_khien_quat_hut', '2.4', 'cong_trinh', 'Điều khiển quạt hút', null, 'chon_mot', null, null, null, false, 200, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.3_1.thiet_bi_nuoc_nong', '3.1', 'cong_trinh', 'Thiết bị nước nóng sử dụng', null, 'chon_nhieu', null, null, null, false, 210, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.binh_nong_lanh', '3.1', 'phong', 'Bình nóng lạnh', 'Bình nóng lạnh (Loại & Dung tích)', 'chon_mot', null, null, null, false, 1030, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.3_2.loai_bom', '3.2', 'cong_trinh', 'Máy bơm cấp nước', null, 'chon_nhieu', null, null, null, false, 230, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.3_2.cong_suat_bom_day_cao', '3.2', 'cong_trinh', 'Công suất bơm đẩy cao', null, 'chon_mot', null, null, null, false, 240, null, null, 'P.thiet_bi_khac:bom_day_cao', '{"cau_hoi":"KS.3_2.loai_bom","co_mot_trong":["day_cao"]}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.3_2.cong_suat_bom_tang_ap', '3.2', 'cong_trinh', 'Công suất bơm tăng áp', null, 'chon_mot', null, null, null, false, 250, null, null, 'P.thiet_bi_khac:bom_tang_ap', '{"cau_hoi":"KS.3_2.loai_bom","co_mot_trong":["tang_ap"]}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.3_3.loc_nuoc', '3.3', 'cong_trinh', 'Thiết bị lọc nước', null, 'chon_nhieu', null, null, null, false, 260, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.4_1.loai_bep', '4.1', 'cong_trinh', 'Loại bếp', null, 'chon_mot', null, null, null, false, 270, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.4_1.so_vung_nau', '4.1', 'cong_trinh', 'Số vùng nấu bếp từ', null, 'so_nguyen', 1, 6, 'vùng', false, 280, null, null, null, '{"cau_hoi":"KS.4_1.loai_bep","co_mot_trong":["bep_tu","ca_hai"]}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.4_1.cong_suat_bep_tu_kw', '4.1', 'cong_trinh', 'Tổng công suất bếp từ', null, 'so_nguyen', 1, 15, 'kW', false, 290, null, null, 'P.thiet_bi_khac:bep_tu', '{"cau_hoi":"KS.4_1.loai_bep","co_mot_trong":["bep_tu","ca_hai"]}'::jsonb, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.4_2.vi_tri_giat_say', '4.2', 'cong_trinh', 'Vị trí đặt máy giặt, máy sấy', null, 'chon_mot', null, null, null, false, 300, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.4_2.bo_tri_giat_say', '4.2', 'cong_trinh', 'Máy giặt và máy sấy đặt', null, 'chon_mot', null, null, null, false, 310, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.5_1.den_trang_tri', '5.1', 'cong_trinh', 'Đèn trang trí yêu cầu thêm', null, 'chon_nhieu', null, null, null, false, 320, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.5_2.nguon_thang_may', '5.2', 'cong_trinh', 'Nguồn cấp thang máy (nếu có)', null, 'chon_mot', null, null, null, false, 330, null, null, 'P.thiet_bi_khac:thang_may', null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_1.vi_tri_modem', '6.1', 'cong_trinh', 'Phòng đặt Modem nhà mạng tổng', null, 'phong', null, null, null, false, 340, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_1.so_bo_phat_wifi', '6.1', 'cong_trinh', 'Số bộ phát Wi-Fi (toàn nhà)', null, 'so_nguyen', 0, 20, 'bộ', false, 350, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.so_tivi', '6.1', 'phong', 'Số Tivi', 'Số lượng Tivi / Mạng LAN', 'so_nguyen', 0, 6, null, false, 1040, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.so_cong_lan', '6.1', 'phong', 'Số cổng mạng LAN', 'Số lượng Tivi / Mạng LAN', 'so_nguyen', 0, 10, null, false, 1050, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_2.camera', '6.2', 'cong_trinh', 'Số camera quan sát theo vị trí', null, 'so_luong_theo_lua_chon', 0, 20, null, false, 380, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_2.an_ninh', '6.2', 'cong_trinh', 'Thiết bị an ninh, liên lạc', null, 'chon_nhieu', null, null, null, false, 390, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_3.smart_home', '6.3', 'cong_trinh', 'Lắp thiết bị Smart Home', null, 'chon_mot', null, null, null, false, 400, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.6_4.tiep_dia_chong_set', '6.4', 'cong_trinh', 'Hệ thống tiếp địa, chống sét', null, 'chon_nhieu', null, null, null, false, 410, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.7_1.hang_cong_tac', '7.1', 'cong_trinh', 'Hãng công tắc / ổ cắm', null, 'chon_mot', null, null, null, false, 420, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.7_1.hang_cb', '7.1', 'cong_trinh', 'Hãng CB đóng cắt', null, 'chon_mot', null, null, null, false, 430, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.7_1.hang_day', '7.1', 'cong_trinh', 'Hãng dây dẫn', null, 'chon_mot', null, null, null, false, 440, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('KS.7_2.muc_do_ho_so', '7.2', 'cong_trinh', 'Mức độ hồ sơ bản vẽ', null, 'chon_mot', null, null, null, false, 450, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.thiet_bi_khac', null, 'phong', 'Thiết bị công suất lớn khác', 'Thiết bị công suất lớn khác (Bếp từ, Máy giặt, Lò nướng...)', 'so_luong_theo_lua_chon', 0, 10, null, false, 1060, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)'),
  ('P.ghi_chu', null, 'phong', 'Ghi chú vị trí đặt đầu chờ đặc biệt', 'Ghi chú vị trí đặt đầu chờ đặc biệt', 'van_ban', null, null, null, false, 1080, null, null, null, null, 'Cần xác minh', 'Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx)')
on conflict (ma_cau_hoi) do nothing;

-- ---------------------------------------------------------------------
-- 5. lua_chon_khao_sat (cong_suat_w, dien_tich_toi_da_m2: giá trị thử nghiệm)
-- ---------------------------------------------------------------------
insert into lua_chon_khao_sat (ma_cau_hoi, gia_tri, nhan, thu_tu, ma_muc, lop_phu_tai_ma, cong_suat_w, so_pha, dien_tich_toi_da_m2, tu_khoa_phong, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('supply.phases', '1', '1 pha (220V)', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('supply.phases', '3', '3 pha (380V)', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('supply.earthing_system', 'TT', 'TT', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('supply.earthing_system', 'TN-C-S', 'TN-C-S', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('supply.earthing_system', 'TN-S', 'TN-S', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('supply.earthing_system', 'unknown', 'Chưa biết', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_2.ban_ve_noi_that', 'da_chot', 'Đã có và đã chốt phương án', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_2.ban_ve_noi_that', 'chua_chot', 'Đã có nhưng chưa chốt', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_2.ban_ve_noi_that', 'chua_co', 'Chưa có bản vẽ', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.loai_tran', 'be_tong', 'Trần bê tông sơn trực tiếp', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.loai_tran', 'thach_cao_phang', 'Thạch cao phẳng', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.loai_tran', 'thach_cao_giat_cap', 'Thạch cao giật cấp', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.loai_tran', 'thach_cao_chong_am', 'Thạch cao chống ẩm', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.loai_tran', 'ngoai_troi', 'Ngoài trời', 50, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.nguon_du_phong', 'may_phat', 'Máy phát điện', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.nguon_du_phong', 'ups', 'Bộ lưu điện (UPS)', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.nguon_du_phong', 'dien_mat_troi', 'Điện năng lượng mặt trời', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.nguon_du_phong', 'khong', 'Không sử dụng', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'chieu_sang', 'Chiếu sáng', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'o_cam', 'Ổ cắm', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'tu_lanh', 'Tủ lạnh', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'bom_nuoc', 'Bơm nước', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'mang_camera', 'Mạng Internet & camera', 50, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'thang_may', 'Thang máy', 60, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.1_4.tai_uu_tien', 'cua_cuon_cong', 'Cửa cuốn / cổng tự động', 70, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.dieu_hoa_cong_suat', '9000', '9.000 BTU (1 HP)', 10, null, null, 800, null, 15, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.dieu_hoa_cong_suat', '12000', '12.000 BTU (1,5 HP)', 20, null, null, 1100, null, 20, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.dieu_hoa_cong_suat', '18000', '18.000 BTU (2 HP)', 30, null, null, 1700, null, 30, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.dieu_hoa_cong_suat', '24000', '24.000 BTU (2,5 HP)', 40, null, null, 2300, null, 40, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.2_2.loai_dieu_hoa', 'treo_tuong', 'Treo tường cục bộ', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_2.loai_dieu_hoa', 'am_tran_ong_gio', 'Âm trần nối ống gió', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_2.loai_dieu_hoa', 'cassette', 'Cassette', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_2.loai_dieu_hoa', 'multi', 'Hệ thống Multi', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_3.vi_tri_dan_nong', 'ban_cong', 'Ban công', 10, null, null, null, null, null, array['ban công', 'balcony']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_3.vi_tri_dan_nong', 'logia', 'Logia', 20, null, null, null, null, null, array['logia', 'lô gia', 'loggia']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_3.vi_tri_dan_nong', 'san_thuong', 'Sân thượng', 30, null, null, null, null, null, array['sân thượng', 'mái', 'roof', 'terrace']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_3.vi_tri_dan_nong', 'treo_mat_ngoai', 'Treo mặt ngoài', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_4.kieu_quat_hut', 'am_tran', 'Âm trần', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_4.kieu_quat_hut', 'gan_tuong', 'Gắn tường', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_4.dieu_khien_quat_hut', 'chung_cong_tac_den', 'Dùng chung công tắc đèn', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.2_4.dieu_khien_quat_hut', 'bat_tat_rieng', 'Bật tắt riêng', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_1.thiet_bi_nuoc_nong', 'binh_gian_tiep', 'Bình nóng lạnh gián tiếp (từng phòng WC)', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_1.thiet_bi_nuoc_nong', 'truc_tiep', 'Máy nước nóng trực tiếp', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_1.thiet_bi_nuoc_nong', 'nlmt', 'Máy nước nóng năng lượng mặt trời', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_1.thiet_bi_nuoc_nong', 'heat_pump', 'Heat Pump', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.binh_nong_lanh', 'khong', 'Không', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.binh_nong_lanh', 'gian_tiep_15', 'Gián tiếp 15 L', 20, null, 'TẢI-007', 2500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.binh_nong_lanh', 'gian_tiep_20', 'Gián tiếp 20 L', 30, null, 'TẢI-007', 2500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.binh_nong_lanh', 'gian_tiep_30', 'Gián tiếp 30 L', 40, null, 'TẢI-007', 2500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.binh_nong_lanh', 'truc_tiep', 'Trực tiếp', 50, null, 'TẢI-007', 3500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.binh_nong_lanh', 'nlmt', 'Năng lượng mặt trời', 60, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.binh_nong_lanh', 'heat_pump', 'Heat Pump', 70, null, 'TẢI-007', 1500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.loai_bom', 'day_cao', 'Bơm đẩy cao (bể ngầm lên bồn mái)', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_2.loai_bom', 'tang_ap', 'Bơm tăng áp', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_2.loai_bom', 'khong', 'Không dùng', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_2.cong_suat_bom_day_cao', '0.5', '0,5 HP', 10, null, null, 370, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_day_cao', '0.75', '0,75 HP', 20, null, null, 550, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_day_cao', '1', '1 HP', 30, null, null, 750, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_day_cao', '1.5', '1,5 HP', 40, null, null, 1100, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_day_cao', '2', '2 HP', 50, null, null, 1500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_tang_ap', '0.5', '0,5 HP', 10, null, null, 370, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_tang_ap', '0.75', '0,75 HP', 20, null, null, 550, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_tang_ap', '1', '1 HP', 30, null, null, 750, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_tang_ap', '1.5', '1,5 HP', 40, null, null, 1100, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_2.cong_suat_bom_tang_ap', '2', '2 HP', 50, null, null, 1500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('KS.3_3.loc_nuoc', 'loc_tong', 'Lọc tổng đầu nguồn', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_3.loc_nuoc', 'loc_uong_bep', 'Máy lọc nước uống tại bếp', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_3.loc_nuoc', 'loc_uong_tang', 'Máy lọc nước uống tại tầng', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.3_3.loc_nuoc', 'khong', 'Không lắp', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_1.loai_bep', 'bep_tu', 'Bếp từ', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_1.loai_bep', 'bep_gas', 'Bếp gas', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_1.loai_bep', 'ca_hai', 'Cả bếp từ và bếp gas', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_2.vi_tri_giat_say', 'san_thuong', 'Sân thượng', 10, null, null, null, null, null, array['sân thượng', 'mái', 'roof', 'terrace']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_2.vi_tri_giat_say', 'ban_cong', 'Ban công', 20, null, null, null, null, null, array['ban công', 'logia', 'lô gia', 'balcony']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_2.vi_tri_giat_say', 'phong_giat', 'Phòng giặt riêng', 30, null, null, null, null, null, array['giặt', 'phòng giặt', 'laundry']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_2.bo_tri_giat_say', 'dat_canh', 'Dùng chung khu, đặt cạnh nhau', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.4_2.bo_tri_giat_say', 'xep_chong', 'Xếp chồng lên nhau', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_chum', 'Đèn chùm', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_tha_ban_an', 'Đèn thả bàn ăn', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_roi_tranh', 'Đèn rọi tranh', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_hat_tu', 'Đèn hắt tủ', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_cau_thang_cam_ung', 'Đèn cầu thang cảm ứng', 50, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_1.den_trang_tri', 'den_san_vuon_cong', 'Đèn sân vườn / cổng', 60, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_2.nguon_thang_may', '1', '1 pha', 10, null, null, null, 1, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.5_2.nguon_thang_may', '3', '3 pha', 20, null, null, null, 3, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.camera', 'cong', 'Cổng', 10, null, null, null, null, null, array['cổng', 'gara', 'garage', 'sân trước', 'để xe']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.camera', 'san', 'Sân', 20, null, null, null, null, null, array['sân', 'sân vườn', 'yard']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.camera', 'hanh_lang', 'Hành lang', 30, null, null, null, null, null, array['hành lang', 'sảnh', 'corridor', 'hall']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.camera', 'san_thuong', 'Sân thượng', 40, null, null, null, null, null, array['sân thượng', 'mái', 'roof', 'terrace']::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.an_ninh', 'chuong_cua_co_hinh', 'Chuông cửa có hình (Doorphone)', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.an_ninh', 'khoa_van_tay', 'Khóa cửa vân tay', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.an_ninh', 'bao_trom', 'Báo trộm', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_2.an_ninh', 'bao_chay', 'Báo cháy', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_3.smart_home', 'co', 'Có', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_3.smart_home', 'khong', 'Không', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_3.smart_home', 'chua_quyet_dinh', 'Chưa quyết định', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_4.tiep_dia_chong_set', 'tiep_dia', 'Hệ thống tiếp địa an toàn', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_4.tiep_dia_chong_set', 'kim_thu_set', 'Kim thu sét trên mái', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.6_4.tiep_dia_chong_set', 'khong', 'Không làm', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cong_tac', 'panasonic', 'Panasonic', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cong_tac', 'schneider', 'Schneider', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cong_tac', 'sino', 'Sino', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cong_tac', 'khac', 'Hãng khác / chưa chọn', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cb', 'schneider', 'Schneider', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cb', 'ls', 'LS', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cb', 'panasonic', 'Panasonic', 30, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_cb', 'khac', 'Hãng khác / chưa chọn', 40, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_day', 'cadivi', 'Cadivi', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_1.hang_day', 'khac', 'Hãng khác / chưa chọn', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_2.muc_do_ho_so', 'mat_bang', 'Chỉ mặt bằng bố trí thiết bị', 10, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('KS.7_2.muc_do_ho_so', 'day_du', 'Đầy đủ: sơ đồ nguyên lý tủ điện, chi tiết lắp đặt và bảng bóc tách khối lượng', 20, null, null, null, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát'),
  ('P.thiet_bi_khac', 'bep_tu', 'Bếp từ', 10, '4.1', 'TẢI-008', 4000, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'lo_nuong', 'Lò nướng', 20, '4.1', 'TẢI-009', 2500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'lo_vi_song', 'Lò vi sóng', 30, '4.1', 'TẢI-004', 1000, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'may_hut_mui', 'Máy hút mùi', 40, '4.1', 'TẢI-013', 200, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'may_rua_bat', 'Máy rửa bát', 50, '4.1', 'TẢI-022', 1800, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'tu_lanh', 'Tủ lạnh', 60, '4.1', 'TẢI-014', 300, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'may_giat', 'Máy giặt', 70, '4.2', 'TẢI-010', 2000, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'may_say', 'Máy sấy', 80, '4.2', 'TẢI-011', 2500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'quat_hut', 'Quạt hút mùi / thông gió', 90, '2.4', 'TẢI-017', 40, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'bon_cau_thong_minh', 'Bồn cầu thông minh', 100, '4.3', 'TẢI-024', 1200, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'den_suoi', 'Đèn sưởi nhà tắm', 110, '4.3', 'TẢI-025', 1100, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'guong_led', 'Gương đèn LED cảm ứng', 120, '4.3', 'TẢI-026', 50, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'may_loc_nuoc', 'Máy lọc nước', 130, '3.3', 'TẢI-023', 100, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'bom_day_cao', 'Bơm đẩy cao', 140, '3.2', 'TẢI-012', 750, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'bom_tang_ap', 'Bơm tăng áp', 150, '3.2', 'TẢI-012', 370, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'cua_cuon', 'Cửa cuốn', 160, '5.2', 'TẢI-027', 400, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'cong_tu_dong', 'Cổng tự động', 170, '5.2', 'TẢI-028', 300, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'thang_may', 'Thang máy gia đình', 180, '5.2', 'TẢI-019', 3700, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'rem_tu_dong', 'Rèm tự động', 190, '5.2', 'TẢI-029', 100, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'sac_xe_may_dien', 'Ổ cắm sạc xe máy điện', 200, '5.3', 'TẢI-020', 1500, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm'),
  ('P.thiet_bi_khac', 'sac_o_to_dien', 'Bộ sạc ô tô điện', 210, '5.3', 'TẢI-020', 7400, null, null, '{}'::text[], 'Cần xác minh', 'Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm')
on conflict (ma_cau_hoi, gia_tri) do nothing;

-- ---------------------------------------------------------------------
-- 6. quy_tac_dien_san (thứ tự áp dụng = thu_tu; quy tắc sau ghi đè kiểu 'chon')
-- ---------------------------------------------------------------------
insert into quy_tac_dien_san (ma_quy_tac, ten_quy_tac, doi_tuong, lop_ifc, nhom_tu_khoa, tu_khoa_loai_tru, ma_cau_hoi, cach_dien, gia_tri, muc_do, thu_tu, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh) values
  ('ĐS-001', 'tên dự án IFC', 'mo_hinh', '{}'::text[], '[]'::jsonb, '{}'::text[], 'TT.ten_cong_trinh', 'ten_du_an', null, 'goi_y', 10, 'Lấy từ tên IfcProject; cần xác nhận tên công trình', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-002', 'số tầng có phòng', 'mo_hinh', '{}'::text[], '[]'::jsonb, '{}'::text[], 'TT.so_tang', 'so_tang', null, 'goi_y', 20, 'Đếm tầng IFC có ít nhất một phòng (IfcSpace)', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-003', 'tổng diện tích phòng', 'mo_hinh', '{}'::text[], '[]'::jsonb, '{}'::text[], 'TT.dien_tich_san_m2', 'tong_dien_tich', null, 'goi_y', 30, 'Tổng diện tích các phòng IFC (làm tròn m²)', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-010', 'mô hình có nội thất', 'phan_tu', array['IfcFurniture', 'IfcFurnishingElement', 'IfcSystemFurnitureElement']::text[], '[]'::jsonb, '{}'::text[], 'KS.1_2.ban_ve_noi_that', 'chon', 'chua_chot', 'goi_y', 40, 'Mô hình IFC đã có đồ nội thất; cần xác nhận đã chốt phương án chưa', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-011', 'phòng có trần IFC', 'phan_tu', array['IfcCovering']::text[], '[["ceiling","trần"]]'::jsonb, '{}'::text[], 'P.loai_tran', 'chon', 'thach_cao_phang', 'goi_y', 50, 'Phòng có tấm trần (IfcCovering) trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-012', 'phòng ướt: trần chống ẩm', 'phong', '{}'::text[], '[["wc","vệ sinh","toilet","nhà tắm","phòng tắm","bathroom"]]'::jsonb, '{}'::text[], 'P.loai_tran', 'chon', 'thach_cao_chong_am', 'goi_y', 60, 'Phòng vệ sinh thường dùng thạch cao chống ẩm', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-013', 'không gian ngoài trời', 'phong', '{}'::text[], '[["ban công","sân thượng","logia","lô gia","terrace","balcony"]]'::jsonb, '{}'::text[], 'P.loai_tran', 'chon', 'ngoai_troi', 'goi_y', 70, 'Ban công / sân thượng là không gian ngoài trời', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-014', 'pin mặt trời', 'phan_tu', '{}'::text[], '[["pin mặt trời","tấm pin năng lượng","solar panel","photovoltaic"]]'::jsonb, '{}'::text[], 'KS.1_4.nguon_du_phong', 'them', 'dien_mat_troi', 'ifc', 80, 'Thấy tấm pin mặt trời trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-015', 'máy phát điện', 'phan_tu', '{}'::text[], '[["máy phát điện","generator"]]'::jsonb, '{}'::text[], 'KS.1_4.nguon_du_phong', 'them', 'may_phat', 'ifc', 90, 'Thấy máy phát điện trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-020', 'đếm điều hòa theo phòng', 'phan_tu', '{}'::text[], '[["điều hòa","điều hoà","dàn lạnh","máy lạnh","air conditioner","air conditioning"]]'::jsonb, array['dàn nóng', 'cục nóng', 'outdoor unit']::text[], 'P.dieu_hoa_so_luong', 'dem', null, 'ifc', 100, 'Đếm dàn lạnh điều hòa trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-021', 'công suất điều hòa theo diện tích', 'phan_tu', '{}'::text[], '[["điều hòa","điều hoà","dàn lạnh","máy lạnh","air conditioner","air conditioning"]]'::jsonb, array['dàn nóng', 'cục nóng', 'outdoor unit']::text[], 'P.dieu_hoa_cong_suat', 'theo_dien_tich', null, 'goi_y', 110, 'Gợi ý công suất theo diện tích phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-022', 'điều hòa cassette', 'phan_tu', '{}'::text[], '[["cassette"]]'::jsonb, '{}'::text[], 'KS.2_2.loai_dieu_hoa', 'them', 'cassette', 'ifc', 120, 'Thấy điều hòa cassette trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-023', 'điều hòa treo tường', 'phan_tu', '{}'::text[], '[["điều hòa treo tường","điều hoà treo tường","wall mounted","wall-mounted"]]'::jsonb, '{}'::text[], 'KS.2_2.loai_dieu_hoa', 'them', 'treo_tuong', 'ifc', 130, 'Thấy điều hòa treo tường trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-024', 'điều hòa nối ống gió', 'phan_tu', '{}'::text[], '[["điều hòa ống gió","điều hoà ống gió","điều hòa âm trần nối ống gió","ducted"]]'::jsonb, '{}'::text[], 'KS.2_2.loai_dieu_hoa', 'them', 'am_tran_ong_gio', 'ifc', 140, 'Thấy điều hòa nối ống gió trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-025', 'vị trí dàn nóng', 'phan_tu', '{}'::text[], '[["dàn nóng","cục nóng","outdoor unit"]]'::jsonb, '{}'::text[], 'KS.2_3.vi_tri_dan_nong', 'theo_phong', null, 'ifc', 150, 'Vị trí theo phòng chứa dàn nóng trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-030', 'phòng vệ sinh/kho: quạt hút', 'phong', '{}'::text[], '[["wc","vệ sinh","toilet","nhà tắm","phòng tắm","bathroom","kho"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'quat_hut', 'goi_y', 160, 'Phòng vệ sinh, kho thường cần quạt hút', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-031', 'quạt hút trong IFC', 'phan_tu', '{}'::text[], '[["quạt hút","quạt thông gió","exhaust fan"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'quat_hut', 'ifc', 170, 'Thấy quạt hút trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-040', 'máy nước nóng NLMT', 'phan_tu', '{}'::text[], '[["thái dương năng","nước nóng năng lượng mặt trời","solar water heater"]]'::jsonb, '{}'::text[], 'KS.3_1.thiet_bi_nuoc_nong', 'them', 'nlmt', 'ifc', 180, 'Thấy máy nước nóng năng lượng mặt trời trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-041', 'máy NLMT trong phòng', 'phan_tu', '{}'::text[], '[["thái dương năng","nước nóng năng lượng mặt trời","solar water heater"]]'::jsonb, '{}'::text[], 'P.binh_nong_lanh', 'chon', 'nlmt', 'ifc', 190, 'Thấy máy nước nóng năng lượng mặt trời trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-042', 'có sen/bồn tắm: bình gián tiếp', 'phan_tu', '{}'::text[], '[["sen tắm","vòi sen","bồn tắm","shower","bathtub"]]'::jsonb, '{}'::text[], 'KS.3_1.thiet_bi_nuoc_nong', 'them', 'binh_gian_tiep', 'goi_y', 200, 'Có sen tắm / bồn tắm nên cần nước nóng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-043', 'phòng có sen/bồn tắm', 'phan_tu', '{}'::text[], '[["sen tắm","vòi sen","bồn tắm","shower","bathtub"]]'::jsonb, '{}'::text[], 'P.binh_nong_lanh', 'chon', 'gian_tiep_30', 'goi_y', 210, 'Phòng có sen tắm / bồn tắm; dung tích cần xác nhận', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-044', 'bình nóng lạnh trong IFC', 'phan_tu', '{}'::text[], '[["bình nóng lạnh","bình nước nóng","storage water heater"]]'::jsonb, '{}'::text[], 'KS.3_1.thiet_bi_nuoc_nong', 'them', 'binh_gian_tiep', 'ifc', 220, 'Thấy bình nóng lạnh trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-045', 'phòng có bình nóng lạnh', 'phan_tu', '{}'::text[], '[["bình nóng lạnh","bình nước nóng","storage water heater"]]'::jsonb, '{}'::text[], 'P.binh_nong_lanh', 'chon', 'gian_tiep_30', 'goi_y', 230, 'Thấy bình nóng lạnh trong phòng; dung tích cần xác nhận', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-046', 'máy nước nóng trực tiếp', 'phan_tu', '{}'::text[], '[["máy nước nóng trực tiếp","instant water heater"]]'::jsonb, '{}'::text[], 'KS.3_1.thiet_bi_nuoc_nong', 'them', 'truc_tiep', 'ifc', 240, 'Thấy máy nước nóng trực tiếp trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-047', 'heat pump', 'phan_tu', '{}'::text[], '[["heat pump","bơm nhiệt"]]'::jsonb, '{}'::text[], 'KS.3_1.thiet_bi_nuoc_nong', 'them', 'heat_pump', 'ifc', 250, 'Thấy Heat Pump trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-050', 'bể nước + téc mái: bơm đẩy cao', 'ca_hai', '{}'::text[], '[["téc nước","bồn nước","bồn inox","bồn mái","water tank"],["bể ngầm","bể nước","bể","underground tank","cistern"]]'::jsonb, array['bể phốt', 'bể tự hoại', 'septic', 'bể bơi']::text[], 'KS.3_2.loai_bom', 'them', 'day_cao', 'ifc', 260, 'Thấy bể nước dưới và téc / bồn nước trên mái', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-051', 'bể nước: vị trí bơm đẩy cao', 'ca_hai', '{}'::text[], '[["bể ngầm","bể nước","bể","underground tank","cistern"]]'::jsonb, array['bể phốt', 'bể tự hoại', 'septic', 'bể bơi']::text[], 'P.thiet_bi_khac', 'dem', 'bom_day_cao', 'goi_y', 270, 'Bơm đẩy cao đặt gần bể nước; vị trí cần xác nhận', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-052', 'bơm tăng áp', 'phan_tu', '{}'::text[], '[["bơm tăng áp","booster pump"]]'::jsonb, '{}'::text[], 'KS.3_2.loai_bom', 'them', 'tang_ap', 'ifc', 280, 'Thấy bơm tăng áp trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-053', 'bơm tăng áp trong phòng', 'phan_tu', '{}'::text[], '[["bơm tăng áp","booster pump"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'bom_tang_ap', 'ifc', 290, 'Thấy bơm tăng áp trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-060', 'chậu rửa bếp: máy lọc nước', 'phan_tu', '{}'::text[], '[["chậu rửa bát","chậu rửa bếp","bồn rửa bát","kitchen sink"]]'::jsonb, '{}'::text[], 'KS.3_3.loc_nuoc', 'them', 'loc_uong_bep', 'goi_y', 300, 'Có chậu rửa bếp; thường lắp máy lọc nước dưới chậu', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-061', 'chậu rửa bếp: ổ máy lọc', 'phan_tu', '{}'::text[], '[["chậu rửa bát","chậu rửa bếp","bồn rửa bát","kitchen sink"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'may_loc_nuoc', 'goi_y', 310, 'Ổ cắm máy lọc nước dưới chậu rửa bếp', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-062', 'máy lọc nước trong IFC', 'phan_tu', '{}'::text[], '[["máy lọc nước","water purifier"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'may_loc_nuoc', 'ifc', 320, 'Thấy máy lọc nước trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-070', 'bếp gas', 'phan_tu', '{}'::text[], '[["bếp gas","bếp ga","gas stove","gas cooktop","gas hob"]]'::jsonb, '{}'::text[], 'KS.4_1.loai_bep', 'chon', 'bep_gas', 'ifc', 330, 'Thấy bếp gas trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-071', 'bếp từ', 'phan_tu', '{}'::text[], '[["bếp từ","bếp điện từ","bếp hồng ngoại","induction"]]'::jsonb, '{}'::text[], 'KS.4_1.loai_bep', 'chon', 'bep_tu', 'ifc', 340, 'Thấy bếp từ trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-072', 'cả bếp gas và bếp từ', 'phan_tu', '{}'::text[], '[["bếp gas","bếp ga","gas stove","gas cooktop","gas hob"],["bếp từ","bếp điện từ","bếp hồng ngoại","induction"]]'::jsonb, '{}'::text[], 'KS.4_1.loai_bep', 'chon', 'ca_hai', 'ifc', 350, 'Thấy cả bếp gas và bếp từ trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-073', 'bếp từ trong phòng', 'phan_tu', '{}'::text[], '[["bếp từ","bếp điện từ","bếp hồng ngoại","induction"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'bep_tu', 'ifc', 360, 'Thấy bếp từ trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-074', 'lò nướng', 'phan_tu', '{}'::text[], '[["lò nướng","oven"]]'::jsonb, array['vi sóng', 'microwave']::text[], 'P.thiet_bi_khac', 'dem', 'lo_nuong', 'ifc', 370, 'Thấy lò nướng trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-075', 'lò vi sóng', 'phan_tu', '{}'::text[], '[["lò vi sóng","microwave"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'lo_vi_song', 'ifc', 380, 'Thấy lò vi sóng trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-076', 'máy hút mùi bếp', 'phan_tu', '{}'::text[], '[["máy hút mùi","hút mùi","range hood","cooker hood"]]'::jsonb, array['quạt']::text[], 'P.thiet_bi_khac', 'dem', 'may_hut_mui', 'ifc', 390, 'Thấy máy hút mùi trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-077', 'máy rửa bát', 'phan_tu', '{}'::text[], '[["máy rửa bát","máy rửa chén","dishwasher"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'may_rua_bat', 'ifc', 400, 'Thấy máy rửa bát trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-078', 'tủ lạnh', 'phan_tu', '{}'::text[], '[["tủ lạnh","tulanh","fridge","refrigerator"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'tu_lanh', 'ifc', 410, 'Thấy tủ lạnh trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-080', 'máy giặt', 'phan_tu', '{}'::text[], '[["máy giặt","washing machine","washer"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'may_giat', 'ifc', 420, 'Thấy máy giặt trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-081', 'vị trí khu giặt', 'phan_tu', '{}'::text[], '[["máy giặt","washing machine","washer"]]'::jsonb, '{}'::text[], 'KS.4_2.vi_tri_giat_say', 'theo_phong', null, 'ifc', 430, 'Vị trí theo phòng chứa máy giặt trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-082', 'máy sấy', 'phan_tu', '{}'::text[], '[["máy sấy","dryer"]]'::jsonb, array['tóc', 'hair']::text[], 'P.thiet_bi_khac', 'dem', 'may_say', 'ifc', 440, 'Thấy máy sấy quần áo trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-090', 'bồn cầu thông minh', 'phan_tu', '{}'::text[], '[["bồn cầu thông minh","nắp rửa điện tử","smart toilet","washlet"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'bon_cau_thong_minh', 'ifc', 450, 'Thấy bồn cầu thông minh trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-091', 'đèn sưởi nhà tắm', 'phan_tu', '{}'::text[], '[["đèn sưởi","bathroom heater"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'den_suoi', 'ifc', 460, 'Thấy đèn sưởi trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-092', 'gương đèn LED', 'phan_tu', '{}'::text[], '[["gương đèn led","gương led","gương đèn","led mirror"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'guong_led', 'ifc', 470, 'Thấy gương đèn LED trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-100', 'đèn chùm', 'phan_tu', '{}'::text[], '[["đèn chùm","chandelier"]]'::jsonb, '{}'::text[], 'KS.5_1.den_trang_tri', 'them', 'den_chum', 'ifc', 480, 'Thấy đèn chùm trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-101', 'bàn ăn: đèn thả', 'phan_tu', '{}'::text[], '[["bàn ăn","dining table"]]'::jsonb, '{}'::text[], 'KS.5_1.den_trang_tri', 'them', 'den_tha_ban_an', 'goi_y', 490, 'Có bàn ăn; thường lắp đèn thả bàn ăn', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-102', 'cầu thang: đèn cảm ứng', 'phan_tu', array['IfcStair', 'IfcStairFlight']::text[], '[]'::jsonb, '{}'::text[], 'KS.5_1.den_trang_tri', 'them', 'den_cau_thang_cam_ung', 'goi_y', 500, 'Có cầu thang trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-103', 'sân vườn / sân trước', 'phong', '{}'::text[], '[["sân vườn","sân trước","garden","yard"]]'::jsonb, '{}'::text[], 'KS.5_1.den_trang_tri', 'them', 'den_san_vuon_cong', 'goi_y', 510, 'Có sân vườn / sân trước', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-110', 'cửa cuốn', 'phan_tu', '{}'::text[], '[["cửa cuốn","rolling door","roller shutter"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'cua_cuon', 'ifc', 520, 'Thấy cửa cuốn trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-111', 'cổng tự động', 'phan_tu', '{}'::text[], '[["cổng tự động","cổng điện","automatic gate"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'cong_tu_dong', 'ifc', 530, 'Thấy cổng tự động', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-112', 'thang máy (tên)', 'ca_hai', '{}'::text[], '[["thang máy","elevator","lift"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'thang_may', 'ifc', 540, 'Thấy thang máy trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-113', 'thang máy (lớp IFC)', 'phan_tu', array['IfcTransportElement']::text[], '[]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'thang_may', 'ifc', 550, 'Thấy IfcTransportElement trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-114', 'rèm tự động', 'phan_tu', '{}'::text[], '[["rèm tự động","rèm điện","motorized curtain","motorised curtain"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'rem_tu_dong', 'ifc', 560, 'Thấy rèm tự động trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-120', 'sạc ô tô điện', 'phan_tu', '{}'::text[], '[["sạc ô tô","trạm sạc","ev charger","wallbox"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'sac_o_to_dien', 'ifc', 570, 'Thấy bộ sạc ô tô điện', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-121', 'sạc xe máy điện', 'phan_tu', '{}'::text[], '[["sạc xe máy"]]'::jsonb, '{}'::text[], 'P.thiet_bi_khac', 'dem', 'sac_xe_may_dien', 'ifc', 580, 'Thấy ổ sạc xe máy điện', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-130', 'vị trí modem', 'phan_tu', '{}'::text[], '[["modem","tủ mạng","tủ rack","network cabinet"]]'::jsonb, '{}'::text[], 'KS.6_1.vi_tri_modem', 'phong_chua', null, 'ifc', 590, 'Phòng chứa modem / tủ mạng trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-131', 'tivi / kệ tivi', 'phan_tu', '{}'::text[], '[["tivi","ti vi","tv","television"]]'::jsonb, '{}'::text[], 'P.so_tivi', 'dem', null, 'ifc', 600, 'Thấy tivi / kệ tivi trong phòng', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-132', 'bộ phát wifi', 'phan_tu', '{}'::text[], '[["bộ phát wifi","wifi","access point"]]'::jsonb, '{}'::text[], 'KS.6_1.so_bo_phat_wifi', 'dem', null, 'ifc', 610, 'Đếm bộ phát Wi-Fi trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-140', 'camera', 'phan_tu', '{}'::text[], '[["camera","cctv"]]'::jsonb, '{}'::text[], 'KS.6_2.camera', 'theo_phong', null, 'ifc', 620, 'Đếm camera theo phòng chứa', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-141', 'chuông cửa có hình', 'phan_tu', '{}'::text[], '[["chuông cửa","doorphone","video intercom"]]'::jsonb, '{}'::text[], 'KS.6_2.an_ninh', 'them', 'chuong_cua_co_hinh', 'ifc', 630, 'Thấy chuông cửa có hình', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-142', 'báo cháy', 'phan_tu', '{}'::text[], '[["đầu báo cháy","báo khói","smoke detector","fire alarm"]]'::jsonb, '{}'::text[], 'KS.6_2.an_ninh', 'them', 'bao_chay', 'ifc', 640, 'Thấy đầu báo cháy', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-150', 'tiếp địa', 'phan_tu', '{}'::text[], '[["tiếp địa","cọc tiếp địa","nối đất","grounding","earthing"]]'::jsonb, '{}'::text[], 'KS.6_4.tiep_dia_chong_set', 'them', 'tiep_dia', 'ifc', 650, 'Thấy hệ tiếp địa trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp'),
  ('ĐS-151', 'kim thu sét', 'phan_tu', '{}'::text[], '[["kim thu sét","thu sét","chống sét","lightning"]]'::jsonb, '{}'::text[], 'KS.6_4.tiep_dia_chong_set', 'them', 'kim_thu_set', 'ifc', 660, 'Thấy kim thu sét trong IFC', 'Cần xác minh', 'Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp')
on conflict (ma_quy_tac) do nothing;
