# Giá trị giả định trong playbook (giai đoạn MVP)

> Theo quyết định **U1** của người dùng (2026-12-01, `sprint-contract.md` §3a): ô thiếu số mà engine cần được
> Agent giả định. Ràng buộc: giá trị chỉ nằm trong migration seed
> (`supabase/migrations/20261202000001_playbook_target_data.sql`), không trong code Python; dòng đó có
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
  `he_so_nhom_mach`, `ong_luon_day`, `mang_cap`, `phu_kien_tuyen`) mới có cấu trúc, **chưa seed** — seed khi
  feature dùng tới (Sprint 3+).
- Bảng cấu trúc lại (`thiet_bi_dong_cat`, `tu_phan_phoi`, `danh_muc_day_cap`) **không có giá trị giả định**: ô
  không chuyển được từ text cũ là `NULL`, cả dòng `'Cần xác minh'`, text gốc giữ trong cột `ghi_chu`.

## Không giả định (cố ý để trống)

| Bảng | Khóa / cột | Lý do |
|---|---|---|
| `tham_so_thiet_ke` | `HE_SO_DONG_THOI_TU_TANG`, `HE_SO_DONG_THOI_TU_TONG`, `HE_SO_DONG_THOI_NHOM_RCD` | §14.4 ghi "kỹ sư nhập" — không seed; engine Phase 2 báo `PLAYBOOK_MISSING_DATA` |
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
| `lop_phu_tai` | `TẢI-001` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Đèn LED có driver |
| `lop_phu_tai` | `TẢI-002` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Ổ cắm sinh hoạt hỗn hợp |
| `lop_phu_tai` | `TẢI-003` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Ổ cắm sinh hoạt hỗn hợp |
| `lop_phu_tai` | `TẢI-004` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Ổ cắm bếp nhỏ |
| `lop_phu_tai` | `TẢI-005` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Ổ cắm thiết bị điện tử |
| `lop_phu_tai` | `TẢI-006` | `he_so_cong_suat`, `so_pha` | 0,85; 1 | Máy nén điều hòa dân dụng |
| `lop_phu_tai` | `TẢI-007` | `he_so_cong_suat`, `so_pha` | 1,0; 1 | Tải điện trở thuần |
| `lop_phu_tai` | `TẢI-008` | `he_so_cong_suat`, `so_pha` | 0,95; 1 | Bếp từ; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha (phổ biến ở nhà phố) |
| `lop_phu_tai` | `TẢI-009` | `he_so_cong_suat`, `so_pha` | 1,0; 1 | Tải điện trở thuần |
| `lop_phu_tai` | `TẢI-010` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Động cơ gia dụng |
| `lop_phu_tai` | `TẢI-011` | `he_so_cong_suat`, `so_pha` | 1,0; 1 | Gia nhiệt điện trở chiếm phần lớn |
| `lop_phu_tai` | `TẢI-012` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Động cơ bơm nhỏ |
| `lop_phu_tai` | `TẢI-013` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Động cơ gia dụng |
| `lop_phu_tai` | `TẢI-014` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Máy nén tủ lạnh |
| `lop_phu_tai` | `TẢI-015` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Nguồn xung thiết bị điện tử |
| `lop_phu_tai` | `TẢI-016` | `he_so_cong_suat`, `so_pha` | 0,9; 1 | Nguồn xung thiết bị điện tử |
| `lop_phu_tai` | `TẢI-017` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Động cơ quạt nhỏ |
| `lop_phu_tai` | `TẢI-018` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Động cơ quạt nhỏ |
| `lop_phu_tai` | `TẢI-019` | `he_so_cong_suat`, `so_pha` | 0,8; 1 | Thang máy gia đình; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha |
| `lop_phu_tai` | `TẢI-020` | `he_so_cong_suat`, `so_pha` | 0,95; 1 | Bộ sạc có PFC; dữ liệu cũ "1 pha hoặc 3 pha" → chọn 1 pha (≤ 7,4 kW) |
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

Tổng: 83 dòng (4 `nguon_cap`, 38 `tham_so_thiet_ke`, 9 `quy_tac_phong`, 20 `lop_phu_tai`, 2 `quy_tac_doi_tuong`, 10 `quy_tac_cao_do_lap_dat`).
