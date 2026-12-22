# Giá trị giả định trong playbook (giai đoạn MVP)

> Theo quyết định **U1** của người dùng (2026-12-01, hợp đồng Sprint 1–2 trong lịch sử git): ô thiếu số mà engine cần được
> Agent giả định. Ràng buộc: giá trị chỉ nằm trong migration seed
> (`supabase/migrations/20261202000001_playbook_target_data.sql`, `20261202000003_mounting_heights.sql`,
> `20261203000001_playbook_mvp_test_data.sql`), không trong code Python; dòng đó có
> `tinh_trang_kiem_chung = 'Cần xác minh'` và cột `ghi_chu_gia_dinh` bắt đầu bằng `'Giả định MVP:'` + lý do.
> Engine dùng các dòng này vẫn chạy nhưng phát `PLAYBOOK_UNVERIFIED`.
>
> **Kỹ sư điện phải rà danh sách này** trước khi dùng kết quả thiết kế thật. Muốn phê duyệt/sửa một giá trị:
> viết migration mới cập nhật giá trị, đổi trạng thái và đặt `ghi_chu_gia_dinh = NULL`, rồi xóa dòng tương ứng ở đây.
>
> Test `tests/integration/playbook/test_playbook_migration.py::test_assumed_values_are_flagged` kiểm tra tập
> (bảng, khóa) ở bảng dưới **khớp đúng** các dòng có `ghi_chu_gia_dinh` khác NULL trên DB.

## Quy ước

- Cột `ghi_chu_gia_dinh` có ở mọi bảng lớp tính toán (§14.2 `docs/architecture.md`). CHECK ở DB: khác NULL ⇒
  bắt đầu bằng `'Giả định MVP:'` **và** dòng ở trạng thái `'Cần xác minh'`.
- Ô engine không dùng trong phạm vi hiện tại để `NULL`, không giả định (U1c).
- Bảng Phase 2/3 (`quy_tac_phan_mach`, `quy_tac_bao_ve_dong_ro`, `quy_tac_vi_tri_tu`, `kich_thuoc_tu_du_kien`,
  `quy_tac_tuyen_day`, `phuong_phap_lap_dat`, `kha_nang_mang_dong_cap`, `he_so_hieu_chinh_nhiet_do`,
  `he_so_nhom_mach`, `ong_luon_day`, `mang_cap`, `phu_kien_tuyen`): seed **dữ liệu test** ở migration
  `20261203000001_playbook_mvp_test_data.sql` (người dùng cho phép 2026-12-03), mọi dòng là giả định.
- Bảng cấu trúc lại (`thiet_bi_dong_cat`, `tu_phan_phoi`, `danh_muc_day_cap`): migration F006 để `NULL` ô không
  chuyển được từ text cũ (text gốc giữ ở `ghi_chu`); `20261203000001` điền các ô `NULL` bằng giá trị giả định
  (không ghi đè ô đã có số) và thêm tủ lắp nổi / tủ phụ / tủ tổng 48 ô. Đường cong cắt (`duong_cong`) vẫn
  `NULL` = theo `quy_tac_phan_mach.duong_cong_mac_dinh`.
- Chỉ có phương pháp lắp đặt `B1` (ống/hộp/không ống) và `E` (máng); chưa có A1/A2/C/D (chôn đất).

## Không giả định (cố ý để trống)

| Bảng | Khóa / cột | Lý do |
|---|---|---|
| `dau_noi_dien` | `dong_dien_cho_phep_a` | Engine chưa dùng; giữ `NULL` |
| `quy_tac_phong` | `Giếng trời`.`cao_do_lap_dat_m` | Thường không đặt thiết bị gắn tường; giữ `NULL`, trạng thái `'Tham khảo'` |
| `lop_phu_tai` | `TẢI-021` (điện mặt trời) | Nguồn phát, ngoài phạm vi MVP |
| `cau_hinh_cong_trinh` | `ma_nguon_mac_dinh` | Bảng hỏi bắt buộc kỹ sư chọn nguồn cấp (PR-04); không cần mặc định |
| `lop_dau_cuoi` | `he_so_cong_suat_tam` | Hệ số công suất lấy từ `lop_phu_tai.he_so_cong_suat` |

## Mâu thuẫn đã biết

- `huong_dan` ('Nguồn điện') ghi "Không tự mặc định 220/380 hay 230/400 cho mọi công trình". Các dòng `nguon_cap`
  dưới đây vẫn dùng 230/400 V vì engine cần số; chúng là **giả định** `'Cần xác minh'`, và bảng hỏi buộc kỹ sư
  chọn nguồn cấp. Kỹ sư thay bằng số liệu thỏa thuận đấu nối.
- Cao độ lắp đặt: theo quyết định người dùng 2026-12-01, engine dùng bảng `quy_tac_cao_do_lap_dat` (theo loại thiết bị,
  tùy chọn theo lớp đầu cuối/loại phòng, migration `20261202000003_mounting_heights.sql`). `quy_tac_phong.cao_do_lap_dat_m`
  chỉ còn là dữ liệu tham khảo, engine không dùng.

## Danh sách giá trị giả định

