# Kế hoạch: dựng IFC4 từ mặt bằng DXF

Trạng thái: **người dùng duyệt 2026-12-26**, làm M26 → M30. Tiến độ: `feature_list.json`. Quyết định ở mục 10, ghi chú cho người code ở mục 11. Lệnh làm việc: `docs/dxf-build-prompt.md`.

## 1. Mục tiêu

Kỹ sư chỉ có mặt bằng 2D vẫn chạy được toàn bộ luồng thiết kế điện: tải DXF lên Workbench, kiểm tra phần máy nhận ra, bổ sung chiều cao, bấm tạo. Hệ thống dựng một file IFC4 và đưa vào **đúng đường upload IFC đang có**. Từ bước bảng hỏi trở đi không có gì thay đổi.

Không nhằm dựng mô hình kiến trúc đẹp. IFC dựng ra chỉ cần đủ và đúng cho bốn engine đặt thiết bị, tủ điện, đi tuyến và xuất hồ sơ.

## 2. IFC dựng ra phải có gì

Rút từ code đang đọc IFC (`ifc_engine/reader.py`, `ifc_engine/furniture.py`, `engines/routing/`):

| Phần tử | Yêu cầu | Thiếu thì sao |
|---|---|---|
| Tầng, phòng | Có `IfcBuildingStorey`, `IfcSpace`; phòng có đáy phẳng và tên | Upload bị từ chối; tên lạ thì không nhận ra loại phòng |
| Tường | Mỗi đoạn thẳng một `IfcWall`, có biểu diễn `Axis` thẳng và `Body`; `IsExternal` | Không có trục thẳng: tường bị bỏ qua, không gắn được ổ cắm, công tắc |
| Cửa | `IfcOpeningElement` + `IfcDoor`/`IfcWindow` lấp lỗ; cửa đi có `OperationType` | Thiết bị có thể đè lên cửa; công tắc không biết phía tay nắm |
| Sàn, thông tầng | `IfcSlab` có lỗ | Không có mặt gắn đèn; đèn bị đặt vào khoảng hở |
| Trần | `IfcCovering` loại `CEILING` (tùy chọn) | Đèn gắn vào đáy sàn, có cảnh báo |
| Cột, dầm | `IfcColumn`, `IfcBeam` | Tủ và tuyến cáp có thể xuyên kết cấu |
| Nội thất, vệ sinh | `IfcFurniture`, `IfcSanitaryTerminal`, có tên | Ổ cắm không bám theo giường, bàn, bếp |
| Thang, hộp kỹ thuật | `IfcStair`; hộp là `IfcSpace` tên "HỘP KỸ THUẬT" | Engine không gợi ý được trục đứng trong hộp |

## 3. Luồng người dùng

1. **Tải lên**: một file DXF mỗi tầng, hoặc một file chứa nhiều mặt bằng. DWG thì lưu thành DXF trong AutoCAD trước.
2. **Khớp layer**: máy đoán layer nào là tường, cửa, cột…; kỹ sư sửa nếu sai.
3. **Kiểm tra mặt bằng**: hình máy hiểu được vẽ đè lên bản gốc. Chỗ nghi ngờ được đánh dấu: tường hở, phòng không tên, cửa không nằm trên tường.
4. **Bổ sung chiều cao**: bảng điền sẵn những gì đọc được từ bản vẽ. Ô còn trống có giá trị gợi ý ghi rõ là *giả định*, kỹ sư xác nhận hoặc tự nhập số khác.
5. **Tạo**: dựng IFC4, tạo project, mở luôn tab 3D có sẵn để xem.

Bản vẽ sai thì sửa trong AutoCAD rồi tải lại. Workbench không thành công cụ vẽ.

## 4. Thiết kế

```text
DXF ─► dxf_engine/ ─► BuildingDraft ─► kỹ sư xác nhận ─► ifc_engine/building_writer.py ─► IFC4
       đọc, nhận dạng   contracts/      Workbench          dựng IFC tất định            │
                                                          ifc_upload_architecture ◄─────┘
```

- **`contracts/building_draft.py`**: tầng, tường (trục, bề dày), cửa, phòng, sàn, cột… theo mét. Mỗi giá trị ghi nguồn: đọc từ bản vẽ, giả định hay kỹ sư nhập.
- **`dxf_engine/`** (tầng mới): chỉ import `contracts/`, `ezdxf`, `shapely`. Không mạng, không database, không IFC. Thêm luật vào `scripts/check_architecture.py` và bảng ở `AGENTS.md` §3.
- **`ifc_engine/building_writer.py`**: `BuildingDraft` → IFC4. GlobalId tất định qua `ifc_engine/ids.py`; cùng đầu vào cho cùng nội dung file, vì `file_id` tính theo SHA-256.
- **API**: `POST /dxf/analyze` trả bản nhận dạng, không ghi gì. `POST /projects/from-dxf` nhận file và phần đã xác nhận, dựng IFC rồi gọi `ifc_upload_architecture()`.
- **Lưu trữ**: DXF gốc và phần kỹ sư đã xác nhận lưu cùng project để dựng lại được. Cần một migration mở rộng `project_files.file_kind`.
- **Không dùng AI** để nhận dạng. Host AI không có tool nào cho bước này ở bản đầu.
- **Dependency mới**: `ezdxf` (giấy phép MIT).

