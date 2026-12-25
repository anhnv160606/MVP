# DXF mẫu cho tính năng DXF → IFC4

Sinh từ `../ctr_tran_gia_hop_ky_thuat.ifc`; file IFC đó là **đáp án** để so kết quả dựng 3D.

| File | Nội dung |
|---|---|
| `00_mat_bang_tong_hop.dxf` | Ba mặt bằng trong một file, tầng sau thấp hơn 20 000 mm theo Y |
| `01_mat_bang_tang_1.dxf` | Tầng 1 (+0,000) và sân (−0,450) |
| `02_mat_bang_tang_2.dxf` | Tầng 2 (+3,300) |
| `03_mat_bang_mai.dxf` | Mái (+6,600) |
| `expected.json` | Số liệu đối chiếu rút từ IFC gốc (trục, tường, cửa, phòng; mét so với giao trục 1–A) cho unit test |

Tạo lại: `uv run python scripts/ifc_to_dxf_sample.py tests/fixtures/ctr_tran_gia_hop_ky_thuat.ifc tests/fixtures/dxf`

## Quy ước

- DXF R2010, đơn vị mm. Gốc (0,0) là giao trục 1–A = IFC (−9,975072; −5,376029) m, không xoay.
- Mặt cắt cao 1,2 m trên sàn (mái: 0,5 m).
- `A-TUONG`: đường bao kín, vòng trong là lỗ; đã khoét ô cửa. `A-TUONG-THAP`: tường thấp hơn mặt cắt. `A-COT`: cột.
- `A-CUA-DI`, `A-CUA-SO`: block có thuộc tính `MA`, `RONG`, `CAO`, `CAO_BE` (chỉ `MA` hiện trên bản vẽ). Cửa bản lề phải là block lật (`xscale = -1`).
- `A-RANH-PHONG`: nét ngăn phòng ở chỗ mở (phần biên phòng không nằm trên tường, tường lửng, cột, cửa).
- `A-THANG` / `A-THANG-KHUAT`: bậc dưới / trên mặt cắt. `A-THONG-TANG`: lỗ sàn, hộp kỹ thuật. `S-DAM`: dầm phía trên. `A-SAN`: mép sàn, nền, ngưỡng cửa.
- `A-NOI-THAT`, `A-TB-VE-SINH`, `A-CAY-XANH`: block `NT_*`. `A-TEN-PHONG`, `A-KICH-THUOC`, `A-TRUC`, `A-GHI-CHU`: chữ, kích thước, trục, ghi chú.

## Chiều cao nằm ở đâu

Ký hiệu cao độ (`CAO_DO`), chiều cao tầng và dày sàn trong ghi chú, bảng thống kê cửa, chữ số bậc thang, chữ tiết diện dầm.

## Giới hạn

- Đây là bản vẽ **sạch**: layer nhất quán, tường khép kín. Bản vẽ thật thường có nét hở, nét trùng, layer lẫn lộn.
- Bề dày tường gồm cả trát (250 = 220 + 2×15; 140 = 110 + 2×15).
- Chiều mở cửa: bản lề suy từ vị trí tay nắm 3D, cánh mở về +Y của cửa theo chuẩn IFC. Cửa D2 có `OperationType` ngược với tay nắm.
- Không có trên bản vẽ: cao độ đáy dầm, chiều cao tường thấp, trần, mặt đứng, mặt cắt.