| Bảng | Khóa | Cột | Giá trị | Lý do |
|---|---|---|---|---|
| `nguon_cap` | `LUOI-1P-TT` | `dien_ap_pha_v`, `dien_ap_day_v`, `tan_so_hz`, `ik3_diem_dau_noi_ka` | 230, 230, 50, 6 | Điện áp danh định TCVN 7995 (IEC 60038); Ik3 điển hình lưới hạ áp khu dân cư |
| `nguon_cap` | `LUOI-1P-TNCS` | `dien_ap_pha_v`, `dien_ap_day_v`, `tan_so_hz`, `ik3_diem_dau_noi_ka` | 230, 230, 50, 6 | Như trên, hệ TN-C-S |
| `nguon_cap` | `LUOI-3P-TT` | `dien_ap_pha_v`, `dien_ap_day_v`, `tan_so_hz`, `ik3_diem_dau_noi_ka` | 230, 400, 50, 10 | Điện áp danh định TCVN 7995; Ik3 điển hình lưới hạ áp 3 pha |
| `nguon_cap` | `LUOI-3P-TNCS` | `dien_ap_pha_v`, `dien_ap_day_v`, `tan_so_hz`, `ik3_diem_dau_noi_ka` | 230, 400, 50, 10 | Như trên, hệ TN-C-S |
| `tham_so_thiet_ke` | `SUT_AP_MAX_CHIEU_SANG_PCT` | `gia_tri_so` | 3 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SUT_AP_MAX_KHAC_PCT` | `gia_tri_so` | 5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SUT_AP_PHAN_BO_TRUC_PCT` | `gia_tri_so` | 1,5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `RHO_CU_LAM_VIEC_OHM_MM2_M` | `gia_tri_so` | 0,0225 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `RHO_AL_LAM_VIEC_OHM_MM2_M` | `gia_tri_so` | 0,036 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `RHO_CU_20_OHM_MM2_M` | `gia_tri_so` | 0,0178 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `RHO_AL_20_OHM_MM2_M` | `gia_tri_so` | 0,0287 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `LAMBDA_MAC_DINH_OHM_M` | `gia_tri_so` | 0,00008 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_C_MAX` | `gia_tri_so` | 1,05 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_C_MIN` | `gia_tri_so` | 0,95 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_RHO_NGAN_MACH` | `gia_tri_so` | 1,5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_CAT_TUC_THOI_B` | `gia_tri_so` | 5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_CAT_TUC_THOI_C` | `gia_tri_so` | 10 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_CAT_TUC_THOI_D` | `gia_tri_so` | 20 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `TIET_DIEN_TOI_DA_MACH_NHANH_MM2` | `gia_tri_so` | 10 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `TIET_DIEN_TOI_DA_FEEDER_MM2` | `gia_tri_so` | 35 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `LECH_PHA_MAX_PCT` | `gia_tri_so` | 15 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SO_MACH_DU_PHONG_MOI_TU` | `gia_tri_so` | 1 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SO_MACH_TOI_DA_MOI_RCCB` | `gia_tri_so` | 6 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `TI_LE_CHON_LOC` | `gia_tri_so` | 1,6 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `DU_PHONG_MO_DUN_PCT` | `gia_tri_so` | 20 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `DU_PHONG_DAU_TU_M` | `gia_tri_so` | 0,5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `DU_PHONG_DAU_THIET_BI_M` | `gia_tri_so` | 0,3 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `DU_PHONG_CHIEU_DAI_PCT` | `gia_tri_so` | 5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `CAO_DO_DAY_TU_M` | `gia_tri_so` | 1,5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `BUOC_QUET_VI_TRI_TU_M` | `gia_tri_so` | 0,1 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `LOP_TRAT_TOI_THIEU_M` | `gia_tri_so` | 0,03 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `KHOANG_HO_TRAN_M` | `gia_tri_so` | 0,1 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `CACH_DAY_SAN_M` | `gia_tri_so` | 0,15 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `BUOC_LUOI_TUYEN_M` | `gia_tri_so` | 0,3 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `CACH_TUONG_M` | `gia_tri_so` | 0,1 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `KHOANG_CACH_VAT_CAN_M` | `gia_tri_so` | 0,05 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SO_MACH_TOI_THIEU_DUNG_MANG` | `gia_tri_so` | 4 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_LAP_DAY_ONG_PCT` | `gia_tri_so` | 40 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_LAP_DAY_MANG_PCT` | `gia_tri_so` | 50 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `HE_SO_DUONG_KINH_ONG` | `gia_tri_so` | 1,5 | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `TU_TONG_KIEM_TU_TANG` | `gia_tri_text` | true | Giá trị đề xuất §14.4 |
| `tham_so_thiet_ke` | `SO_VONG_LAP_TOI_DA` | `gia_tri_so` | 10 | Giá trị đề xuất §14.4 |
| `quy_tac_phong` | `Phòng khách` | `cao_do_lap_dat_m` | 0,4 | Cao độ ổ cắm thông dụng nhà ở |
| `quy_tac_phong` | `Phòng ngủ` | `cao_do_lap_dat_m` | 0,4 | Cao độ ổ cắm thông dụng nhà ở |
| `quy_tac_phong` | `Phòng bếp` | `cao_do_lap_dat_m` | 1,1 | Ổ cắm trên mặt bàn bếp |
| `quy_tac_phong` | `Nhà vệ sinh` | `cao_do_lap_dat_m` | 1,5 | Đặt cao, xa vùng ướt (TCVN 7447-7-701) |
| `quy_tac_phong` | `Cầu thang` | `cao_do_lap_dat_m` | 1,2 | Cao độ công tắc thông dụng |
| `quy_tac_phong` | `Sân thượng` | `cao_do_lap_dat_m` | 1,2 | Tránh nước đọng |
| `quy_tac_phong` | `Gara` | `cao_do_lap_dat_m` | 1,2 | Tránh va chạm xe, nước rửa |
| `quy_tac_phong` | `Phòng thờ` | `cao_do_lap_dat_m` | 0,4 | Cao độ ổ cắm thông dụng nhà ở |
| `quy_tac_phong` | `Khu giặt` | `cao_do_lap_dat_m` | 1,2 | Tránh nước sàn |
| `lop_phu_tai` | `TẢI-001` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 1,0 | Đèn LED có driver; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-002` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 0,5 | Ổ cắm sinh hoạt hỗn hợp; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-003` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 0,5 | Ổ cắm sinh hoạt hỗn hợp; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-004` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 0,6 | Ổ cắm bếp nhỏ; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-005` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 0,5 | Ổ cắm thiết bị điện tử; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-006` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,85; 1; 0,8 | Máy nén điều hòa dân dụng; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-007` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 1,0; 1; 0,7 | Tải điện trở thuần; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-008` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,95; 1; 0,7 | Bếp từ; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha (phổ biến ở nhà phố); hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-009` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 1,0; 1; 0,5 | Tải điện trở thuần; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-010` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,5 | Động cơ gia dụng; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-011` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 1,0; 1; 0,5 | Gia nhiệt điện trở chiếm phần lớn; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-012` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,7 | Động cơ bơm nhỏ; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-013` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,5 | Động cơ gia dụng; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-014` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 1,0 | Máy nén tủ lạnh; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-015` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 1,0 | Nguồn xung thiết bị điện tử; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-016` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,9; 1; 1,0 | Nguồn xung thiết bị điện tử; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-017` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,8 | Động cơ quạt nhỏ; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-018` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,8 | Động cơ quạt nhỏ; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-019` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,8; 1; 0,5 | Thang máy gia đình; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha; hệ số nhu cầu thử nghiệm (20261203000001) |
| `lop_phu_tai` | `TẢI-020` | `he_so_cong_suat`, `so_pha`, `he_so_nhu_cau` | 0,95; 1; 1,0 | Bộ sạc có PFC; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha (≤ 7,4 kW); hệ số nhu cầu thử nghiệm (20261203000001) |
| `quy_tac_doi_tuong` | `NHẬN-016` | `tu_khoa_nhan_dien` | hộp kỹ thuật, hộp gen, gen kỹ thuật, trục kỹ thuật, hkt, shaft, riser, technical shaft | Playbook cũ chưa có quy tắc nhận diện hộp kỹ thuật |
| `quy_tac_doi_tuong` | `NHẬN-017` | `tu_khoa_nhan_dien` | cầu thang, thang bộ, lồng thang, stair, stairs, staircase, stairwell | Playbook cũ chưa có quy tắc nhận diện cầu thang |
| `quy_tac_cao_do_lap_dat` | `CDL-OUTLET` | `cao_do_lap_dat_m`, `dung_sai_m`, `rong_m`, `cao_m`, `sau_m` | 0,4; 0,05; 0,086×0,086×0,045 | Ổ cắm chung (thông dụng nhà ở) |
| `quy_tac_cao_do_lap_dat` | `CDL-OUTLET-BEP` | `cao_do_lap_dat_m`, … | 1,1 | Ổ cắm bếp trên mặt bàn bếp |
| `quy_tac_cao_do_lap_dat` | `CDL-SWITCH` | `cao_do_lap_dat_m`, … | 1,25 | Công tắc (thông dụng nhà ở) |
| `quy_tac_cao_do_lap_dat` | `CDL-LIGHT` | `vi_tri_lap`, kích thước | trần; 0,3×0,3×0,08 | Đèn gắn trần |
| `quy_tac_cao_do_lap_dat` | `CDL-JBOX` | `vi_tri_lap`, kích thước | trần; 0,1×0,1×0,06 | Hộp nối trên trần |
| `quy_tac_cao_do_lap_dat` | `CDL-APPLIANCE` | `cao_do_lap_dat_m`, … | 1,5; 0,4×0,3×0,2 | Điểm cấp nguồn thiết bị cố định chung |
| `quy_tac_cao_do_lap_dat` | `CDL-AC` | `cao_do_lap_dat_m`, … | 2,2; 0,8×0,3×0,2 | Dàn lạnh điều hòa treo tường (ĐIỂM-006) |
| `quy_tac_cao_do_lap_dat` | `CDL-WH` | `cao_do_lap_dat_m`, … | 1,8; 0,4×0,4×0,4 | Bình nước nóng (ĐIỂM-007), ngoài vùng ướt |
| `quy_tac_cao_do_lap_dat` | `CDL-PUMP` | `vi_tri_lap`, `cao_do_lap_dat_m` | sàn; 0 | Máy bơm đặt sàn (ĐIỂM-009) |
| `quy_tac_cao_do_lap_dat` | `CDL-ISOLATOR` | `cao_do_lap_dat_m`, … | 1,4; 0,1×0,1×0,06 | Cầu dao cách ly tại thiết bị |

Tổng phần trên: 83 dòng (4 `nguon_cap`, 38 `tham_so_thiet_ke`, 9 `quy_tac_phong`, 20 `lop_phu_tai`, 2 `quy_tac_doi_tuong`, 10 `quy_tac_cao_do_lap_dat`).

### Dữ liệu test pipeline (migration `20261203000001_playbook_mvp_test_data.sql`, 2026-12-03)

Người dùng cho phép giả định số liệu để chạy thử full pipeline (bản test, chưa yêu cầu chính xác). Số
tham khảo IEC 60364-5-52 / IEC 60228 / IEC 60898-1, 61008, 61009, 60947-2, làm tròn; **không** theo hãng.
Khóa bảng có khóa ghép nối bằng `/` (xem `ASSUMPTION_KEYS` trong
`tests/integration/playbook/test_playbook_migration.py`). Danh sách sinh từ DB project test.

Tổng mục này: 456 dòng (4 `tham_so_thiet_ke`, 12 `quy_tac_phan_mach`, 13 `quy_tac_bao_ve_dong_ro`,
11 `quy_tac_vi_tri_tu`, 12 `kich_thuoc_tu_du_kien`, 9 `quy_tac_tuyen_day`, 2 `phuong_phap_lap_dat`,
80 `kha_nang_mang_dong_cap`, 22 `he_so_hieu_chinh_nhiet_do`, 21 `he_so_nhom_mach`, 40 `danh_muc_day_cap`,
86 `thiet_bi_dong_cat`, 96 `tu_phan_phoi`, 6 `ong_luon_day`, 6 `mang_cap`, 36 `phu_kien_tuyen`).
Toàn bộ danh sách: 539 dòng.

| Bảng | Khóa | Cột | Giá trị | Lý do |
|---|---|---|---|---|
| `tham_so_thiet_ke` | `DIEN_TRO_NOI_DAT_RA_OHM` | `gia_tri_so` | 30 | RA điển hình cọc nối đất nhà phố (≤ 30 Ω) |
| `tham_so_thiet_ke` | `HE_SO_DONG_THOI_NHOM_RCD` | `gia_tri_so` | 0,7 | giá trị thử nghiệm; kỹ sư nhập số thật |
| `tham_so_thiet_ke` | `HE_SO_DONG_THOI_TU_TANG` | `gia_tri_so` | 0,8 | giá trị thử nghiệm (nhà phố, 4–10 mạch/tủ); kỹ sư nhập số thật |
| `tham_so_thiet_ke` | `HE_SO_DONG_THOI_TU_TONG` | `gia_tri_so` | 0,7 | giá trị thử nghiệm (nhiều tủ tầng); kỹ sư nhập số thật |
| `quy_tac_phan_mach` | `Bếp điện` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 4; —; C | bếp từ một mạch riêng, dây ≥ 4 mm² |
| `quy_tac_phan_mach` | `Chiếu sáng` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | lighting; không; 12; 1500; 1; 1,5; —; C | mạch đèn ≤ 12 điểm/1,5 kW, dây 1,5 mm² |
| `quy_tac_phan_mach` | `Điều hòa` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 2,5; 16; C | mỗi máy lạnh một mạch, dây ≥ 2,5 mm²; CB ≥ 16 A (V7) |
| `quy_tac_phan_mach` | `Điều khiển` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | lighting; không; 12; 1500; 1; 1,5; —; C | công tắc đi chung mạch đèn |
| `quy_tac_phan_mach` | `Giặt sấy` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 2,5; 16; C | máy giặt/sấy mỗi máy một mạch; CB ≥ 16 A (V7) |
| `quy_tac_phan_mach` | `Máy bơm` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 2,5; 16; C | động cơ bơm một mạch riêng, đường cong C; CB ≥ 16 A (V7) |
| `quy_tac_phan_mach` | `Nguồn phụ trợ` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | socket; không; 6; 1000; 1; 1,5; —; C | nguồn mạng/camera ≤ 6 điểm, công suất nhỏ |
| `quy_tac_phan_mach` | `Nước nóng` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 2,5; —; C | mỗi bình nóng lạnh một mạch, dây ≥ 2,5 mm² |
| `quy_tac_phan_mach` | `Ổ cắm bếp` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | socket; không; 6; 3500; 0,6; 2,5; 16; C | ổ cắm bếp ≤ 6 ổ, CB ≥ 16 A, dây 2,5 mm² |
| `quy_tac_phan_mach` | `Ổ cắm chung` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | socket; không; 8; 3500; 0,6; 2,5; 16; C | mạch ổ cắm ≤ 8 ổ, CB ≥ 16 A, dây 2,5 mm² |
| `quy_tac_phan_mach` | `Sạc xe` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 6; —; C | sạc xe một mạch riêng, dây ≥ 6 mm² |
| `quy_tac_phan_mach` | `Thang máy` | `loai_mach`, `mach_rieng`, `so_diem_toi_da`, `cong_suat_toi_da_w`, `he_so_nhu_cau`, `tiet_dien_pha_toi_thieu_mm2`, `in_toi_thieu_a`, `duong_cong_mac_dinh` | dedicated; có; —; —; 1; 4; —; C | thang máy gia đình một mạch riêng, dây ≥ 4 mm² |
| `quy_tac_bao_ve_dong_ro` | `RCD-CHIEU-SANG` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Chiếu sáng; —; khong; —; —; shared_rccb; 10 | mạch đèn trong phòng khô không bắt buộc RCD |
| `quy_tac_bao_ve_dong_ro` | `RCD-DIEU-KHIEN` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Điều khiển; —; khong; —; —; shared_rccb; 10 | như mạch đèn |
| `quy_tac_bao_ve_dong_ro` | `RCD-GIAT-SAY` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Giặt sấy; —; bat_buoc; 30; A; shared_rccb; 10 | thiết bị khu ướt |
| `quy_tac_bao_ve_dong_ro` | `RCD-KHU-GIAT` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | —; Khu giặt; bat_buoc; 30; A; shared_rccb; 25 | khu ướt |
| `quy_tac_bao_ve_dong_ro` | `RCD-MAC-DINH` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | —; —; khuyen_nghi; 30; A; shared_rccb; 0 | mặc định khuyến nghị RCCB 30 mA dùng chung |
| `quy_tac_bao_ve_dong_ro` | `RCD-MAY-BOM` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Máy bơm; —; bat_buoc; 30; A; shared_rccb; 10 | thiết bị tiếp xúc nước |
| `quy_tac_bao_ve_dong_ro` | `RCD-NGUON-PHU` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Nguồn phụ trợ; —; bat_buoc; 30; A; shared_rccb; 10 | như ổ cắm chung |
| `quy_tac_bao_ve_dong_ro` | `RCD-NUOC-NONG` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Nước nóng; —; bat_buoc; 30; A; per_circuit_rcbo; 20 | bình nóng lạnh dùng RCBO riêng |
| `quy_tac_bao_ve_dong_ro` | `RCD-O-CAM` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Ổ cắm chung; —; bat_buoc; 30; A; shared_rccb; 10 | ổ cắm ≤ 32 A bảo vệ RCD 30 mA (TCVN 7447-4-41 411.3.3) |
| `quy_tac_bao_ve_dong_ro` | `RCD-O-CAM-BEP` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Ổ cắm bếp; —; bat_buoc; 30; A; shared_rccb; 10 | như ổ cắm chung |
| `quy_tac_bao_ve_dong_ro` | `RCD-SAC-XE` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | Sạc xe; —; bat_buoc; 30; A; shared_rccb; 10 | sạc xe dùng RCCB 30 mA loại A (thực tế cần loại B/F hoặc RDC-DD) |
| `quy_tac_bao_ve_dong_ro` | `RCD-SAN-THUONG` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | —; Sân thượng; bat_buoc; 30; A; shared_rccb; 25 | ngoài trời |
| `quy_tac_bao_ve_dong_ro` | `RCD-WC` | `nhom_mach`, `loai_khong_gian`, `muc_yeu_cau`, `idn_ma`, `loai_rcd`, `cach_thuc_hien`, `uu_tien` | —; Nhà vệ sinh; bat_buoc; 30; A; per_circuit_rcbo; 30 | mọi mạch trong nhà vệ sinh có RCD 30 mA (TCVN 7447-7-701) |
| `quy_tac_vi_tri_tu` | `VTT-BEP` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Phòng bếp; có; 3; 0,3 | phạt 3 điểm |
| `quy_tac_vi_tri_tu` | `VTT-CAU-THANG` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Cầu thang; có; 0; 0,3 | vị trí ưu tiên |
| `quy_tac_vi_tri_tu` | `VTT-GARA` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Gara; có; 0; 0,3 | vị trí ưu tiên |
| `quy_tac_vi_tri_tu` | `VTT-GIENG-TROI` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Giếng trời; không; 0; — | không đặt tủ ở giếng trời |
| `quy_tac_vi_tri_tu` | `VTT-HKT` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Hộp kỹ thuật; có; 0; — | vị trí ưu tiên |
| `quy_tac_vi_tri_tu` | `VTT-KHACH` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Phòng khách; có; 1; 0,3 | phạt 1 điểm (thẩm mỹ) |
| `quy_tac_vi_tri_tu` | `VTT-KHU-GIAT` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Khu giặt; có; 4; 0,3 | phạt 4 điểm |
| `quy_tac_vi_tri_tu` | `VTT-NGU` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Phòng ngủ; có; 5; 0,3 | phạt 5 điểm |
| `quy_tac_vi_tri_tu` | `VTT-PHONG-THO` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Phòng thờ; không; 0; — | không đặt tủ trong phòng thờ |
| `quy_tac_vi_tri_tu` | `VTT-SAN-THUONG` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Sân thượng; không; 0; — | không đặt tủ ngoài trời |
| `quy_tac_vi_tri_tu` | `VTT-WC` | `loai_khong_gian`, `cho_phep`, `diem_phat`, `khoang_cach_toi_thieu_cua_m` | Nhà vệ sinh; không; 0; — | không đặt tủ trong nhà vệ sinh |
| `kich_thuoc_tu_du_kien` | `main/1/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,4; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `main/1/surface` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,4; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `main/3/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,55; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `main/3/surface` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,55; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `storey/1/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,29; 0,25; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `storey/1/surface` | `rong_m`, `cao_m`, `sau_m` | 0,29; 0,25; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `storey/3/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,25; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `storey/3/surface` | `rong_m`, `cao_m`, `sau_m` | 0,4; 0,25; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `sub/1/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,2; 0,22; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `sub/1/surface` | `rong_m`, `cao_m`, `sau_m` | 0,2; 0,22; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `sub/3/recessed` | `rong_m`, `cao_m`, `sau_m` | 0,29; 0,25; 0,095 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `kich_thuoc_tu_du_kien` | `sub/3/surface` | `rong_m`, `cao_m`, `sau_m` | 0,29; 0,25; 0,11 | kích thước tủ nhựa/tôn mô đun thông dụng |
| `quy_tac_tuyen_day` | `ceiling` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 1; 35 | hệ số chi phí 1,0; không gian trần 35 °C |
| `quy_tac_tuyen_day` | `device_entry` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 1; 30 | hệ số chi phí 1,0; 30 °C |
| `quy_tac_tuyen_day` | `floor_screed` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 3; 30 | hệ số chi phí 3,0; 30 °C |
| `quy_tac_tuyen_day` | `panel_entry` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 1; 30 | hệ số chi phí 1,0; 30 °C |
| `quy_tac_tuyen_day` | `shaft` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 1,2; 35 | hệ số chi phí 1,2; trục kín 35 °C |
| `quy_tac_tuyen_day` | `space:Giếng trời` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 3; — | tăng chi phí đi qua giếng trời ×3 |
| `quy_tac_tuyen_day` | `space:Nhà vệ sinh` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 2; — | tăng chi phí đi qua nhà vệ sinh ×2 |
| `quy_tac_tuyen_day` | `wall_chase` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 1,5; 30 | hệ số chi phí 1,5; 30 °C |
| `quy_tac_tuyen_day` | `wall_horizontal` | `cho_phep`, `he_so_chi_phi`, `nhiet_do_moi_truong_c` | có; 2; 30 | hệ số chi phí 2,0; 30 °C |
| `phuong_phap_lap_dat` | `B1` | `kieu_ong_mang` | conduit, trunking, none | gộp mọi tuyến ống/hộp vào B1 (bỏ qua A1 tường cách nhiệt) |
| `phuong_phap_lap_dat` | `E` | `kieu_ong_mang` | tray | mọi đoạn đi máng dùng phương pháp E |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/1.5` | `iz_a` | 17,5 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/10` | `iz_a` | 57 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/16` | `iz_a` | 76 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/2.5` | `iz_a` | 24 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/25` | `iz_a` | 101 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/35` | `iz_a` | 125 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/4` | `iz_a` | 32 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/50` | `iz_a` | 151 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/6` | `iz_a` | 41 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/B1/70` | `iz_a` | 192 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/1.5` | `iz_a` | 22 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/10` | `iz_a` | 70 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/16` | `iz_a` | 94 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/2.5` | `iz_a` | 30 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/25` | `iz_a` | 119 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/35` | `iz_a` | 148 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/4` | `iz_a` | 40 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/50` | `iz_a` | 180 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/6` | `iz_a` | 51 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/2/E/70` | `iz_a` | 232 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/1.5` | `iz_a` | 15,5 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/10` | `iz_a` | 50 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/16` | `iz_a` | 68 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/2.5` | `iz_a` | 21 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/25` | `iz_a` | 89 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/35` | `iz_a` | 110 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/4` | `iz_a` | 28 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/50` | `iz_a` | 134 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/6` | `iz_a` | 36 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/B1/70` | `iz_a` | 171 | IEC 60364-5-52 bảng B.52.4 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/1.5` | `iz_a` | 18,5 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/10` | `iz_a` | 60 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/16` | `iz_a` | 80 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/2.5` | `iz_a` | 25 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/25` | `iz_a` | 101 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/35` | `iz_a` | 126 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/4` | `iz_a` | 34 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/50` | `iz_a` | 153 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/6` | `iz_a` | 43 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/PVC/3/E/70` | `iz_a` | 196 | IEC 60364-5-52 bảng B.52.10 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/1.5` | `iz_a` | 23 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/10` | `iz_a` | 75 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/16` | `iz_a` | 100 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/2.5` | `iz_a` | 31 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/25` | `iz_a` | 133 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/35` | `iz_a` | 164 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/4` | `iz_a` | 42 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/50` | `iz_a` | 198 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/6` | `iz_a` | 54 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/B1/70` | `iz_a` | 253 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/1.5` | `iz_a` | 26 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/10` | `iz_a` | 86 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/16` | `iz_a` | 115 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/2.5` | `iz_a` | 36 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/25` | `iz_a` | 149 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/35` | `iz_a` | 185 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/4` | `iz_a` | 49 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/50` | `iz_a` | 225 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/6` | `iz_a` | 63 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/2/E/70` | `iz_a` | 289 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/1.5` | `iz_a` | 20 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/10` | `iz_a` | 66 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/16` | `iz_a` | 88 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/2.5` | `iz_a` | 28 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/25` | `iz_a` | 117 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/35` | `iz_a` | 144 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/4` | `iz_a` | 37 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/50` | `iz_a` | 175 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/6` | `iz_a` | 48 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/B1/70` | `iz_a` | 222 | IEC 60364-5-52 bảng B.52.5 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/1.5` | `iz_a` | 23 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/10` | `iz_a` | 75 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/16` | `iz_a` | 100 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/2.5` | `iz_a` | 32 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/25` | `iz_a` | 127 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/35` | `iz_a` | 158 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/4` | `iz_a` | 42 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/50` | `iz_a` | 192 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/6` | `iz_a` | 54 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `kha_nang_mang_dong_cap` | `Cu/XLPE/3/E/70` | `iz_a` | 246 | IEC 60364-5-52 bảng B.52.12 (làm tròn) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/10` | `he_so` | 1,22 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/15` | `he_so` | 1,17 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/20` | `he_so` | 1,12 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/25` | `he_so` | 1,06 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/30` | `he_so` | 1 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/35` | `he_so` | 0,94 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/40` | `he_so` | 0,87 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/45` | `he_so` | 0,79 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/50` | `he_so` | 0,71 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/55` | `he_so` | 0,61 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `PVC/khong_khi/60` | `he_so` | 0,5 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/10` | `he_so` | 1,15 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/15` | `he_so` | 1,12 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/20` | `he_so` | 1,08 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/25` | `he_so` | 1,04 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/30` | `he_so` | 1 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/35` | `he_so` | 0,96 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/40` | `he_so` | 0,91 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/45` | `he_so` | 0,87 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/50` | `he_so` | 0,82 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/55` | `he_so` | 0,76 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_hieu_chinh_nhiet_do` | `XLPE/khong_khi/60` | `he_so` | 0,71 | IEC 60364-5-52 bảng B.52.14 (không khí) |
| `he_so_nhom_mach` | `bo_chung_ong/1` | `he_so` | 1 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/12` | `he_so` | 0,45 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/16` | `he_so` | 0,41 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/2` | `he_so` | 0,8 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/20` | `he_so` | 0,38 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/3` | `he_so` | 0,7 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/4` | `he_so` | 0,65 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/5` | `he_so` | 0,6 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/6` | `he_so` | 0,57 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/7` | `he_so` | 0,54 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/8` | `he_so` | 0,52 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `bo_chung_ong/9` | `he_so` | 0,5 | IEC 60364-5-52 bảng B.52.17 (bo_chung_ong) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/1` | `he_so` | 1 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/2` | `he_so` | 0,88 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/3` | `he_so` | 0,82 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/4` | `he_so` | 0,77 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/5` | `he_so` | 0,75 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/6` | `he_so` | 0,73 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/7` | `he_so` | 0,73 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/8` | `he_so` | 0,72 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `he_so_nhom_mach` | `mot_lop_tren_mang/9` | `he_so` | 0,72 | IEC 60364-5-52 bảng B.52.17 (mot_lop_tren_mang) |
| `danh_muc_day_cap` | `DÂY-CU-1_5-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 3; 12,1; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-1_5-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 9,5; 12,1; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-1_5-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 3; 12,1; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-1_5-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 9,5; 12,1; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-10-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 6; 1,83; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-10-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 16; 1,83; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-10-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 6; 1,83; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-10-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 16; 1,83; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-16-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 7; 1,15; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-16-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 18,5; 1,15; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-16-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 7; 1,15; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-16-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 18,5; 1,15; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-2_5-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 3,6; 7,41; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-2_5-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 10,5; 7,41; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-2_5-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 3,6; 7,41; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-2_5-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 10,5; 7,41; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-25-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 8,6; 0,727; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-25-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 23; 0,727; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-25-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 8,6; 0,727; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-25-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 23; 0,727; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-35-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 9,6; 0,524; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-35-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 26; 0,524; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-35-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 9,6; 0,524; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-35-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 26; 0,524; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-4-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 4,2; 4,61; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-4-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 12; 4,61; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-4-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 4,2; 4,61; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-4-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 12; 4,61; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-50-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 11,2; 0,387; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-50-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 30; 0,387; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-50-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 11,2; 0,387; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-50-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 30; 0,387; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-6-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 4,8; 3,08; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-6-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 13,5; 3,08; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-6-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 4,8; 3,08; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-6-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 13,5; 3,08; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-70-LIÊN KẾT-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 13; 0,268; 90; 143; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-70-LIÊN KẾT-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 34; 0,268; 90; 143; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-70-NHỰA-ĐƠN` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 1; 13; 0,268; 70; 115; 450/750 V | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `danh_muc_day_cap` | `DÂY-CU-70-NHỰA-NHIỀU` | `so_loi`, `duong_kinh_ngoai_mm`, `r20_ohm_km`, `nhiet_do_lam_viec_max_c`, `he_so_k`, `dien_ap_danh_dinh` | 3; 34; 0,268; 70; 115; 0,6/1 kV | R20 theo IEC 60228; đường kính ngoài, số lõi, k điển hình (không theo hãng) |
| `thiet_bi_dong_cat` | `ISOLATOR-2P` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-2P-100A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-2P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-2P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-2P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-2P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P-100A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `ISOLATOR-4P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 60947-3 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-50A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-1P-6A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-50A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 40000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-2P-6A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; —; —; 230; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-50A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-3P-6A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 25000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-50A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 40000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCB-4P-6A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; 10; —; 15000; —; —; 400; IEC 60898-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-2P-100A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 25; 130; 300000; —; —; 230; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-2P-125A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 25; 162,5; 300000; —; —; 230; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-2P-160A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 25; 208; 300000; —; —; 230; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-2P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 25; 81,9; 300000; —; —; 230; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-2P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 3; 25; 104; 300000; —; —; 230; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-3P-100A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 5; 25; 130; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-3P-125A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 5; 25; 162,5; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-3P-160A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 5; 25; 208; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-3P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 5; 25; 81,9; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-3P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 5; 25; 104; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-4P-100A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 6; 25; 130; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-4P-125A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 6; 25; 162,5; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-4P-160A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 6; 25; 208; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-4P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 6; 25; 81,9; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `MCCB-4P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 6; 25; 104; 300000; —; —; 400; IEC 60947-2 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `METER-2P` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 230; IEC 62053-21 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 15000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-1P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 1; 10; —; 40000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-10A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-16A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 15000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-20A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-32A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 25000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCBO-2P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; 10; —; 40000; 30; A; 230; IEC 61009-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-2P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; 30; A; 230; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-2P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; 30; A; 230; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-2P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; 30; A; 230; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-2P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; 30; A; 230; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-4P-25A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; 30; A; 400; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-4P-40A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; 30; A; 400; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-4P-63A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; 30; A; 400; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `RCCB-4P-80A` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; 30; A; 400; IEC 61008-1 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `SPD-2P` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 2; —; —; —; —; —; 230; IEC 61643-11 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `thiet_bi_dong_cat` | `SPD-4P` | `so_mo_dun`, `kha_nang_cat_ka`, `i2_a`, `i2t_cho_qua_a2s`, `dong_ro_ma`, `loai_rcd`, `dien_ap_dinh_muc_v`, `tieu_chuan` | 4; —; —; —; —; —; 400; IEC 61643-11 | số mô đun, Icu (MCB/RCBO 10 kA, MCCB 25 kA), I2 = 1,3·In (MCCB), I²t cấp 3 rút gọn, RCD 30 mA loại A — không theo hãng |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-48Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 550; 95; IP40 | tủ tổng 48 mô đun (4 hàng × 12) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-100A-48Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 550; 110; IP40 | tủ tổng 48 mô đun (4 hàng × 12) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-40A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-63A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-1P-80A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-48Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 550; 95; IP40 | tủ tổng 48 mô đun (4 hàng × 12) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-100A-48Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 550; 110; IP40 | tủ tổng 48 mô đun (4 hàng × 12) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-40A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-63A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-36Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-CHÍNH-3P-80A-36Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-PHỤ-1P-25A-6Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 180; 220; 95; IP40 | tủ phụ 6 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-1P-25A-6Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 180; 220; 110; IP40 | tủ phụ 6 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-1P-40A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ phụ 12 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-1P-40A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | tủ phụ 12 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-3P-25A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ phụ 3 pha 12 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-3P-25A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | tủ phụ 3 pha 12 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-3P-40A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ phụ 3 pha 18 mô đun |
| `tu_phan_phoi` | `TỦ-PHỤ-3P-40A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | tủ phụ 3 pha 18 mô đun |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-25A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-40A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-1P-63A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-25A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-40A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-12Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-12Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-18Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 400; 250; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-18Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 400; 250; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-24Ô` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | recessed; 290; 400; 95; IP40 | tủ âm tường, 12/18 mô đun mỗi hàng, kích thước điển hình (không theo hãng) |
| `tu_phan_phoi` | `TỦ-TẦNG-3P-63A-24Ô-NỔI` | `kieu_lap_dat`, `rong_mm`, `cao_mm`, `sau_mm`, `cap_bao_ve_ip` | surface; 290; 400; 110; IP40 | bản lắp nổi của tủ cùng mô đun, sâu 110 mm |
| `ong_luon_day` | `ONG-PVC-D16` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 16; 12,2 | ống PVC cứng, đường kính trong điển hình |
| `ong_luon_day` | `ONG-PVC-D20` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 20; 15,8 | ống PVC cứng, đường kính trong điển hình |
| `ong_luon_day` | `ONG-PVC-D25` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 25; 20,6 | ống PVC cứng, đường kính trong điển hình |
| `ong_luon_day` | `ONG-PVC-D32` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 32; 26,6 | ống PVC cứng, đường kính trong điển hình |
| `ong_luon_day` | `ONG-PVC-D40` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 40; 34,4 | ống PVC cứng, đường kính trong điển hình |
| `ong_luon_day` | `ONG-PVC-D50` | `duong_kinh_ngoai_mm`, `duong_kinh_trong_mm` | 50; 43,2 | ống PVC cứng, đường kính trong điển hình |
| `mang_cap` | `MANG-TRAY-100x50` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | tray; 100; 50; 4000 | diện tích hữu ích = 80 % tiết diện |
| `mang_cap` | `MANG-TRAY-200x50` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | tray; 200; 50; 8000 | diện tích hữu ích = 80 % tiết diện |
| `mang_cap` | `MANG-TRAY-300x75` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | tray; 300; 75; 18000 | diện tích hữu ích = 80 % tiết diện |
| `mang_cap` | `MANG-TRUNKING-100x50` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | trunking; 100; 50; 4000 | diện tích hữu ích = 80 % tiết diện |
| `mang_cap` | `MANG-TRUNKING-40x20` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | trunking; 40; 20; 640 | diện tích hữu ích = 80 % tiết diện |
| `mang_cap` | `MANG-TRUNKING-60x40` | `loai`, `rong_mm`, `cao_mm`, `dien_tich_huu_ich_mm2` | trunking; 60; 40; 1920 | diện tích hữu ích = 80 % tiết diện |
| `phu_kien_tuyen` | `PK-CO-MANG-TRAY-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRAY-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-MANG-TRAY-200x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRAY-200x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-MANG-TRAY-300x75` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRAY-300x75; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-MANG-TRUNKING-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRUNKING-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-MANG-TRUNKING-40x20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRUNKING-40x20; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-MANG-TRUNKING-60x40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; MANG-TRUNKING-60x40; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D16` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D16; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D20; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D25` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D25; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D32` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D32; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D40; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-CO-ONG-PVC-D50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | co 90°; ONG-PVC-D50; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D16` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D16; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D20; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D25` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D25; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D32` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D32; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D40; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-KEP-ONG-PVC-D50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | kẹp ống; ONG-PVC-D50; 1,7 | định mức 1 kẹp mỗi 0,6 m |
| `phu_kien_tuyen` | `PK-TE-MANG-TRAY-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRAY-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-MANG-TRAY-200x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRAY-200x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-MANG-TRAY-300x75` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRAY-300x75; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-MANG-TRUNKING-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRUNKING-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-MANG-TRUNKING-40x20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRUNKING-40x20; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-MANG-TRUNKING-60x40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; MANG-TRUNKING-60x40; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D16` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D16; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D20; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D25` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D25; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D32` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D32; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D40; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-TE-ONG-PVC-D50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | tê; ONG-PVC-D50; — | phụ kiện ống PVC cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRAY-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRAY-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRAY-200x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRAY-200x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRAY-300x75` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRAY-300x75; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRUNKING-100x50` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRUNKING-100x50; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRUNKING-40x20` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRUNKING-40x20; — | phụ kiện máng cùng cỡ |
| `phu_kien_tuyen` | `PK-THAP-MANG-TRUNKING-60x40` | `loai`, `kich_thuoc_tham_chieu`, `dinh_muc_so` | thập; MANG-TRUNKING-60x40; — | phụ kiện máng cùng cỡ |

