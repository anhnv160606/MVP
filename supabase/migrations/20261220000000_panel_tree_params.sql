-- M20: engine dựng cây tủ. Ba ngưỡng do người dùng chọn ngày 2026-12-18, không có nguồn tiêu chuẩn.
-- Thiếu một tham số thì lượt chạy kiểu tủ "Tự động" trả PLAYBOOK_MISSING_DATA.

insert into tham_so_thiet_ke (ma_tham_so, nhom, gia_tri_so, don_vi, mo_ta, so_hieu_van_ban, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('TU_DON_SO_TANG_TOI_DA', 'phan_mach', 2, 'tầng',
   'Số tầng có tải tối đa để cả nhà dùng một tủ điện', null, 'Cần xác minh',
   'Giả định MVP: 2 tầng (người dùng chọn 2026-12-18, không có nguồn tiêu chuẩn)'),
  ('TU_DON_SO_MACH_TOI_DA', 'phan_mach', 18, 'mạch',
   'Số mạch tối đa (không tính mạch dự phòng) để cả nhà dùng một tủ điện', null, 'Cần xác minh',
   'Giả định MVP: 18 mạch (người dùng chọn 2026-12-18, không có nguồn tiêu chuẩn)'),
  ('TU_TANG_SO_MACH_TOI_THIEU', 'phan_mach', 4, 'mạch',
   'Số mạch tối thiểu để một tầng có tủ điện riêng', null, 'Cần xác minh',
   'Giả định MVP: 4 mạch (người dùng chọn 2026-12-18, không có nguồn tiêu chuẩn)')
on conflict (ma_tham_so) do nothing;

-- Nhận diện loại phòng. Trước đây chỉ có hộp kỹ thuật và cầu thang, nên quy tắc RCD theo phòng
-- (quy_tac_bao_ve_dong_ro) và phòng cấm đặt tủ (quy_tac_vi_tri_tu) không bao giờ khớp trên IFC thật.
insert into quy_tac_doi_tuong (
  ma_quy_tac, ten_quy_tac, truong_ifc_doi_chieu, tu_khoa_nhan_dien, phuong_thuc_khop, lop_dau_cuoi_ma,
  khong_gian_thuong_gap, dieu_kien_bo_sung, xu_ly_canh_bao, tinh_trang_kiem_chung, ghi_chu_gia_dinh)
values
  ('NHẬN-021', 'nhà vệ sinh', 'IfcSpace: Name, LongName, ObjectType',
   array['wc', 'vệ sinh', 'phòng tắm', 'nhà tắm', 'toilet', 'bathroom', 'restroom'],
   'Không phân biệt hoa thường', null, 'Nhà vệ sinh',
   'Mạch trong phòng cần RCD riêng; cấm đặt tủ điện', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-022', 'khu giặt', 'IfcSpace: Name, LongName, ObjectType',
   array['khu giặt', 'phòng giặt', 'giặt sấy', 'giặt phơi', 'laundry'],
   'Không phân biệt hoa thường', null, 'Khu giặt',
   'Mạch trong phòng cần RCD', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-023', 'sân thượng', 'IfcSpace: Name, LongName, ObjectType',
   array['sân thượng', 'terrace', 'rooftop'],
   'Không phân biệt hoa thường', null, 'Sân thượng',
   'Ngoài trời; cấm đặt tủ điện', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-024', 'giếng trời', 'IfcSpace: Name, LongName, ObjectType',
   array['giếng trời', 'skylight', 'light well', 'lightwell'],
   'Không phân biệt hoa thường', null, 'Giếng trời',
   'Cấm đặt tủ điện', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-025', 'phòng thờ', 'IfcSpace: Name, LongName, ObjectType',
   array['phòng thờ', 'gian thờ', 'altar'],
   'Không phân biệt hoa thường', null, 'Phòng thờ',
   'Cấm đặt tủ điện', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-026', 'gara', 'IfcSpace: Name, LongName, ObjectType',
   array['gara', 'garage', 'để xe'],
   'Không phân biệt hoa thường', null, 'Gara',
   'Xếp hạng vị trí tủ', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-027', 'phòng bếp', 'IfcSpace: Name, LongName, ObjectType',
   array['bếp', 'kitchen'],
   'Không phân biệt hoa thường', null, 'Phòng bếp',
   'Xếp hạng vị trí tủ', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-028', 'phòng ngủ', 'IfcSpace: Name, LongName, ObjectType',
   array['ngủ', 'bedroom'],
   'Không phân biệt hoa thường', null, 'Phòng ngủ',
   'Xếp hạng vị trí tủ', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp'),
  ('NHẬN-029', 'phòng khách', 'IfcSpace: Name, LongName, ObjectType',
   array['phòng khách', 'living room'],
   'Không phân biệt hoa thường', null, 'Phòng khách',
   'Xếp hạng vị trí tủ', 'Phòng không khớp từ khóa nào thì không có loại phòng',
   'Cần xác minh',
   'Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp')
on conflict (ma_quy_tac) do nothing;
