-- =====================================================================
-- Playbook: dữ liệu giả định để chạy thử full pipeline (Phase 2–3) — quyết định người dùng 2026-12-03
--
-- Người dùng cho phép Agent giả định số liệu (bản test, chưa yêu cầu chính xác), mở rộng U1
-- (sprint-contract.md §3a) cho các bảng Phase 2/3 còn trống, catalog cấu trúc lại còn ô NULL và
-- 3 hệ số đồng thời trước đây để "kỹ sư nhập".
--
-- Quy ước (như 20261202000001_playbook_target_data.sql):
--   * Mọi dòng thêm/sửa ở đây: tinh_trang_kiem_chung = 'Cần xác minh',
--     ghi_chu_gia_dinh = 'Giả định MVP: ...'. Engine chạy được nhưng phát PLAYBOOK_UNVERIFIED.
--   * Chỉ điền ô đang NULL (coalesce); không ghi đè giá trị đã có.
--   * Insert dùng `on conflict do nothing` → chạy lại không đổi dữ liệu.
--   * Danh sách đầy đủ: docs/playbook-assumptions.md. KỸ SƯ PHẢI RÀ trước khi dùng kết quả thật.
-- Số liệu tham khảo IEC 60364-5-52 (bảng B.52.x), IEC 60228, IEC 60898-1/61008/61009/60947-2,
-- làm tròn; KHÔNG phải số liệu nhà sản xuất.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. tham_so_thiet_ke: hệ số đồng thời + điện trở nối đất RA mặc định
-- ---------------------------------------------------------------------
insert into tham_so_thiet_ke (
  ma_tham_so, nhom, gia_tri_so, gia_tri_text, don_vi, mo_ta, tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('HE_SO_DONG_THOI_TU_TANG', 'phan_mach', 0.8, null, null,
   'Hệ số đồng thời áp cho tổng phụ tải tủ tầng/tủ phụ', 'Cần xác minh',
   'Giả định MVP: giá trị thử nghiệm (nhà phố, 4–10 mạch/tủ); kỹ sư nhập số thật'),
  ('HE_SO_DONG_THOI_TU_TONG', 'phan_mach', 0.7, null, null,
   'Hệ số đồng thời áp cho tổng phụ tải tủ tổng', 'Cần xác minh',
   'Giả định MVP: giá trị thử nghiệm (nhiều tủ tầng); kỹ sư nhập số thật'),
  ('HE_SO_DONG_THOI_NHOM_RCD', 'phan_mach', 0.7, null, null,
   'Hệ số đồng thời khi chọn In của RCCB dùng chung cho nhóm mạch', 'Cần xác minh',
   'Giả định MVP: giá trị thử nghiệm; kỹ sư nhập số thật'),
  ('DIEN_TRO_NOI_DAT_RA_OHM', 'ngan_mach', 30, null, 'Ω',
   'Điện trở nối đất RA mặc định của hệ TT khi nguồn cấp không ghi', 'Cần xác minh',
   'Giả định MVP: RA điển hình cọc nối đất nhà phố (≤ 30 Ω)')
on conflict (ma_tham_so) do nothing;

-- ---------------------------------------------------------------------
-- 2. lop_phu_tai.he_so_nhu_cau (TẢI-021 nguồn phát: giữ NULL)
-- ---------------------------------------------------------------------
update lop_phu_tai l
set he_so_nhu_cau = coalesce(l.he_so_nhu_cau, v.ks),
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = coalesce(l.ghi_chu_gia_dinh, 'Giả định MVP:')
      || ' | he_so_nhu_cau ' || v.ks || ' (giá trị thử nghiệm)'
from (values
  ('TẢI-001', 1.0), ('TẢI-002', 0.5), ('TẢI-003', 0.5), ('TẢI-004', 0.6), ('TẢI-005', 0.5),
  ('TẢI-006', 0.8), ('TẢI-007', 0.7), ('TẢI-008', 0.7), ('TẢI-009', 0.5), ('TẢI-010', 0.5),
  ('TẢI-011', 0.5), ('TẢI-012', 0.7), ('TẢI-013', 0.5), ('TẢI-014', 1.0), ('TẢI-015', 1.0),
  ('TẢI-016', 1.0), ('TẢI-017', 0.8), ('TẢI-018', 0.8), ('TẢI-019', 0.5), ('TẢI-020', 1.0)
) as v(ma, ks)
where l.ma_lop_phu_tai = v.ma and l.he_so_nhu_cau is null;

-- ---------------------------------------------------------------------
-- 3. quy_tac_phan_mach (khớp lop_dau_cuoi.nhom_mach)
-- ---------------------------------------------------------------------
insert into quy_tac_phan_mach (
  nhom_mach, loai_mach, mach_rieng, so_diem_toi_da, cong_suat_toi_da_w, he_so_nhu_cau,
  he_so_cong_suat_mac_dinh, tiet_dien_pha_toi_thieu_mm2, in_toi_thieu_a, duong_cong_mac_dinh,
  duong_cong_cho_phep, gioi_han_sut_ap_pct, cho_phep_tron_nhom, tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('Chiếu sáng', 'lighting', false, 12, 1500, 1.0, 0.9, 1.5, null, 'C', array['B','C'], null,
   array['Điều khiển'], 'Cần xác minh', 'Giả định MVP: mạch đèn ≤ 12 điểm/1,5 kW, dây 1,5 mm²'),
  ('Điều khiển', 'lighting', false, 12, 1500, 1.0, 0.9, 1.5, null, 'C', array['B','C'], null,
   array['Chiếu sáng'], 'Cần xác minh', 'Giả định MVP: công tắc đi chung mạch đèn'),
  ('Ổ cắm chung', 'socket', false, 8, 3500, 0.6, 0.9, 2.5, 16, 'C', array['B','C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: mạch ổ cắm ≤ 8 ổ, CB ≥ 16 A, dây 2,5 mm²'),
  ('Ổ cắm bếp', 'socket', false, 6, 3500, 0.6, 0.9, 2.5, 16, 'C', array['B','C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: ổ cắm bếp ≤ 6 ổ, CB ≥ 16 A, dây 2,5 mm²'),
  ('Điều hòa', 'dedicated', true, null, null, 1.0, 0.85, 2.5, null, 'C', array['C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: mỗi máy lạnh một mạch, dây ≥ 2,5 mm²'),
  ('Nước nóng', 'dedicated', true, null, null, 1.0, 1.0, 2.5, null, 'C', array['B','C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: mỗi bình nóng lạnh một mạch, dây ≥ 2,5 mm²'),
  ('Bếp điện', 'dedicated', true, null, null, 1.0, 0.95, 4, null, 'C', array['B','C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: bếp từ một mạch riêng, dây ≥ 4 mm²'),
  ('Máy bơm', 'dedicated', true, null, null, 1.0, 0.8, 2.5, null, 'C', array['C','D'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: động cơ bơm một mạch riêng, đường cong C'),
  ('Giặt sấy', 'dedicated', true, null, null, 1.0, 0.9, 2.5, null, 'C', array['C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: máy giặt/sấy mỗi máy một mạch'),
  ('Nguồn phụ trợ', 'socket', false, 6, 1000, 1.0, 0.9, 1.5, null, 'C', array['B','C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: nguồn mạng/camera ≤ 6 điểm, công suất nhỏ'),
  ('Sạc xe', 'dedicated', true, null, null, 1.0, 0.95, 6, null, 'C', array['C'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: sạc xe một mạch riêng, dây ≥ 6 mm²'),
  ('Thang máy', 'dedicated', true, null, null, 1.0, 0.8, 4, null, 'C', array['C','D'], null,
   array[]::text[], 'Cần xác minh', 'Giả định MVP: thang máy gia đình một mạch riêng, dây ≥ 4 mm²')
on conflict (nhom_mach) do nothing;

-- ---------------------------------------------------------------------
-- 4. quy_tac_bao_ve_dong_ro (ưu tiên cao thắng)
-- ---------------------------------------------------------------------
insert into quy_tac_bao_ve_dong_ro (
  ma_quy_tac, nhom_mach, loai_khong_gian, muc_yeu_cau, idn_ma, loai_rcd, cach_thuc_hien, uu_tien,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('RCD-MAC-DINH', null, null, 'khuyen_nghi', 30, 'A', 'shared_rccb', 0,
   'Cần xác minh', 'Giả định MVP: mặc định khuyến nghị RCCB 30 mA dùng chung'),
  ('RCD-CHIEU-SANG', 'Chiếu sáng', null, 'khong', null, null, 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: mạch đèn trong phòng khô không bắt buộc RCD'),
  ('RCD-DIEU-KHIEN', 'Điều khiển', null, 'khong', null, null, 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: như mạch đèn'),
  ('RCD-O-CAM', 'Ổ cắm chung', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: ổ cắm ≤ 32 A bảo vệ RCD 30 mA (TCVN 7447-4-41 411.3.3)'),
  ('RCD-O-CAM-BEP', 'Ổ cắm bếp', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: như ổ cắm chung'),
  ('RCD-NGUON-PHU', 'Nguồn phụ trợ', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: như ổ cắm chung'),
  ('RCD-GIAT-SAY', 'Giặt sấy', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: thiết bị khu ướt'),
  ('RCD-MAY-BOM', 'Máy bơm', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: thiết bị tiếp xúc nước'),
  ('RCD-SAC-XE', 'Sạc xe', null, 'bat_buoc', 30, 'A', 'shared_rccb', 10,
   'Cần xác minh', 'Giả định MVP: sạc xe dùng RCCB 30 mA loại A (thực tế cần loại B/F hoặc RDC-DD)'),
  ('RCD-NUOC-NONG', 'Nước nóng', null, 'bat_buoc', 30, 'A', 'per_circuit_rcbo', 20,
   'Cần xác minh', 'Giả định MVP: bình nóng lạnh dùng RCBO riêng'),
  ('RCD-WC', null, 'Nhà vệ sinh', 'bat_buoc', 30, 'A', 'per_circuit_rcbo', 30,
   'Cần xác minh', 'Giả định MVP: mọi mạch trong nhà vệ sinh có RCD 30 mA (TCVN 7447-7-701)'),
  ('RCD-KHU-GIAT', null, 'Khu giặt', 'bat_buoc', 30, 'A', 'shared_rccb', 25,
   'Cần xác minh', 'Giả định MVP: khu ướt'),
  ('RCD-SAN-THUONG', null, 'Sân thượng', 'bat_buoc', 30, 'A', 'shared_rccb', 25,
   'Cần xác minh', 'Giả định MVP: ngoài trời')
on conflict (ma_quy_tac) do nothing;

-- ---------------------------------------------------------------------
-- 5. quy_tac_vi_tri_tu (loại không gian theo quy_tac_phong + hộp kỹ thuật)
-- ---------------------------------------------------------------------
insert into quy_tac_vi_tri_tu (
  ma_quy_tac, vai_tro_tu, loai_khong_gian, cho_phep, diem_phat, khoang_cach_toi_thieu_cua_m, ghi_chu,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('VTT-WC', 'all', 'Nhà vệ sinh', false, 0, null, 'Khu ướt', 'Cần xác minh',
   'Giả định MVP: không đặt tủ trong nhà vệ sinh'),
  ('VTT-GIENG-TROI', 'all', 'Giếng trời', false, 0, null, 'Không có tường kín, mưa hắt', 'Cần xác minh',
   'Giả định MVP: không đặt tủ ở giếng trời'),
  ('VTT-SAN-THUONG', 'all', 'Sân thượng', false, 0, null, 'Ngoài trời', 'Cần xác minh',
   'Giả định MVP: không đặt tủ ngoài trời'),
  ('VTT-PHONG-THO', 'all', 'Phòng thờ', false, 0, null, 'Tập quán', 'Cần xác minh',
   'Giả định MVP: không đặt tủ trong phòng thờ'),
  ('VTT-NGU', 'all', 'Phòng ngủ', true, 5, 0.3, 'Tránh phòng riêng tư', 'Cần xác minh',
   'Giả định MVP: phạt 5 điểm'),
  ('VTT-BEP', 'all', 'Phòng bếp', true, 3, 0.3, 'Tránh nhiệt, hơi nước', 'Cần xác minh',
   'Giả định MVP: phạt 3 điểm'),
  ('VTT-KHU-GIAT', 'all', 'Khu giặt', true, 4, 0.3, 'Khu ẩm', 'Cần xác minh',
   'Giả định MVP: phạt 4 điểm'),
  ('VTT-KHACH', 'all', 'Phòng khách', true, 1, 0.3, null, 'Cần xác minh',
   'Giả định MVP: phạt 1 điểm (thẩm mỹ)'),
  ('VTT-CAU-THANG', 'all', 'Cầu thang', true, 0, 0.3, 'Ưu tiên: gần trục đứng', 'Cần xác minh',
   'Giả định MVP: vị trí ưu tiên'),
  ('VTT-GARA', 'all', 'Gara', true, 0, 0.3, 'Ưu tiên cho tủ tổng', 'Cần xác minh',
   'Giả định MVP: vị trí ưu tiên'),
  ('VTT-HKT', 'all', 'Hộp kỹ thuật', true, 0, null, 'Ưu tiên', 'Cần xác minh',
   'Giả định MVP: vị trí ưu tiên')
on conflict (ma_quy_tac) do nothing;

-- ---------------------------------------------------------------------
-- 6. kich_thuoc_tu_du_kien (m)
-- ---------------------------------------------------------------------
insert into kich_thuoc_tu_du_kien (
  vai_tro_tu, so_pha, kieu_lap_dat, rong_m, cao_m, sau_m, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select v.vai_tro, v.so_pha, m.kieu, v.rong, v.cao, m.sau, 'Cần xác minh',
       'Giả định MVP: kích thước tủ nhựa/tôn mô đun thông dụng'
from (values
  ('main', 1, 0.40, 0.40), ('main', 3, 0.40, 0.55),
  ('storey', 1, 0.29, 0.25), ('storey', 3, 0.40, 0.25),
  ('sub', 1, 0.20, 0.22), ('sub', 3, 0.29, 0.25)
) as v(vai_tro, so_pha, rong, cao)
cross join (values ('recessed', 0.095), ('surface', 0.11)) as m(kieu, sau)
on conflict (vai_tro_tu, so_pha, kieu_lap_dat) do nothing;

-- ---------------------------------------------------------------------
-- 7. quy_tac_tuyen_day (SegmentZone + space:<loại>)
-- ---------------------------------------------------------------------
insert into quy_tac_tuyen_day (
  vung, cho_phep, he_so_chi_phi, nhiet_do_moi_truong_c, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('ceiling', true, 1.0, 35, 'Đi trần: rẻ nhất', 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 1,0; không gian trần 35 °C'),
  ('wall_chase', true, 1.5, 30, 'Đi dọc âm tường', 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 1,5; 30 °C'),
  ('wall_horizontal', true, 2.0, 30, 'Đi ngang âm tường (hạn chế)', 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 2,0; 30 °C'),
  ('floor_screed', true, 3.0, 30, 'Đi sàn (dự phòng)', 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 3,0; 30 °C'),
  ('shaft', true, 1.2, 35, 'Trục kỹ thuật', 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 1,2; trục kín 35 °C'),
  ('panel_entry', true, 1.0, 30, null, 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 1,0; 30 °C'),
  ('device_entry', true, 1.0, 30, null, 'Cần xác minh',
   'Giả định MVP: hệ số chi phí 1,0; 30 °C'),
  ('space:Nhà vệ sinh', true, 2.0, null, 'Hạn chế đi qua khu ướt', 'Cần xác minh',
   'Giả định MVP: tăng chi phí đi qua nhà vệ sinh ×2'),
  ('space:Giếng trời', true, 3.0, null, 'Hạn chế đi qua giếng trời', 'Cần xác minh',
   'Giả định MVP: tăng chi phí đi qua giếng trời ×3')
on conflict (vung) do nothing;

-- ---------------------------------------------------------------------
-- 8. phuong_phap_lap_dat: B1 (ống/hộp/không ống), E (máng)
-- ---------------------------------------------------------------------
insert into phuong_phap_lap_dat (
  ma_phuong_phap, mo_ta, vung_ap_dung, kieu_ong_mang, kieu_lap, tinh_trang_kiem_chung, ghi_chu_gia_dinh
) values
  ('B1', 'Dây/cáp trong ống hoặc hộp (âm/nổi tường, trần, sàn, trục)',
   array['ceiling','wall_chase','wall_horizontal','floor_screed','shaft','panel_entry','device_entry'],
   array['conduit','trunking','none'],
   array['embedded_wall','embedded_ceiling','embedded_floor','surface','in_shaft','above_ceiling'],
   'Cần xác minh', 'Giả định MVP: gộp mọi tuyến ống/hộp vào B1 (bỏ qua A1 tường cách nhiệt)'),
  ('E', 'Cáp nhiều lõi trên máng cáp đục lỗ',
   array['ceiling','shaft','panel_entry','device_entry','wall_chase','wall_horizontal'],
   array['tray'],
   array['surface','in_shaft','above_ceiling','embedded_ceiling','embedded_wall','embedded_floor'],
   'Cần xác minh', 'Giả định MVP: mọi đoạn đi máng dùng phương pháp E')
on conflict (ma_phuong_phap) do nothing;

-- ---------------------------------------------------------------------
-- 9. kha_nang_mang_dong_cap: Cu, PVC/XLPE, 2/3 lõi mang tải, B1/E, 1,5–70 mm² (30 °C)
-- ---------------------------------------------------------------------
insert into kha_nang_mang_dong_cap (
  vat_lieu, cach_dien, so_loi_mang_tai, ma_phuong_phap, tiet_dien_mm2, iz_a, tinh_trang_kiem_chung,
  ghi_chu_gia_dinh
)
select 'Cu', v.cach_dien, v.loi, v.pp, v.s, v.iz, 'Cần xác minh',
       'Giả định MVP: IEC 60364-5-52 bảng B.52.' ||
       case v.pp when 'B1' then (case v.cach_dien when 'PVC' then '4' else '5' end)
                 else (case v.cach_dien when 'PVC' then '10' else '12' end) end || ' (làm tròn)'
from (values
  -- PVC, B1, 2 lõi
  ('PVC', 2, 'B1', 1.5, 17.5), ('PVC', 2, 'B1', 2.5, 24), ('PVC', 2, 'B1', 4, 32),
  ('PVC', 2, 'B1', 6, 41), ('PVC', 2, 'B1', 10, 57), ('PVC', 2, 'B1', 16, 76),
  ('PVC', 2, 'B1', 25, 101), ('PVC', 2, 'B1', 35, 125), ('PVC', 2, 'B1', 50, 151),
  ('PVC', 2, 'B1', 70, 192),
  -- PVC, B1, 3 lõi
  ('PVC', 3, 'B1', 1.5, 15.5), ('PVC', 3, 'B1', 2.5, 21), ('PVC', 3, 'B1', 4, 28),
  ('PVC', 3, 'B1', 6, 36), ('PVC', 3, 'B1', 10, 50), ('PVC', 3, 'B1', 16, 68),
  ('PVC', 3, 'B1', 25, 89), ('PVC', 3, 'B1', 35, 110), ('PVC', 3, 'B1', 50, 134),
  ('PVC', 3, 'B1', 70, 171),
  -- XLPE, B1, 2 lõi
  ('XLPE', 2, 'B1', 1.5, 23), ('XLPE', 2, 'B1', 2.5, 31), ('XLPE', 2, 'B1', 4, 42),
  ('XLPE', 2, 'B1', 6, 54), ('XLPE', 2, 'B1', 10, 75), ('XLPE', 2, 'B1', 16, 100),
  ('XLPE', 2, 'B1', 25, 133), ('XLPE', 2, 'B1', 35, 164), ('XLPE', 2, 'B1', 50, 198),
  ('XLPE', 2, 'B1', 70, 253),
  -- XLPE, B1, 3 lõi
  ('XLPE', 3, 'B1', 1.5, 20), ('XLPE', 3, 'B1', 2.5, 28), ('XLPE', 3, 'B1', 4, 37),
  ('XLPE', 3, 'B1', 6, 48), ('XLPE', 3, 'B1', 10, 66), ('XLPE', 3, 'B1', 16, 88),
  ('XLPE', 3, 'B1', 25, 117), ('XLPE', 3, 'B1', 35, 144), ('XLPE', 3, 'B1', 50, 175),
  ('XLPE', 3, 'B1', 70, 222),
  -- PVC, E, 2 lõi
  ('PVC', 2, 'E', 1.5, 22), ('PVC', 2, 'E', 2.5, 30), ('PVC', 2, 'E', 4, 40),
  ('PVC', 2, 'E', 6, 51), ('PVC', 2, 'E', 10, 70), ('PVC', 2, 'E', 16, 94),
  ('PVC', 2, 'E', 25, 119), ('PVC', 2, 'E', 35, 148), ('PVC', 2, 'E', 50, 180),
  ('PVC', 2, 'E', 70, 232),
  -- PVC, E, 3 lõi
  ('PVC', 3, 'E', 1.5, 18.5), ('PVC', 3, 'E', 2.5, 25), ('PVC', 3, 'E', 4, 34),
  ('PVC', 3, 'E', 6, 43), ('PVC', 3, 'E', 10, 60), ('PVC', 3, 'E', 16, 80),
  ('PVC', 3, 'E', 25, 101), ('PVC', 3, 'E', 35, 126), ('PVC', 3, 'E', 50, 153),
  ('PVC', 3, 'E', 70, 196),
  -- XLPE, E, 2 lõi
  ('XLPE', 2, 'E', 1.5, 26), ('XLPE', 2, 'E', 2.5, 36), ('XLPE', 2, 'E', 4, 49),
  ('XLPE', 2, 'E', 6, 63), ('XLPE', 2, 'E', 10, 86), ('XLPE', 2, 'E', 16, 115),
  ('XLPE', 2, 'E', 25, 149), ('XLPE', 2, 'E', 35, 185), ('XLPE', 2, 'E', 50, 225),
  ('XLPE', 2, 'E', 70, 289),
  -- XLPE, E, 3 lõi
  ('XLPE', 3, 'E', 1.5, 23), ('XLPE', 3, 'E', 2.5, 32), ('XLPE', 3, 'E', 4, 42),
  ('XLPE', 3, 'E', 6, 54), ('XLPE', 3, 'E', 10, 75), ('XLPE', 3, 'E', 16, 100),
  ('XLPE', 3, 'E', 25, 127), ('XLPE', 3, 'E', 35, 158), ('XLPE', 3, 'E', 50, 192),
  ('XLPE', 3, 'E', 70, 246)
) as v(cach_dien, loi, pp, s, iz)
on conflict (vat_lieu, cach_dien, so_loi_mang_tai, ma_phuong_phap, tiet_dien_mm2) do nothing;

-- ---------------------------------------------------------------------
-- 10. he_so_hieu_chinh_nhiet_do (không khí, IEC 60364-5-52 bảng B.52.14)
-- ---------------------------------------------------------------------
insert into he_so_hieu_chinh_nhiet_do (
  cach_dien, moi_truong, nhiet_do_c, he_so, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select v.cach_dien, 'khong_khi', v.t, v.k, 'Cần xác minh',
       'Giả định MVP: IEC 60364-5-52 bảng B.52.14 (không khí)'
from (values
  ('PVC', 10, 1.22), ('PVC', 15, 1.17), ('PVC', 20, 1.12), ('PVC', 25, 1.06), ('PVC', 30, 1.00),
  ('PVC', 35, 0.94), ('PVC', 40, 0.87), ('PVC', 45, 0.79), ('PVC', 50, 0.71), ('PVC', 55, 0.61),
  ('PVC', 60, 0.50),
  ('XLPE', 10, 1.15), ('XLPE', 15, 1.12), ('XLPE', 20, 1.08), ('XLPE', 25, 1.04), ('XLPE', 30, 1.00),
  ('XLPE', 35, 0.96), ('XLPE', 40, 0.91), ('XLPE', 45, 0.87), ('XLPE', 50, 0.82), ('XLPE', 55, 0.76),
  ('XLPE', 60, 0.71)
) as v(cach_dien, t, k)
on conflict (cach_dien, moi_truong, nhiet_do_c) do nothing;

-- ---------------------------------------------------------------------
-- 11. he_so_nhom_mach (IEC 60364-5-52 bảng B.52.17)
-- ---------------------------------------------------------------------
insert into he_so_nhom_mach (
  kieu_bo_tri, so_mach, he_so, ma_phuong_phap, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select v.kieu, v.n, v.k, v.pp, 'Cần xác minh',
       'Giả định MVP: IEC 60364-5-52 bảng B.52.17 (' || v.kieu || ')'
from (values
  ('bo_chung_ong', 1, 1.00, array['A1','A2','B1','B2']), ('bo_chung_ong', 2, 0.80, array['A1','A2','B1','B2']),
  ('bo_chung_ong', 3, 0.70, array['A1','A2','B1','B2']), ('bo_chung_ong', 4, 0.65, array['A1','A2','B1','B2']),
  ('bo_chung_ong', 5, 0.60, array['A1','A2','B1','B2']), ('bo_chung_ong', 6, 0.57, array['A1','A2','B1','B2']),
  ('bo_chung_ong', 7, 0.54, array['A1','A2','B1','B2']), ('bo_chung_ong', 8, 0.52, array['A1','A2','B1','B2']),
  ('bo_chung_ong', 9, 0.50, array['A1','A2','B1','B2']), ('bo_chung_ong', 12, 0.45, array['A1','A2','B1','B2']),
  ('bo_chung_ong', 16, 0.41, array['A1','A2','B1','B2']), ('bo_chung_ong', 20, 0.38, array['A1','A2','B1','B2']),
  ('mot_lop_tren_mang', 1, 1.00, array['E','F']), ('mot_lop_tren_mang', 2, 0.88, array['E','F']),
  ('mot_lop_tren_mang', 3, 0.82, array['E','F']), ('mot_lop_tren_mang', 4, 0.77, array['E','F']),
  ('mot_lop_tren_mang', 5, 0.75, array['E','F']), ('mot_lop_tren_mang', 6, 0.73, array['E','F']),
  ('mot_lop_tren_mang', 7, 0.73, array['E','F']), ('mot_lop_tren_mang', 8, 0.72, array['E','F']),
  ('mot_lop_tren_mang', 9, 0.72, array['E','F'])
) as v(kieu, n, k, pp)
on conflict (kieu_bo_tri, so_mach) do nothing;

-- ---------------------------------------------------------------------
-- 12. danh_muc_day_cap: điền ô NULL theo tiết diện/cách điện
--     ĐƠN = dây đơn 450/750 V; NHIỀU = cáp 3 lõi 0,6/1 kV. x để NULL (engine dùng LAMBDA_MAC_DINH).
-- ---------------------------------------------------------------------
update danh_muc_day_cap c
set so_loi = coalesce(c.so_loi, case when c.ma_cap like '%-NHIỀU' then 3 else 1 end),
    duong_kinh_ngoai_mm = coalesce(c.duong_kinh_ngoai_mm,
      case when coalesce(c.so_loi, 3) = 1 or c.ma_cap like '%-ĐƠN' then v.d_don else v.d_nhieu end),
    r20_ohm_km = coalesce(c.r20_ohm_km, v.r20),
    nhiet_do_lam_viec_max_c = coalesce(c.nhiet_do_lam_viec_max_c,
      case c.cach_dien when 'XLPE' then 90 else 70 end),
    he_so_k = coalesce(c.he_so_k, case c.cach_dien when 'XLPE' then 143 else 115 end),
    dien_ap_danh_dinh = coalesce(c.dien_ap_danh_dinh,
      case when c.ma_cap like '%-NHIỀU' then '0,6/1 kV' else '450/750 V' end),
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng)'
from (values
  (1.5, 12.1, 3.0, 9.5), (2.5, 7.41, 3.6, 10.5), (4, 4.61, 4.2, 12.0), (6, 3.08, 4.8, 13.5),
  (10, 1.83, 6.0, 16.0), (16, 1.15, 7.0, 18.5), (25, 0.727, 8.6, 23.0), (35, 0.524, 9.6, 26.0),
  (50, 0.387, 11.2, 30.0), (70, 0.268, 13.0, 34.0)
) as v(s, r20, d_don, d_nhieu)
where c.vat_lieu = 'Cu' and c.tiet_dien_pha_mm2 = v.s;

-- ---------------------------------------------------------------------
-- 13. thiet_bi_dong_cat: điền ô NULL (đường cong để NULL = theo quy tắc mạch)
-- ---------------------------------------------------------------------
update thiet_bi_dong_cat d
set so_mo_dun = coalesce(d.so_mo_dun, case d.loai
      when 'rcbo' then 2
      when 'mccb' then case d.so_cuc when 2 then 3 when 3 then 5 else 6 end
      when 'meter' then 4
      else d.so_cuc end),
    kha_nang_cat_ka = coalesce(d.kha_nang_cat_ka, case d.loai
      when 'mcb' then 10 when 'rcbo' then 10 when 'mccb' then 25 end),
    i2_a = coalesce(d.i2_a, case when d.loai = 'mccb' then 1.3 * d.dong_dinh_muc_a end),
    i2t_cho_qua_a2s = coalesce(d.i2t_cho_qua_a2s, case
      when d.loai in ('mcb', 'rcbo') and d.dong_dinh_muc_a <= 16 then 15000
      when d.loai in ('mcb', 'rcbo') and d.dong_dinh_muc_a <= 32 then 25000
      when d.loai in ('mcb', 'rcbo') then 40000
      when d.loai = 'mccb' then 300000 end),
    dong_ro_ma = coalesce(d.dong_ro_ma, case when d.loai in ('rccb', 'rcbo') then 30 end),
    loai_rcd = coalesce(d.loai_rcd, case when d.loai in ('rccb', 'rcbo') then 'A' end),
    dien_ap_dinh_muc_v = coalesce(d.dien_ap_dinh_muc_v, case when d.so_cuc <= 2 then 230 else 400 end),
    tieu_chuan = coalesce(d.tieu_chuan, case d.loai
      when 'mcb' then 'IEC 60898-1' when 'rcbo' then 'IEC 61009-1' when 'rccb' then 'IEC 61008-1'
      when 'mccb' then 'IEC 60947-2' when 'isolator' then 'IEC 60947-3' when 'spd' then 'IEC 61643-11'
      when 'meter' then 'IEC 62053-21' end),
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), '
      || 'I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng';

-- ---------------------------------------------------------------------
-- 14. tu_phan_phoi: dòng cũ → âm tường; thêm bản nổi, tủ phụ, tủ tổng 48 mô đun
-- ---------------------------------------------------------------------
update tu_phan_phoi t
set kieu_lap_dat = coalesce(t.kieu_lap_dat, 'recessed'),
    rong_mm = coalesce(t.rong_mm, case when t.so_mo_dun in (18, 36) then 400 else 290 end),
    cao_mm = coalesce(t.cao_mm, case when t.so_mo_dun <= 18 then 250 else 400 end),
    sau_mm = coalesce(t.sau_mm, 95),
    cap_bao_ve_ip = coalesce(t.cap_bao_ve_ip, 'IP40'),
    tinh_trang_kiem_chung = 'Cần xác minh',
    ghi_chu_gia_dinh = 'Giả định MVP: tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng)'
where t.kieu_lap_dat is null;

insert into tu_phan_phoi (
  ma_tu, ten_hien_thi, vai_tro, so_pha, so_mo_dun, dong_thanh_cai_a, kieu_lap_dat, rong_mm, cao_mm,
  sau_mm, cap_bao_ve_ip, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select t.ma_tu || '-NỔI', t.ten_hien_thi || ' (lắp nổi)', t.vai_tro, t.so_pha, t.so_mo_dun,
       t.dong_thanh_cai_a, 'surface', t.rong_mm, t.cao_mm, 110, 'IP40',
       'Bản lắp nổi của ' || t.ma_tu, 'Cần xác minh',
       'Giả định MVP: bản lắp nổi của tủ cùng mô đun, sâu 110 mm'
from tu_phan_phoi t
where t.kieu_lap_dat = 'recessed' and t.ma_tu not like '%-NỔI'
on conflict (ma_tu) do nothing;

insert into tu_phan_phoi (
  ma_tu, ten_hien_thi, vai_tro, so_pha, so_mo_dun, dong_thanh_cai_a, kieu_lap_dat, rong_mm, cao_mm,
  sau_mm, cap_bao_ve_ip, ghi_chu, tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select v.ma || case m.kieu when 'surface' then '-NỔI' else '' end,
       v.ten || case m.kieu when 'surface' then ' (lắp nổi)' else '' end,
       v.vai_tro, v.so_pha, v.mo_dun, v.thanh_cai, m.kieu, v.rong, v.cao, m.sau, 'IP40',
       'Thêm cho dữ liệu test', 'Cần xác minh', v.ly_do
from (values
  ('TỦ-PHỤ-1P-25A-6Ô', 'Tủ phụ 1 pha 25 A 6 ô', array['sub'], 1, 6, 25, 180, 220,
   'Giả định MVP: tủ phụ 6 mô đun'),
  ('TỦ-PHỤ-1P-40A-12Ô', 'Tủ phụ 1 pha 40 A 12 ô', array['sub'], 1, 12, 40, 290, 250,
   'Giả định MVP: tủ phụ 12 mô đun'),
  ('TỦ-PHỤ-3P-25A-12Ô', 'Tủ phụ 3 pha 25 A 12 ô', array['sub'], 3, 12, 25, 290, 250,
   'Giả định MVP: tủ phụ 3 pha 12 mô đun'),
  ('TỦ-PHỤ-3P-40A-18Ô', 'Tủ phụ 3 pha 40 A 18 ô', array['sub'], 3, 18, 40, 400, 250,
   'Giả định MVP: tủ phụ 3 pha 18 mô đun'),
  ('TỦ-CHÍNH-1P-100A-48Ô', 'Tủ chính 1 pha 100 A 48 ô', array['main'], 1, 48, 100, 290, 550,
   'Giả định MVP: tủ tổng 48 mô đun (4 hàng × 12)'),
  ('TỦ-CHÍNH-3P-100A-48Ô', 'Tủ chính 3 pha 100 A 48 ô', array['main'], 3, 48, 100, 290, 550,
   'Giả định MVP: tủ tổng 48 mô đun (4 hàng × 12)')
) as v(ma, ten, vai_tro, so_pha, mo_dun, thanh_cai, rong, cao, ly_do)
cross join (values ('recessed', 95), ('surface', 110)) as m(kieu, sau)
on conflict (ma_tu) do nothing;

-- ---------------------------------------------------------------------
-- 15. ong_luon_day, mang_cap
-- ---------------------------------------------------------------------
insert into ong_luon_day (
  ma_ong, loai, duong_kinh_ngoai_mm, duong_kinh_trong_mm, kieu_lap, ban_kinh_uon_min_mm,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select 'ONG-PVC-D' || v.d, 'PVC cứng', v.d, v.d_trong,
       array['embedded_wall','embedded_ceiling','embedded_floor','surface','in_shaft','above_ceiling'],
       v.d * 3, 'Cần xác minh', 'Giả định MVP: ống PVC cứng, đường kính trong điển hình'
from (values (16, 12.2), (20, 15.8), (25, 20.6), (32, 26.6), (40, 34.4), (50, 43.2)) as v(d, d_trong)
on conflict (ma_ong) do nothing;

insert into mang_cap (
  ma_mang, loai, rong_mm, cao_mm, dien_tich_huu_ich_mm2, vat_lieu, kieu_lap, tinh_trang_kiem_chung,
  ghi_chu_gia_dinh
)
select 'MANG-' || upper(v.loai) || '-' || v.w || 'x' || v.h, v.loai, v.w, v.h, v.w * v.h * 0.8,
       v.vat_lieu, v.kieu_lap, 'Cần xác minh', 'Giả định MVP: diện tích hữu ích = 80 % tiết diện'
from (values
  ('tray', 100, 50, 'thép sơn tĩnh điện', array['surface','in_shaft','above_ceiling']),
  ('tray', 200, 50, 'thép sơn tĩnh điện', array['surface','in_shaft','above_ceiling']),
  ('tray', 300, 75, 'thép sơn tĩnh điện', array['surface','in_shaft','above_ceiling']),
  ('trunking', 40, 20, 'nhựa PVC', array['surface','above_ceiling','in_shaft']),
  ('trunking', 60, 40, 'nhựa PVC', array['surface','above_ceiling','in_shaft']),
  ('trunking', 100, 50, 'thép', array['surface','above_ceiling','in_shaft'])
) as v(loai, w, h, vat_lieu, kieu_lap)
on conflict (ma_mang) do nothing;

-- ---------------------------------------------------------------------
-- 16. phu_kien_tuyen: co/tê theo kích thước ống/máng (BOQ đếm hình học) + kẹp ống theo mét
-- ---------------------------------------------------------------------
insert into phu_kien_tuyen (
  ma_phu_kien, ap_dung_cho, loai, kich_thuoc_tham_chieu, don_vi, quy_tac_dinh_muc, dinh_muc_so,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select 'PK-' || k.ma || '-' || o.ma_ong, 'conduit', k.loai, o.ma_ong, 'cái', null, null,
       'Cần xác minh', 'Giả định MVP: phụ kiện ống PVC cùng cỡ'
from ong_luon_day o
cross join (values ('CO', 'co 90°'), ('TE', 'tê')) as k(ma, loai)
where o.ma_ong like 'ONG-PVC-D%'
on conflict (ma_phu_kien) do nothing;

insert into phu_kien_tuyen (
  ma_phu_kien, ap_dung_cho, loai, kich_thuoc_tham_chieu, don_vi, quy_tac_dinh_muc, dinh_muc_so,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select 'PK-KEP-' || o.ma_ong, 'conduit', 'kẹp ống', o.ma_ong, 'cái', '1 kẹp / 0,6 m ống', 1.7,
       'Cần xác minh', 'Giả định MVP: định mức 1 kẹp mỗi 0,6 m'
from ong_luon_day o
where o.ma_ong like 'ONG-PVC-D%'
on conflict (ma_phu_kien) do nothing;

insert into phu_kien_tuyen (
  ma_phu_kien, ap_dung_cho, loai, kich_thuoc_tham_chieu, don_vi, quy_tac_dinh_muc, dinh_muc_so,
  tinh_trang_kiem_chung, ghi_chu_gia_dinh
)
select 'PK-' || k.ma || '-' || m.ma_mang, m.loai, k.loai, m.ma_mang, 'cái', null, null,
       'Cần xác minh', 'Giả định MVP: phụ kiện máng cùng cỡ'
from mang_cap m
cross join (values ('CO', 'co 90°'), ('TE', 'tê'), ('THAP', 'thập')) as k(ma, loai)
where m.ma_mang like 'MANG-%'
on conflict (ma_phu_kien) do nothing;