## Phiếu khảo sát (F036, migration `20261208000000_questionnaire_survey.sql`)

Nội dung mục phiếu (`muc_khao_sat`) chép nguyên văn `Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx` → `'Tham khảo'`. Mọi dòng còn lại là giả định MVP (`'Cần xác minh'`), kỹ sư phải rà:

| Bảng | Khóa | Cột | Giá trị | Lý do |
|---|---|---|---|---|
| `lop_phu_tai` | `TẢI-022`..`TẢI-029` | toàn dòng | máy rửa bát, máy lọc nước, bồn cầu thông minh, đèn sưởi, gương LED, cửa cuốn, cổng tự động, rèm tự động; 1 pha | thiết bị phiếu hỏi mà playbook cũ chưa có |
| `quy_tac_dien_san` | `ĐS-001`..`ĐS-151` | từ khóa, cách điền, mức độ | xem migration | tên phần tử/phòng IFC thường gặp (Revit, tiếng Việt/Anh) |

Giá trị công suất trong `lua_chon_khao_sat` (từng lựa chọn liệt kê ở mục cuối file):

- `P.dieu_hoa_cong_suat`: 9000 BTU 800 W ≤15 m²; 12000 1100 W ≤20 m²; 18000 1700 W ≤30 m²; 24000 2300 W ≤40 m² — công suất điện điển hình máy 1 chiều; ~600 BTU/m².
- `P.binh_nong_lanh`: gián tiếp 2500 W; trực tiếp 3500 W; heat pump 1500 W — thiết bị phổ biến.
- `KS.3_2.cong_suat_bom_*`: 0,5/0,75/1/1,5/2 HP → 370/550/750/1100/1500 W — quy đổi 1 HP ≈ 746 W.
- `P.thiet_bi_khac`: xem migration (bếp từ 4000 W, lò nướng 2500 W, …) — giá trị trong khoảng `lop_phu_tai`.

