# Điểm quyết định 2: đo trên nhà thật (M10)

Mục đích: có số liệu để quyết **tiếp tục, đổi hướng hay dừng** hướng "host AI + MCP + Workbench" (`docs/implementation-plan.md`). Chuẩn so sánh: `docs/PRODUCT.md` §7.

Ai làm: người dùng đóng vai kỹ sư và dùng host AI thật. Agent chỉ dựng công cụ đo. Gọi host AI thật chỉ chạy khi người dùng cho phép (AGENTS.md §4).

## 1. Ma trận chạy

| IFC | Host | Số lượt |
|---|---|---|
| Nhà 3 tầng (`tests/fixtures/…` hoặc file thật của người dùng) | Claude Desktop | 1 |
| Nhà 3 tầng | Claude Code hoặc ChatGPT | 1 |
| Nhà 5 tầng (`ctr_tran_gia_hop_ky_thuat.ifc` hoặc file thật) | Claude Desktop | 1 |
| Nhà 5 tầng | Claude Code hoặc ChatGPT | 1 |

Ít nhất mỗi IFC một host. Mỗi lượt tạo project mới, mỗi lượt một chat mới.

## 2. Chuẩn bị mỗi lượt

1. `uv run python scripts/check_playbook_ready.py`: phải báo đủ bảng và tham số.
2. `uv run python scripts/start_local.py`: bật Workbench và MCP. Log tool call ghi vào `data/logs/app.jsonl`.
3. Workbench: tạo project, đặt tên `dp2-<ifc>-<host>`, tải IFC, ghi lại `project_id`.

## 3. Bộ bài (câu chat cố định)

Gõ đúng các câu sau, theo thứ tự. Câu trong ngoặc vuông là việc kỹ sư làm ở Workbench.

1. "Thiết kế điện cho project dp2-<ifc>-<host>. Hỏi tôi những gì IFC không tự suy ra được."
2. Trả lời câu hỏi của AI bằng thông tin thật của nhà. [Mở link, kiểm tra, **Nộp** bảng hỏi.]
3. "Đã nộp bảng hỏi, làm bước đặt thiết bị."
4. "Cho tôi xem mặt bằng tầng 1." (thử `design_view`) [Xem mặt bằng, sửa chỗ sai, **Duyệt**.]
5. [Đặt **tủ tổng** trên mặt bằng.] "Đã duyệt thiết bị và đặt tủ tổng, làm bước phân tủ."
6. "Vì sao mạch đèn tầng 2 lại chung với mạch đèn cầu thang?" (hỏi giải thích) [Sửa, **Duyệt**.]
7. "Đã duyệt, làm bước đi tuyến." [Chọn và khóa trục nếu cần, **Duyệt**. Sizing tự chạy.]
8. "Giải thích cáp và CB của mạch ổ cắm bếp." [**Duyệt** sizing, bấm **Xuất**.]
9. Rollback một lần (§7.4): [**Mở lại** stage devices, dời một đèn, **Duyệt**.] "Tôi vừa dời đèn, cập nhật các bước sau." Kiểm tra chỗ đã sửa tay ở các mạch không liên quan còn nguyên.

Ghi chú mọi lần AI: bỏ phòng, quên `stage_submit`, đề nghị tự duyệt hoặc xuất, bịa số liệu, host báo hết giờ.

## 4. Đo

Sau khi xuất xong:

```bash
uv run python scripts/measure_run.py --project <project_id> --host claude-desktop --ifc nha-3-tang
```

Script chỉ đọc và ghi kết quả vào `data/measurements/<project>-<host>.json`:

- Tool call: số lần gọi theo tool, số lỗi theo mã, tổng và lớn nhất thời gian tool, khoảng thời gian từ lần gọi đầu tới lần cuối (đọc log MCP).
- Chỗ kỹ sư sửa: số mạch kỹ sư sửa (ở mạch, tuyến hoặc dòng sizing của mạch) trên tổng số mạch không dự phòng, so với ngưỡng < 20 % (§7.1). Ngoài ra đếm thiết bị và tủ kỹ sư sửa, và số revision theo người tạo.
- Bảng tính tay `…-handcalc.csv`: 10 mạch chọn ngẫu nhiên (hạt giống cố định). Kỹ sư điền các cột `_hand` (Ib, In, tiết diện, ΔU tổng), rồi chạy lại lệnh trên để ra sai lệch lớn nhất, so với ngưỡng < 2 % (§7.3).

Mở `model.ifc` đã xuất trong Revit. Kiểm tra cáp, ống/máng, tủ có đúng tầng không (§7.2), ghi lại có hay không.

## 5. Bảng kết quả

Mỗi lượt dán một dòng do `measure_run.py` in ra, rồi thêm các cột tay:

| IFC | Host | Xong luồng | Tool call | Lỗi tool | Thời gian tool (s) | Từ đầu tới cuối (s) | Mạch kỹ sư sửa | Lệch tính tay lớn nhất | Revit đúng tầng | Rollback giữ chỉnh tay | Ghi chú |
|---|---|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | | |

## 6. Quyết định

| Kết quả | Đề xuất |
|---|---|
| Cả hai IFC xong luồng; mạch kỹ sư sửa < 20 %; lệch tính tay < 2 %; Revit đúng tầng; rollback giữ chỉnh tay | **Tiếp tục**: làm M11, mở rộng host |
| Xong luồng nhưng sửa ≥ 20 % mạch, hoặc AI hay sai quy trình | **Đổi hướng có giới hạn**: sửa engine/playbook (nếu lỗi nằm ở phương án) hoặc skill (nếu lỗi nằm ở quy trình), rồi đo lại |
| Không xong luồng do host (hết giờ, không theo quy trình) dù đã sửa skill | **Cân nhắc dừng hướng host AI**: giữ Workbench và engine, bỏ MCP |
| Lệch tính tay ≥ 2 % | Lỗi engine sizing: sửa trước mọi việc khác |

Ghi đề xuất kèm số liệu vào `session-handoff.md` và `feature_list.json` (M10).