### Cách nhận dạng

| Bước | Cách làm |
|---|---|
| Đơn vị, tầng | Đơn vị lấy từ `$INSUNITS`, kiểm lại bằng bề rộng cửa. Tách mặt bằng theo tiêu đề "MẶT BẰNG …". Chồng các tầng theo giao trục (1–A) |
| Tường | Bắt dính đầu nét, bỏ nét trùng, ghép cặp nét song song thành trục và bề dày. Tường chạy liền qua ô cửa, cửa là lỗ khoét |
| Cửa | Block trước; không có block thì tìm cung tròn kèm cánh. Kích thước lấy từ thuộc tính, rồi bảng thống kê cửa, rồi hình vẽ |
| Phòng | Vùng kín sau khi lấp ô cửa, gán tên theo chữ nằm trong vùng |
| Chiều cao | Ký hiệu cao độ, ghi chú, bảng cửa. Còn thiếu thì hỏi |

## 5. Điểm khó đã thấy trên file mẫu

Khi dựng lại phòng từ chính file mẫu, tường khép kín hoàn toàn nhưng số phòng vẫn không khớp IFC:

- **Phòng khách và bếp** không có tường ngăn, nên ra một vùng 50,1 m² mang hai tên; vùng này gồm cả chỗ cầu thang.
- **Tầng 2**: gian thờ, hành lang và khoảng thông tầng dính thành một vùng 40,8 m².
- **WC có tường lửng** (cao 1,1 m, thấp hơn mặt cắt) không khép kín thành phòng riêng.

Đề xuất: thêm layer `A-RANH-PHONG`, kỹ sư vẽ một nét ngăn ở chỗ mở. Tường lửng cũng được tính là ranh giới; vùng thông tầng tự trừ ra. Chỗ cầu thang vẫn thuộc phòng chứa nó, như IFC gốc. Một vùng có hai tên mà không có nét ngăn thì **báo lỗi, không tự chia**.

## 6. Các bước làm

Mỗi bước là một feature.

| # | Feature | Xong khi |
|---|---|---|
| M26 | Contract, đọc DXF, khớp layer, tách và chồng tầng | Đọc đúng 3 mặt bằng mẫu ở cả hai dạng file; file sai đơn vị hoặc thiếu layer tường báo lỗi rõ |
| M27 | Nhận tường, cột, cửa, phòng | Đạt ngưỡng ở mục 7 trên file mẫu; vùng hai tên bị báo lỗi |
| M28 | Dựng IFC4 (tường, cửa, phòng, sàn, cột), chạy bằng lệnh | IFC qua `check_ifc_file()`; engine đặt thiết bị chạy hết các phòng |
| M29 | API, màn hình Workbench, lưu trữ | Từ tải DXF tới project mới không cần dòng lệnh; bấm lại không tạo trùng |
| M30 | Thang, thông tầng, dầm, trần, nội thất, vệ sinh | Đi tuyến và đặt tủ chạy được; đèn không rơi vào thông tầng |
| M31 (hoãn) | Bản vẽ thật và bản vẽ lộn xộn | Đạt trên các file bạn cung cấp; chỗ không nhận ra đều có cảnh báo |

## 7. Kiểm chứng

So IFC dựng lại với `ctr_tran_gia_hop_ky_thuat.ifc`. Ngưỡng người dùng đồng ý 2026-12-26:

| Đại lượng | Ngưỡng |
|---|---|
| Vị trí mặt tường | lệch ≤ 10 mm |
| Cửa | đủ 19/19; vị trí và kích thước lệch ≤ 10 mm; đúng phía bản lề |
| Phòng | đủ 13/13, đúng tên; diện tích lệch ≤ 3 % |
| Cao độ tầng | trùng khớp |

- File mẫu do chính tôi sinh ra nên **quá sạch**: đạt trên nó chỉ chứng minh luồng chạy đúng, chưa chứng minh dùng được với bản vẽ thật. M31 mới trả lời câu đó.
- M31 (hoãn) thêm mẫu lộn xộn sinh tự động: nét hở 5–20 mm, nét trùng, tường vẽ bằng `LINE` rời, cửa không phải block, sai layer.
- File mẫu cần bổ sung layer `A-RANH-PHONG`; làm ở M26.
- Test IFC gốc nặng (dựng lưới khoảng 1 phút) nên số liệu đối chiếu được rút sẵn ra file nhỏ cho unit test.

## 8. Không làm ở bản đầu

DWG trực tiếp; PDF hoặc ảnh quét; đọc mặt đứng, mặt cắt; tường cong, tường xiên mặt; mái dốc; vẽ hoặc sửa tường trên Workbench; nối mặt bằng mới vào project đã có.