## Chiếu sáng, điểm chờ, slot bố trí (F038–F040, migration `20261210000000`..`20261210000002`)

Chưa có số liệu đã kiểm chứng (quyết định U1 sprint 3, 2026-12-08). Tham chiếu: TCVN 7114-1:2008 (độ rọi), QCVN 09:2017/BXD (LPD). Kỹ sư phải rà:

| Bảng | Khóa | Cột | Giá trị | Lý do |
|---|---|---|---|---|
| `den_chieu_sang` | `DEN-DL-9W` | `cong_suat_w`, `quang_thong_lm`, `ty_le_khoang_cach_max` | 9 W; 900 lm; 1,5 | downlight LED ~100 lm/W |
| `den_chieu_sang` | `DEN-DL-12W` | `cong_suat_w`, `quang_thong_lm`, `ty_le_khoang_cach_max` | 12 W; 1200 lm; 1,5 | downlight LED ~100 lm/W |
| `den_chieu_sang` | `DEN-OP-18W` | `cong_suat_w`, `quang_thong_lm`, `ty_le_khoang_cach_max` | 18 W; 1800 lm; 1,5 | ốp trần LED ~100 lm/W |
| `he_so_su_dung_den` | `truc_tiep_rong@0.6` | `he_so_su_dung` | 0,43 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@0.8` | `he_so_su_dung` | 0,52 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@1.0` | `he_so_su_dung` | 0,58 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@1.25` | `he_so_su_dung` | 0,64 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@1.5` | `he_so_su_dung` | 0,68 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@2.0` | `he_so_su_dung` | 0,74 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@2.5` | `he_so_su_dung` | 0,78 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@3.0` | `he_so_su_dung` | 0,81 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@4.0` | `he_so_su_dung` | 0,85 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `he_so_su_dung_den` | `truc_tiep_rong@5.0` | `he_so_su_dung` | 0,87 | bảng U điển hình, phản xạ 0,7/0,5/0,2 |
| `tieu_chuan_chieu_sang` | `CS-KHONG-CHIEU-SANG` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 0 lux | bể, mái, hộp kỹ thuật |
| `tieu_chuan_chieu_sang` | `CS-BAN-CONG` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 50 lux trên sàn; MF 0,7; LPD 5 | ban công/sân |
| `tieu_chuan_chieu_sang` | `CS-WC` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux trên sàn; MF 0,7; LPD 7 | vệ sinh |
| `tieu_chuan_chieu_sang` | `CS-BEP` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 200 lux @0,85 m; LPD 9; DEN-DL-12W | bếp/ăn |
| `tieu_chuan_chieu_sang` | `CS-NGU` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux @0,75 m; LPD 7 | phòng ngủ |
| `tieu_chuan_chieu_sang` | `CS-KHACH` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 150 lux @0,75 m; LPD 8; DEN-DL-12W | phòng khách |
| `tieu_chuan_chieu_sang` | `CS-THO` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux; LPD 7 | phòng thờ |
| `tieu_chuan_chieu_sang` | `CS-GIAO-THONG` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux trên sàn; LPD 5 | cầu thang/hành lang/sảnh |
| `tieu_chuan_chieu_sang` | `CS-LAM-VIEC` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 300 lux @0,75 m; LPD 10; DEN-OP-18W | làm việc/học |
| `tieu_chuan_chieu_sang` | `CS-KHO` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux trên sàn; LPD 5 | kho/gara/giặt |
| `tieu_chuan_chieu_sang` | `CS-MAC-DINH` | `do_roi_lux`, `do_cao_mat_lam_viec_m`, `he_so_suy_giam`, `mat_do_cong_suat_max_w_m2`, `ma_den` | 100 lux @0,75 m; LPD 7 | phòng không nhận diện được |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-AC` | `cao_do_lap_dat_m` | junction_box ĐIỂM-006 tường 2,2 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-WH` | `cao_do_lap_dat_m` | junction_box ĐIỂM-007 tường 1,8 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-HOB` | `cao_do_lap_dat_m` | junction_box ĐIỂM-008 tường 0,6 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-PUMP` | `cao_do_lap_dat_m` | junction_box ĐIỂM-009 tường 0,4 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-WASH` | `cao_do_lap_dat_m` | junction_box ĐIỂM-010 tường 1,2 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-DRY` | `cao_do_lap_dat_m` | junction_box ĐIỂM-011 tường 1,2 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-NET` | `cao_do_lap_dat_m` | junction_box ĐIỂM-012 tường 0,4 m | điểm chờ thiết bị cố định (F039) |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-EV` | `cao_do_lap_dat_m` | junction_box ĐIỂM-013 tường 1,2 m | điểm chờ thiết bị cố định (F039) |
| `tham_so_thiet_ke` | `BO_TRI_CONG_TAC_CACH_MEP_CUA_M` | `gia_tri_so` | 0,2 m | tâm công tắc cách mép cửa (F040) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_BUOC_M` | `gia_tri_so` | 1,5 m | bước slot ổ cắm dọc tường (F040) |
| `tham_so_thiet_ke` | `BO_TRI_CACH_GOC_M` | `gia_tri_so` | 0,3 m | slot ổ cắm cách góc/mép cửa (F040) |
| `den_chieu_sang` | `DEN-DL-9W`, `DEN-DL-12W`, `DEN-OP-18W` | `ma_lop_dau_cuoi` | `ĐIỂM-001` | đèn trần → "Điểm đèn trần", nhóm mạch Chiếu sáng, `TẢI-001` (F041, migration `20261211000000`) |
| `den_chieu_sang` | `DEN-DL-9W` | `kieu_lap`, `duong_kinh_m`, `chieu_cao_m` | âm trần; 0,11 m; 0,05 m | chỉ để vẽ 3D (M18, migration `20261218000000`) |
| `den_chieu_sang` | `DEN-DL-12W` | `kieu_lap`, `duong_kinh_m`, `chieu_cao_m` | âm trần; 0,14 m; 0,05 m | chỉ để vẽ 3D (M18) |
| `den_chieu_sang` | `DEN-OP-18W` | `kieu_lap`, `duong_kinh_m`, `chieu_cao_m` | ốp trần; 0,30 m; 0,04 m | chỉ để vẽ 3D (M18) |

## Ổ cắm theo nội thất (F045, migration `20261213000000_outlet_furniture_rules.sql`, 2026-12-11)

Quyết định người dùng 2026-12-11: ổ chung cao 0,4 m; ổ WC chống nước 3 cực theo QCVN 12:2014/BXD; cách chậu rửa 0,6 m, cách bếp nấu 0,5 m (thông lệ VN). Đối chiếu bản vẽ điện `1. DIEN_NUOC.dwg` của ctr.ifc.

| Giá trị | Trạng thái | Nguồn / lý do |
|---|---|---|
| `BO_TRI_O_CAM_CACH_CHAU_RUA_M` = 0,6 | Cần xác minh | thông lệ VN (người dùng chọn) |
| `BO_TRI_O_CAM_CACH_BEP_NAU_M` = 0,5 | Cần xác minh | thông lệ VN (người dùng chọn) |
| `BO_TRI_O_CAM_VUNG_2_M` = 0,6 | Tham khảo | QCVN 12:2014/BXD 2.10.2 (vùng 2 quanh bồn tắm) |
| `BO_TRI_O_CAM_VUNG_1_SEN_M` = 1,2 | Tham khảo | TCVN 7447-7-701:2011 (sen không khay); IFC không cho biết khay → coi là không khay |
| `BO_TRI_O_CAM_MAN_CHE_DUOI_M` = 1,5 | Tham khảo | QCVN 12:2014/BXD: ổ thấp hơn 1,5 m có màn che |
| `BO_TRI_O_CAM_SAT_TUONG_M` = 0,4 | Cần xác minh | khoảng chặn ổ đặt sau nội thất (từ F046 không còn dùng để tìm tường tựa) |
| `BO_TRI_O_CAM_DICH_TOI_DA_M` = 1,0 | Cần xác minh | dịch ổ tối đa khỏi điểm neo |
| `BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M` = 1,2 | Cần xác minh | F046: khe tối đa nội thất – mặt tường để đặt ổ theo nội thất (kệ TV ctr.ifc cách tường ~1,0 m); `SAT_TUONG` 0,4 m chỉ còn chặn ổ sau nội thất |
| Ổ đầu giường 0,65 m hai bên, ổ mặt bếp 1,2 m, hút mùi 1,7 m, bàn thờ 1,4 m, lavabo 1,2 m, tủ lạnh 0,4 m | Cần xác minh | bản vẽ ctr.ifc |
| Số ổ mục tiêu: ngủ 4, khách 6, bếp 6, thờ 3, WC 1, hành lang 1, mặc định 2 | Cần xác minh | bản vẽ ctr.ifc, TCVN 9206:2012 mục 9 |
| Ổ WC/ban công/gara cao 1,2 m, chống nước | Cần xác minh | thông lệ VN |

## Điều hòa, bình nóng lạnh, quạt hút (F051, migration `20261216000000_appliance_placement_rules.sql`, 2026-12-15)

| Giá trị | Trạng thái | Nguồn / lý do |
|---|---|---|
| `BO_TRI_VUNG_AM_CAO_M` = 2,25 | Tham khảo | TCVN 7447-7-701:2011, giới hạn trên vùng 1/2 |
| Bình nóng lạnh: tâm 1,8 m; cách hai bên 0,1 m, trần 0,15 m, trống trước 0,4 m; không trên cửa đi/bồn cầu | Cần xác minh | thông lệ lắp đặt |
| Bình nóng lạnh WC nhỏ: tâm 2,45 m (đáy 2,25 m), cách trần 0,05 m | Cần xác minh | người dùng chọn 2026-12-15 |
| Điều hòa: tâm 2,2 m; cách hai bên 0,15 m, trần 0,1 m; trống trước 1,5 m; hai máy cách ≥ 2,0 m | Cần xác minh | hướng dẫn lắp dàn lạnh treo tường thông dụng |
| Quạt hút âm trần: cách tường 0,15 m, cách đèn 0,4 m; khối 300×300×200 mm | Cần xác minh | quạt âm trần thông dụng |
| Quạt hút gắn tường: tâm 2,45 m, chỉ tường ngoài, cách trần 0,05 m | Cần xác minh | đáy quạt trên vùng khu tắm |
| Điểm chờ cách mép máy 0,1 m | Cần xác minh | không bị thân máy che |
| ĐIỂM-015 quạt hút đi chung nhóm mạch "Chiếu sáng" | Cần xác minh | quạt công suất nhỏ; WC vẫn có RCD theo `RCD-WC` |

## Bốn engine một lượt chạy (M12–M15, migration `20261217000000_one_run_engines.sql`, 2026-12-16)

Mọi dòng `Cần xác minh`. Quyết định người dùng 2026-12-16: công tắc WC ngoài cửa; đảo chiều chỉ cầu thang; bình nóng lạnh có loại công tắc riêng; dàn nóng liên kết dàn lạnh.

| Bảng | Khóa | Giá trị | Lý do |
|---|---|---|---|
| `tham_so_thiet_ke` | `BO_TRI_GAN_PHONG_TOI_DA_M` | 3.0 m — Thiết bị IFC nằm ngoài mọi phòng: gán phòng cùng tầng gần nhất trong khoảng này | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_TREN_MEP_CUA_M` | 0.1 m — Điểm cấp điện rèm/cửa cuốn cao hơn mép trên cửa | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_DEN_CACH_VACH_M` | 0.3 m — Tâm đèn cách vách ngăn trong phòng tối thiểu | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `THONG_TANG_DIEN_TICH_TOI_THIEU_M2` | 0.5 m² — Lỗ sàn từ mức này coi là thông tầng, không đặt thiết bị gắn trần | lớn hơn hộp gen nhà phố, nhỏ hơn thông tầng/giếng trời (M19, migration `20261219000000`) |
| `tham_so_thiet_ke` | `TU_DON_SO_TANG_TOI_DA` | 2 tầng — Số tầng có tải tối đa để dùng một tủ | người dùng chọn 2026-12-18, không có nguồn tiêu chuẩn (M20, migration `20261220000000`) |
| `tham_so_thiet_ke` | `TU_DON_SO_MACH_TOI_DA` | 18 mạch — Số mạch tối đa (không tính dự phòng) để dùng một tủ | như trên |
| `tham_so_thiet_ke` | `TU_TANG_SO_MACH_TOI_THIEU` | 4 mạch — Tầng có từ mức này mới có tủ riêng | như trên |
| `tham_so_thiet_ke` | `CONG_SUAT_O_CAM_DON_W` | 144 W — ổ cắm đơn chưa có công suất | người dùng chọn 2026-12-18 (M20, migration `20261221000000`) |
| `tham_so_thiet_ke` | `CONG_SUAT_O_CAM_DOI_W` | 300 W — ổ cắm đôi chưa có công suất | như trên |
| `quy_tac_doi_tuong` | `NHẬN-021`…`NHẬN-029` | từ khóa tên phòng: WC, khu giặt, sân thượng, giếng trời, phòng thờ, gara, bếp, phòng ngủ, phòng khách | từ khóa thường gặp, do Agent đặt (M20, migration `20261220000000`) |
| `tham_so_thiet_ke` | `CHIEU_SANG_DEN_TOI_DA_MOI_NHOM` | 6 đèn — Quá số đèn này thì chia nhóm công tắc theo hàng song song cửa sổ | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_CONG_TAC_DICH_TOI_DA_M` | 1.5 m — Dịch công tắc ra xa mép cửa tối đa khi bị chặn | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_CONG_TAC_CACH_NHAU_M` | 0.1 m — Khoảng cách tâm hai mặt công tắc/ổ cắm cùng cao độ | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_CONG_TAC_CACH_GOC_M` | 0.1 m — Tâm công tắc cách góc tường tối thiểu | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `BO_TRI_LOI_MO_TOI_THIEU_M` | 0.7 m — Đoạn biên phòng không có tường dài từ mức này coi là lối mở | thông lệ thiết kế nhà ở |
| `tham_so_thiet_ke` | `DIEU_HOA_TY_LE_CS_DAN_LANH_PCT` | 5 % — Phần công suất bộ điều hòa thuộc dàn lạnh; phần còn lại thuộc dàn nóng | dàn lạnh chỉ có quạt và mạch điều khiển |
| `nhan_dien_noi_that` | `NT-TEC-NUOC` | Téc/bể nước | mốc đặt đầu chờ máy bơm |
| `lop_dau_cuoi` | `ĐIỂM-016` | Ổ cắm lò nướng: TẢI-009, nhóm mạch Bếp điện, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-017` | Ổ cắm máy hút mùi: TẢI-013, nhóm mạch Ổ cắm bếp, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-018` | Ổ cắm tủ lạnh: TẢI-014, nhóm mạch Ổ cắm bếp, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-019` | Ổ cắm máy rửa bát: TẢI-022, nhóm mạch Bếp điện, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-020` | Ổ cắm máy lọc nước: TẢI-023, nhóm mạch Ổ cắm bếp, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-021` | Ổ cắm bồn cầu thông minh: TẢI-024, nhóm mạch Nguồn phụ trợ, Ổ cắm chống nước | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-022` | Cấp điện đèn sưởi: TẢI-025, nhóm mạch Nguồn phụ trợ, Đấu cố định | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-023` | Cấp điện gương LED: TẢI-026, nhóm mạch Chiếu sáng, Đấu cố định | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-024` | Cấp điện cửa cuốn: TẢI-027, nhóm mạch Nguồn phụ trợ, Đấu cố định | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-025` | Cấp điện cổng tự động: TẢI-028, nhóm mạch Nguồn phụ trợ, Đấu cố định | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-026` | Ổ cắm rèm tự động: TẢI-029, nhóm mạch Nguồn phụ trợ, Ổ cắm | nhóm mạch theo công suất và khu vực dùng |
| `lop_dau_cuoi` | `ĐIỂM-027` | Cấp điện dàn nóng: TẢI-006, nhóm mạch Điều hòa, Đấu cố định | nhóm mạch theo công suất và khu vực dùng |
| `quy_tac_doi_tuong` | `NHẬN-019` | đèn sưởi | tên thiết bị thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-020` | dàn nóng | tên thiết bị thường gặp |
| `quy_tac_cao_do_lap_dat` | `CDL-SUOI` | cao 2.4 m, khối 0.4×0.25×0.15 m | đèn sưởi 400×250×150 mm, đáy trên vùng khu tắm |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-SUOI` | cao 2.4 m, khối 0.1×0.1×0.06 m | điểm chờ cạnh đèn sưởi |
| `quy_tac_cao_do_lap_dat` | `CDL-ODU` | cao 0.4 m, khối 0.8×0.6×0.3 m | dàn nóng 800×600×300 mm, kê cao 0,1 m |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-ODU` | cao 0.4 m, khối 0.1×0.1×0.06 m | điểm chờ cạnh dàn nóng |
| `quy_tac_dat_thiet_bi` | `DTB-SUOI` | Đèn sưởi: cao 2.4 m, cách bên 0.1 m, trống trước 0.4 m, cách cùng loại 1.0 m | đáy đèn sưởi trên vùng khu tắm, gần sen nhất |
| `quy_tac_dat_thiet_bi` | `DTB-DN-SAN` | Dàn nóng: cao 0.4 m, cách bên 0.2 m, trống trước 0.6 m, cách cùng loại 1.0 m | dàn nóng kê sàn sát tường, trống 0,6 m phía trước để thổi gió |
| `quy_tac_dat_thiet_bi` | `DTB-DN-MAT-NGOAI` | Dàn nóng: cao 2.2 m, cách bên 0.2 m, trống trước 0.6 m, cách cùng loại 1.0 m | dàn nóng treo mặt ngoài tường ngoài, tránh cửa |
| `thiet_bi_cap_dien` | `CD-TIVI` | Tivi: ổ cắm, canh_moc, cao 0.4, lệch 0.3 | ổ sau kệ TV 0,4 m, lệch 0,3 m khỏi tâm |
| `thiet_bi_cap_dien` | `CD-TIVI-TREO` | Tivi: ổ cắm, canh_moc, cao 1.2, lệch 0 | ổ TV treo tường 1,2 m |
| `thiet_bi_cap_dien` | `CD-TU-LANH` | Tủ lạnh: ổ cắm, chi_ifc, cao 0.4, lệch 0.15 | ổ tủ lạnh 0,4 m cạnh tủ |
| `thiet_bi_cap_dien` | `CD-HUT-MUI` | Máy hút mùi: ổ cắm, canh_moc, cao 1.7, lệch 0 | ổ hút mùi 1,7 m trên trục bếp |
| `thiet_bi_cap_dien` | `CD-BEP-TU` | Bếp từ: đầu chờ, canh_moc, cao 0.6, lệch 0, mạch riêng | đầu chờ trong tủ dưới bếp nấu |
| `thiet_bi_cap_dien` | `CD-LO-NUONG` | Lò nướng: ổ cắm, canh_moc, cao 0.4, lệch 0.3, mạch riêng | ổ trong tủ dưới cạnh bếp nấu |
| `thiet_bi_cap_dien` | `CD-LO-VI-SONG` | Lò vi sóng: ổ cắm, canh_moc, cao 1.2, lệch 0.8 | ổ trên mặt bàn bếp |
| `thiet_bi_cap_dien` | `CD-RUA-BAT` | Máy rửa bát: ổ cắm, canh_moc, cao 0.4, lệch 0.6, mạch riêng | ổ cạnh chậu rửa bát, cách chậu 0,6 m |
| `thiet_bi_cap_dien` | `CD-LOC-NUOC` | Máy lọc nước: ổ cắm, canh_moc, cao 0.4, lệch 0.6 | ổ cạnh chậu rửa bát, cách chậu 0,6 m |
| `thiet_bi_cap_dien` | `CD-MAY-GIAT` | Máy giặt: ổ cắm, chi_ifc, cao 1.2, lệch 0.15, chống nước, mạch riêng | ổ chống nước cạnh máy, trên nắp máy |
| `thiet_bi_cap_dien` | `CD-MAY-SAY` | Máy sấy: ổ cắm, chi_ifc, cao 1.2, lệch 0.15, chống nước, mạch riêng | ổ chống nước cạnh máy |
| `thiet_bi_cap_dien` | `CD-BON-CAU-TM` | Bồn cầu thông minh: ổ cắm, canh_moc, cao 0.4, lệch 0.25, chống nước | ổ chống nước cạnh bồn cầu, ngoài vùng tắm |
| `thiet_bi_cap_dien` | `CD-GUONG-LED` | Gương LED: đầu chờ, canh_moc, cao 1.5, lệch 0 | đầu chờ sau gương, giữa lavabo |
| `thiet_bi_cap_dien` | `CD-BOM-DAY-CAO` | Bơm đẩy cao: đầu chờ, canh_moc, cao 0.4, lệch 0.3, mạch riêng | đầu chờ cạnh bể/máy bơm |
| `thiet_bi_cap_dien` | `CD-BOM-TANG-AP` | Bơm tăng áp: đầu chờ, canh_moc, cao 0.4, lệch 0.3, mạch riêng | đầu chờ cạnh téc/máy bơm |
| `thiet_bi_cap_dien` | `CD-CUA-CUON` | Cửa cuốn: đầu chờ, canh_cua, cao mép cửa, lệch 0 | đầu chờ ở đầu mép trên cửa rộng nhất |
| `thiet_bi_cap_dien` | `CD-REM` | Rèm tự động: ổ cắm, canh_cua, cao mép cửa, lệch 0 | ổ ở đầu mép trên cửa sổ |
| `thiet_bi_cap_dien` | `CD-CONG` | Cổng tự động: đầu chờ, chi_ifc, cao 0.4, lệch 0.15 | chỉ đặt khi có trong IFC |
| `thiet_bi_cap_dien` | `CD-THANG-MAY` | Thang máy: đầu chờ, chi_ifc, cao 0.4, lệch 0.15, mạch riêng | chỉ đặt khi có trong IFC |
| `thiet_bi_cap_dien` | `CD-SAC-O-TO` | Sạc ô tô điện: đầu chờ, do_tuong, cao 1.2, lệch 0, mạch riêng | đầu chờ trên tường gara |
| `thiet_bi_cap_dien` | `CD-SAC-XE-MAY` | Sạc xe máy điện: ổ cắm, do_tuong, cao 1.2, lệch 0, chống nước, mạch riêng | ổ chống nước trên tường gara |
| `den_theo_loai_tran` | `be_tong` | DEN-OP-18W | trần bê tông không khoét được → đèn ốp trần |
| `den_theo_loai_tran` | `thach_cao_phang` | DEN-DL-12W | trần thạch cao → đèn âm trần |
| `den_theo_loai_tran` | `thach_cao_giat_cap` | DEN-DL-12W | trần thạch cao → đèn âm trần |
| `den_theo_loai_tran` | `thach_cao_chong_am` | DEN-DL-9W | trần thạch cao chống ẩm → đèn âm trần |
| `den_theo_loai_tran` | `ngoai_troi` | DEN-OP-18W | ngoài trời → đèn ốp |
| `loai_cong_tac` | `CT-THUONG` | Công tắc: 1 cực, 10 A, tối đa 4 nút, cao 1.25 m | mặt tối đa 4 nút |
| `loai_cong_tac` | `CT-DAO-CHIEU` | Công tắc đảo chiều: 1 cực, 10 A, tối đa 3 nút, cao 1.25 m | dùng cho cầu thang |
| `loai_cong_tac` | `CT-BINH-NL` | Công tắc bình nóng lạnh: 2 cực, 20 A, tối đa 1 nút, cao 1.25 m | 2 cực, có đèn báo, 20 A cho bình ≤ 3,5 kW |
| `quy_tac_cong_tac_phong` | `CTP-VE-SINH` | vai trò ve_sinh, đặt ngoài cửa | công tắc WC ở ngoài cửa (người dùng chốt 2026-12-16) |
| `quy_tac_cong_tac_phong` | `CTP-CAU-THANG` | vai trò cau_thang | đảo chiều ở chân và đầu thang |
| `quy_tac_cong_tac_phong` | `CTP-PHU` | vai trò phu | cửa sang phòng phụ không phải cửa chính |
| `quy_tac_cong_tac_phong` | `CTP-LOI-DI` | vai trò loi_di | cửa từ lối đi chung là cửa chính |
| `quy_tac_cong_tac_phong` | `CTP-MAC-DINH` | vai trò o | mọi phòng còn lại |

## Dòng giả định từng khóa (bổ sung 2026-12-22)

Các mục trên ghi một số dòng theo khoảng (`ĐS-001`..`ĐS-151`, `TẢI-022`..`TẢI-029`) hoặc theo mẫu; test đối chiếu từng (bảng, khóa) nên liệt kê đủ ở đây. Sinh từ cột `ghi_chu_gia_dinh` trên Supabase project test (đã áp mọi migration đến `20261222000000`). Khóa `lua_chon_khao_sat` = `ma_cau_hoi/gia_tri`.

| Bảng | Khóa | Ghi chú giả định |
|---|---|---|
| `cau_hoi_khao_sat` | `KS.1_1.cong_suat_dang_ky_kw` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.1_2.ban_ve_noi_that` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.1_4.nguon_du_phong` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.1_4.tai_uu_tien` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.2_2.loai_dieu_hoa` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.2_3.vi_tri_dan_nong` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.2_4.dieu_khien_quat_hut` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.2_4.kieu_quat_hut` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.3_1.thiet_bi_nuoc_nong` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.3_2.cong_suat_bom_day_cao` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.3_2.loai_bom` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.3_3.loc_nuoc` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.4_1.cong_suat_bep_tu_kw` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.4_1.loai_bep` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.4_1.so_vung_nau` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.4_2.bo_tri_giat_say` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.4_2.vi_tri_giat_say` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.5_1.den_trang_tri` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.5_2.nguon_thang_may` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_1.so_bo_phat_wifi` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_1.vi_tri_modem` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_2.an_ninh` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_2.camera` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_3.smart_home` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.6_4.tiep_dia_chong_set` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.7_1.hang_cb` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.7_1.hang_cong_tac` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.7_1.hang_day` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `KS.7_2.muc_do_ho_so` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.binh_nong_lanh` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.dieu_hoa_cong_suat` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.dieu_hoa_so_luong` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.ghi_chu` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.loai_tran` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.so_cong_lan` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.so_tivi` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `P.thiet_bi_khac` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.chu_dau_tu` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.dia_diem` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.dien_tich_san_m2` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.don_vi_thiet_ke` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.ngay_khao_sat` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.so_tang` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `TT.ten_cong_trinh` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `supply.earthing_system` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `cau_hoi_khao_sat` | `supply.phases` | Giả định MVP: câu hỏi con tách từ phiếu khảo sát (Phieu_Khao_Sat_Thiet_Ke_Dien_Dan_Dung.xlsx) |
| `lop_dau_cuoi` | `ĐIỂM-015` | Giả định MVP: quạt hút công suất nhỏ đi chung mạch chiếu sáng của phòng |
| `lop_phu_tai` | `TẢI-022` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 1200–2400 W, he_so_nhu_cau 0.5, he_so_cong_suat 0.95, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-023` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 20–150 W, he_so_nhu_cau 1, he_so_cong_suat 0.9, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-024` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 300–1500 W, he_so_nhu_cau 0.5, he_so_cong_suat 0.95, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-025` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 600–1500 W, he_so_nhu_cau 0.7, he_so_cong_suat 1, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-026` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 10–100 W, he_so_nhu_cau 1, he_so_cong_suat 0.9, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-027` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 200–800 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-028` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 150–600 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm) |
| `lop_phu_tai` | `TẢI-029` | Giả định MVP: thiết bị phiếu khảo sát; khoảng 30–200 W, he_so_nhu_cau 0.3, he_so_cong_suat 0.8, 1 pha (giá trị thử nghiệm) |
| `lua_chon_khao_sat` | `KS.1_2.ban_ve_noi_that/chua_chot` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_2.ban_ve_noi_that/chua_co` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_2.ban_ve_noi_that/da_chot` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.nguon_du_phong/dien_mat_troi` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.nguon_du_phong/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.nguon_du_phong/may_phat` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.nguon_du_phong/ups` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/bom_nuoc` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/chieu_sang` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/cua_cuon_cong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/mang_camera` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/o_cam` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/thang_may` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.1_4.tai_uu_tien/tu_lanh` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_2.loai_dieu_hoa/am_tran_ong_gio` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_2.loai_dieu_hoa/cassette` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_2.loai_dieu_hoa/multi` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_2.loai_dieu_hoa/treo_tuong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_3.vi_tri_dan_nong/ban_cong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_3.vi_tri_dan_nong/logia` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_3.vi_tri_dan_nong/san_thuong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_3.vi_tri_dan_nong/treo_mat_ngoai` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_4.dieu_khien_quat_hut/bat_tat_rieng` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_4.dieu_khien_quat_hut/chung_cong_tac_den` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_4.kieu_quat_hut/am_tran` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.2_4.kieu_quat_hut/gan_tuong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_1.thiet_bi_nuoc_nong/binh_gian_tiep` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_1.thiet_bi_nuoc_nong/heat_pump` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_1.thiet_bi_nuoc_nong/nlmt` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_1.thiet_bi_nuoc_nong/truc_tiep` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_day_cao/0.5` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_day_cao/0.75` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_day_cao/1` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_day_cao/1.5` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_day_cao/2` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap/0.5` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap/0.75` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap/1` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap/1.5` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.cong_suat_bom_tang_ap/2` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `KS.3_2.loai_bom/day_cao` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_2.loai_bom/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_2.loai_bom/tang_ap` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_3.loc_nuoc/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_3.loc_nuoc/loc_tong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_3.loc_nuoc/loc_uong_bep` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.3_3.loc_nuoc/loc_uong_tang` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_1.loai_bep/bep_gas` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_1.loai_bep/bep_tu` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_1.loai_bep/ca_hai` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_2.bo_tri_giat_say/dat_canh` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_2.bo_tri_giat_say/xep_chong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_2.vi_tri_giat_say/ban_cong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_2.vi_tri_giat_say/phong_giat` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.4_2.vi_tri_giat_say/san_thuong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_cau_thang_cam_ung` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_chum` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_hat_tu` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_roi_tranh` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_san_vuon_cong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_1.den_trang_tri/den_tha_ban_an` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_2.nguon_thang_may/1` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.5_2.nguon_thang_may/3` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.an_ninh/bao_chay` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.an_ninh/bao_trom` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.an_ninh/chuong_cua_co_hinh` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.an_ninh/khoa_van_tay` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.camera/cong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.camera/hanh_lang` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.camera/san` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_2.camera/san_thuong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_3.smart_home/chua_quyet_dinh` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_3.smart_home/co` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_3.smart_home/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_4.tiep_dia_chong_set/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_4.tiep_dia_chong_set/kim_thu_set` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.6_4.tiep_dia_chong_set/tiep_dia` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cb/khac` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cb/ls` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cb/panasonic` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cb/schneider` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cong_tac/khac` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cong_tac/panasonic` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cong_tac/schneider` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_cong_tac/sino` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_day/cadivi` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_1.hang_day/khac` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_2.muc_do_ho_so/day_du` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `KS.7_2.muc_do_ho_so/mat_bang` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/gian_tiep_15` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/gian_tiep_20` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/gian_tiep_30` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/heat_pump` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/khong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/nlmt` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.binh_nong_lanh/truc_tiep` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.dieu_hoa_cong_suat/12000` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.dieu_hoa_cong_suat/18000` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.dieu_hoa_cong_suat/24000` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.dieu_hoa_cong_suat/9000` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.loai_tran/be_tong` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.loai_tran/ngoai_troi` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.loai_tran/thach_cao_chong_am` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.loai_tran/thach_cao_giat_cap` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.loai_tran/thach_cao_phang` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/bep_tu` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/bom_day_cao` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/bom_tang_ap` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/bon_cau_thong_minh` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/cong_tu_dong` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/cua_cuon` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/den_suoi` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/guong_led` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/lo_nuong` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/lo_vi_song` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/may_giat` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/may_hut_mui` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/may_loc_nuoc` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/may_rua_bat` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/may_say` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/quat_hut` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/rem_tu_dong` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/sac_o_to_dien` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/sac_xe_may_dien` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/thang_may` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `P.thiet_bi_khac/tu_lanh` | Giả định MVP: lựa chọn theo phiếu khảo sát; công suất / diện tích gợi ý là giá trị thử nghiệm |
| `lua_chon_khao_sat` | `supply.earthing_system/TN-C-S` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `supply.earthing_system/TN-S` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `supply.earthing_system/TT` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `supply.earthing_system/unknown` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `supply.phases/1` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `lua_chon_khao_sat` | `supply.phases/3` | Giả định MVP: lựa chọn theo phiếu khảo sát |
| `nhan_dien_noi_that` | `NT-BAN-LAM-VIEC` | Giả định MVP: tên nội thất thông dụng |
| `nhan_dien_noi_that` | `NT-BAN-THO` | Giả định MVP: tên nội thất thông dụng |
| `nhan_dien_noi_that` | `NT-BEP-NAU` | Giả định MVP: không dùng từ "bếp" đơn lẻ (trùng "tủ bếp") |
| `nhan_dien_noi_that` | `NT-BON-CAU` | Giả định MVP: tên thiết bị vệ sinh thông dụng |
| `nhan_dien_noi_that` | `NT-BON-TAM` | Giả định MVP: vùng khu tắm theo QCVN 12 2.10.2 |
| `nhan_dien_noi_that` | `NT-CHAU-RUA` | Giả định MVP: chậu rửa bếp |
| `nhan_dien_noi_that` | `NT-GIUONG` | Giả định MVP: tên nội thất thông dụng |
| `nhan_dien_noi_that` | `NT-KE-TIVI` | Giả định MVP: tên nội thất thông dụng |
| `nhan_dien_noi_that` | `NT-LAVABO` | Giả định MVP: xét trước chậu rửa |
| `nhan_dien_noi_that` | `NT-SEN-TAM` | Giả định MVP: coi là sen không khay (an toàn hơn khi IFC không cho biết khay) |
| `nhan_dien_noi_that` | `NT-SOFA` | Giả định MVP: "bàn ghế" chỉ dùng cho quy tắc phòng khách |
| `nhan_dien_noi_that` | `NT-TAB-DAU-GIUONG` | Giả định MVP: xét trước giường vì tên chứa "giường" |
| `nhan_dien_noi_that` | `NT-TU-LANH` | Giả định MVP: tên nội thất thông dụng; tủ cao che kín tường |
| `nhan_dien_noi_that` | `NT-TU-QUAN-AO` | Giả định MVP: tủ cao che kín tường, không có ổ riêng |
| `quy_tac_cao_do_lap_dat` | `CDL-FAN` | Giả định MVP: quạt hút âm trần; khối 300×300×200 mm |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-FAN` | Giả định MVP: điểm chờ quạt hút trên trần cạnh quạt |
| `quy_tac_dat_thiet_bi` | `DTB-DH-TUONG` | Giả định MVP: dàn lạnh treo tường 2,2 m, trống 1,5 m phía trước, hạn chế thổi vào giường/bàn thờ/bếp nấu |
| `quy_tac_dat_thiet_bi` | `DTB-NL-CAO` | Giả định MVP: WC nhỏ hết chỗ ngoài vùng sen → đáy bình 2,25 m (người dùng chọn 2026-12-15) |
| `quy_tac_dat_thiet_bi` | `DTB-NL-THAP` | Giả định MVP: treo 1,8 m ngoài vùng khu tắm, gần sen nhất, không ở trên cửa/bồn cầu |
| `quy_tac_dat_thiet_bi` | `DTB-QH-TRAN` | Giả định MVP: quạt âm trần gần nguồn ẩm/mùi, xa cửa đi, cách đèn 0,4 m |
| `quy_tac_dat_thiet_bi` | `DTB-QH-TUONG` | Giả định MVP: quạt gắn tường ngoài nhà, đáy trên vùng khu tắm |
| `quy_tac_dien_san` | `ĐS-001` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-002` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-003` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-010` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-011` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-012` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-013` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-014` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-015` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-020` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-021` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-022` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-023` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-024` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-025` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-030` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-031` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-040` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-041` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-042` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-043` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-044` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-045` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-046` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-047` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-050` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-051` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-052` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-053` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-060` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-061` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-062` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-070` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-071` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-072` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-073` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-074` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-075` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-076` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-077` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-078` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-080` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-081` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-082` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-090` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-091` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-092` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-100` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-101` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-102` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-103` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-110` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-111` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-112` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-113` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-114` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-120` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-121` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-130` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-131` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-132` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-140` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-141` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-142` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-150` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_dien_san` | `ĐS-151` | Giả định MVP: quy tắc nhận diện theo tên phần tử / phòng IFC thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-018` | Giả định MVP: tên quạt hút thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-021` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-022` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-023` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-024` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-025` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-026` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-027` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-028` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_doi_tuong` | `NHẬN-029` | Giả định MVP: tu_khoa_nhan_dien — từ khóa tên phòng tiếng Việt/Anh thường gặp |
| `quy_tac_o_cam` | `OC-BAN-LAM-VIEC` | Giả định MVP: thông lệ: ổ trên mặt bàn 0,7–1,0 m |
| `quy_tac_o_cam` | `OC-BAN-THO` | Giả định MVP: bản vẽ ctr.ifc: hai ổ bàn thờ 1,4 m (đèn thờ) |
| `quy_tac_o_cam` | `OC-DAU-GIUONG` | Giả định MVP: bản vẽ ctr.ifc: hai bên đầu giường 0,65 m; tâm cách mép giường 0,15 m |
| `quy_tac_o_cam` | `OC-LAVABO` | Giả định MVP: bản vẽ ctr.ifc: ổ cạnh lavabo 1,2 m; cách chậu 0,6 m (thông lệ VN); chống nước 3 cực (QCVN 12 2.1.13.2) |
| `quy_tac_o_cam` | `OC-MAT-BEP` | Giả định MVP: bản vẽ ctr.ifc: ổ mặt bếp 1,2 m; cách bếp nấu 0,5 m (thông lệ VN) |
| `quy_tac_o_cam` | `OC-SOFA` | Giả định MVP: bản vẽ ctr.ifc: hai đầu sofa 0,4 m |
| `quy_tac_o_cam_phong` | `OCP-BAN-CONG` | Giả định MVP: 1 ổ ngoài trời chịu nước (IP44 có mái che), cao 1,2 m (thông lệ 1,0–1,2 m) |
| `quy_tac_o_cam_phong` | `OCP-BEP` | Giả định MVP: tối thiểu theo TCVN 9206 9.4; mục tiêu theo bản vẽ ctr.ifc |
| `quy_tac_o_cam_phong` | `OCP-GARA` | Giả định MVP: gara 1–2 ổ chịu nước cao 1,2 m (tránh va chạm xe, như quy_tac_phong Gara) |
| `quy_tac_o_cam_phong` | `OCP-GIAO-THONG` | Giả định MVP: bản vẽ ctr.ifc: 1 ổ 0,4 m cho máy hút bụi |
| `quy_tac_o_cam_phong` | `OCP-KHACH` | Giả định MVP: tối thiểu theo TCVN 9206 9.3; mục tiêu 6 theo bản vẽ ctr.ifc |
| `quy_tac_o_cam_phong` | `OCP-KHONG` | Giả định MVP: bể nước, mái, hộp kỹ thuật, cầu thang không đặt ổ chung |
| `quy_tac_o_cam_phong` | `OCP-LAM-VIEC` | Giả định MVP: tối thiểu theo TCVN 9206 9.3 |
| `quy_tac_o_cam_phong` | `OCP-MAC-DINH` | Giả định MVP: phòng không nhận diện được: 1–2 ổ chung |
| `quy_tac_o_cam_phong` | `OCP-NGU` | Giả định MVP: tối thiểu theo TCVN 9206 9.3; mục tiêu 4 theo bản vẽ ctr.ifc |
| `quy_tac_o_cam_phong` | `OCP-THO` | Giả định MVP: bản vẽ ctr.ifc: 2 ổ bàn thờ + 1 ổ góc |
| `quy_tac_o_cam_phong` | `OCP-WC` | Giả định MVP: bản vẽ ctr.ifc: 1 ổ chống nước 1,2 m cạnh lavabo; ổ 3 cực theo QCVN 12 2.1.13.2 |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_CACH_BEP_NAU_M` | Giả định MVP: thông lệ thiết kế Việt Nam 0,5 m (người dùng chọn 2026-12-11) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_CACH_CHAU_RUA_M` | Giả định MVP: thông lệ thiết kế Việt Nam 0,6 m (người dùng chọn 2026-12-11; hướng dẫn Anh dùng 0,3 m) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_CACH_MEP_CUA_M` | Giả định MVP: 0,15 m (chừa nẹp khuôn cửa) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_CACH_THIET_BI_M` | Giả định MVP: 0,3 m |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M` | Giả định MVP: 1,2 m (người dùng chọn tham số riêng 2026-12-15; kệ TV ctr.ifc cách tường ~1,0 m) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_DICH_TOI_DA_M` | Giả định MVP: 1,0 m |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_GAN_M` | Giả định MVP: 1,0 m |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_LUOI_M` | Giả định MVP: lưới 0,5 m đủ dày để chứa vị trí kỹ sư thường chọn |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_SAT_TUONG_M` | Giả định MVP: 0,4 m (nội thất kê sát hoặc gần tường) |
| `tham_so_thiet_ke` | `BO_TRI_O_CAM_TOI_DA_MOI_TUONG` | Giả định MVP: 6 (giữ brief gọn) |

## Sửa sau chạy thử (2026-12-23)

Migration `20261224000000_rcd_rule_earthing.sql` (N3), `20261224000001_terminal_point_heights.sql` (N7),
`20261224000003_motor_circuit_min_cb.sql` (V7). V7 chỉ điền `in_toi_thieu_a` = 16 cho `Điều hòa`,
`Máy bơm`, `Giặt sấy` của mục dữ liệu test pipeline ở trên (không thêm dòng).

| Bảng | Khóa | Giá trị giả định | Lý do |
|---|---|---|---|
| `quy_tac_bao_ve_dong_ro` | `RCD-HE-TT` | hệ TT: mọi mạch cuối RCD 30 mA loại A, `shared_rccb`, ưu tiên 15 | bảo vệ chạm gián tiếp ở hệ TT (IEC 60364-4-41 mục 411.5); kỹ sư xác nhận IΔn |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-BEP` | junction_box ĐIỂM-005 tường 1,2 m | điểm chờ ổ cắm bếp trên mặt bếp, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-LIFT` | junction_box ĐIỂM-014 tường 0,4 m | điểm chờ thang máy, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-OVEN` | junction_box ĐIỂM-016 tường 0,4 m | điểm chờ lò nướng, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-HOOD` | junction_box ĐIỂM-017 tường 1,7 m | điểm chờ máy hút mùi, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-FRIDGE` | junction_box ĐIỂM-018 tường 0,4 m | điểm chờ tủ lạnh, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-DISH` | junction_box ĐIỂM-019 tường 0,4 m | điểm chờ máy rửa bát, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-FILTER` | junction_box ĐIỂM-020 tường 0,4 m | điểm chờ máy lọc nước, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-TOILET` | junction_box ĐIỂM-021 tường 0,4 m | điểm chờ bồn cầu thông minh, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-MIRROR` | junction_box ĐIỂM-023 tường 1,5 m | điểm chờ gương LED, cao như ổ/đầu chờ của thiết bị đó |
| `quy_tac_cao_do_lap_dat` | `CDL-TP-GATE` | junction_box ĐIỂM-025 tường 0,4 m | điểm chờ cổng tự động, cao như ổ/đầu chờ của thiết bị đó |