## 9. Rủi ro

| Rủi ro | Cách giảm |
|---|---|
| Mỗi văn phòng đặt layer một kiểu | Màn hình khớp layer; M31 dùng bản vẽ thật |
| Nhận sai mà kỹ sư không để ý | Vẽ đè lên bản gốc; lỗi nặng chặn nút tạo |
| Chiều cao giả định đi vào thiết kế điện | Luôn hiện nguồn giá trị; bắt buộc xác nhận |
| Phạm vi lan sang phần mềm vẽ kiến trúc | Giữ đúng mục 8 |

## 10. Quyết định của người dùng (2026-12-26)

| # | Câu hỏi | Quyết định |
|---|---|---|
| Q1 | Thứ tự với M03–M25 | Chạy lượt test đầy đủ cho M03–M25 trước, rồi làm M26 |
| Q2 | Phòng mở chia thế nào | Kỹ sư vẽ nét ngăn trên layer `A-RANH-PHONG` trong AutoCAD |
| Q3 | Thiếu chiều cao | Có giá trị đề xuất ghi rõ là giả định; kỹ sư xác nhận hoặc **tự nhập số khác** |
| Q4 | Bản vẽ thật | Chưa cần; làm được trên file sạch trước. M31 hoãn |
| Q5 | Ngưỡng ở mục 7 | Đồng ý |
| Q6 | Điểm quyết định sau M28 | Bỏ, làm liền M26 → M30. Vẫn ghi kết quả chạy engine của M28 vào báo cáo |
| Q7 | IFC mẫu cho test | Thay hẳn `ctr.ifc` bằng `ctr_tran_gia_hop_ky_thuat.ifc` |

## 11. Ghi chú cho người code

Các điểm dưới đây đã kiểm trên file thật, không cần tìm hiểu lại.

**File mẫu**
- Quy ước layer, gốc tọa độ, thuộc tính block: `tests/fixtures/dxf/README.md`. Script sinh: `scripts/ifc_to_dxf_sample.py` (có `--cache` để khỏi dựng lưới lại, mỗi lần khoảng 1 phút).
- Trục đứng 1–5 tại X = 0, 5570, 7860, 11860, 16750; trục ngang A, B tại Y = 0, 4550 (mm). File tổng hợp: tầng sau thấp hơn 20 000 mm.
- `A-RANH-PHONG` chưa có, thêm vào script ở M26: lấy phần biên `IfcSpace` không nằm trên tường hay tường lửng.
- Phòng khách trong IFC gốc **gồm cả chỗ cầu thang**. Hành lang tầng 1 (khoảng 5 m²) không có `IfcSpace`.
- IFC gốc 56 MB: unit test phần DXF không đọc trực tiếp. Rút số liệu đối chiếu ra `tests/fixtures/dxf/expected.json`.
- Đối chiếu ba tầng: 0; 3,3; 6,6 m. Sân (−0,45) không tạo tầng.

**Nhận dạng**
- Tường mẫu là đa giác kín đã gộp cả nhà, đã khoét ô cửa: phải tách lại thành từng đoạn thẳng và nối liền qua ô cửa.
- Khi lấp ô cửa để tìm phòng, chỉ lấp trong bề dày tường; lấp dư làm hụt diện tích quá 3 %.
- Cửa đi: gốc block ở góc bản lề trên mặt tường phía mở, cánh mở về +Y. `xscale = -1` là bản lề phải. Chuẩn IFC: cửa mở về +Y, `SINGLE_SWING_LEFT` có bản lề ở gốc trục X.
- Cửa D2 (2 bộ) có `OperationType` sai trong IFC gốc: so phía bản lề với DXF, không so với IFC.
- Vùng không tên: cảnh báo, kỹ sư đặt tên hoặc bỏ qua.

**Dựng IFC**
- Mỗi tầng một bộ tường riêng, cao từ sàn tới sàn tầng trên. Mái: tường chắn mái theo chiều cao ghi chú.
- `ifc_engine/writers/common.py` có sẵn helper đặt vị trí, khối, pset; dùng lại trước khi viết mới.
- Header STEP phải có thời gian cố định, nếu không SHA-256 đổi mỗi lần dựng.
- Kiểm bằng chính `BuildingReader` (`spaces()`, `walls()`, `openings()`, `space_geometry()`), không viết bộ đọc khác.

**Giá trị đề xuất khi bản vẽ thiếu** (giả định kiến trúc do Agent đề xuất, đặt ở một file `dxf_engine/defaults.py`, kỹ sư sửa được hết): cao tầng 3300; sàn 120; cửa đi cao 2200; cửa sổ cao 1800, bệ 900; tường lửng 1100; tường chắn mái 600 mm. Trần: mặc định không có, kỹ sư nhập cao độ nếu có. Chiều cao nội thất theo loại: giường 500, bàn 750, bàn bếp và chậu rửa 850, tủ 2200 mm.
