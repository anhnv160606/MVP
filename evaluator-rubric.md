# Evaluator rubric — Bằng chứng chất lượng cuối cùng

Dùng để đánh giá **một feature** trước khi đặt `status: "pass"`, và để đánh giá cuối sprint. Người đánh giá (người dùng hoặc một Agent đánh giá độc lập) chấm từng tiêu chí dựa trên **bằng chứng có thể kiểm tra lại**, không dựa trên lời khẳng định.

## 1. Thang điểm

| Điểm | Ý nghĩa |
|---|---|
| 0 | Không đạt hoặc không có bằng chứng |
| 1 | Đạt một phần; có lỗ hổng đã ghi nhận |
| 2 | Đạt đầy đủ, có bằng chứng kiểm tra lại được |

**Ngưỡng đạt của một feature:** mọi tiêu chí **bắt buộc** (B) = 2, và không tiêu chí nào = 0.

## 2. Tiêu chí

| # | Tiêu chí | Loại | Điểm 2 khi | Bằng chứng cần nộp |
|---|---|---|---|---|
| R1 | Kiểm chứng 3 mức | B | Unit, integration, e2e liệt kê trong `verification` của feature đều đạt, chạy theo đúng thứ tự | Lệnh đã chạy + số test đạt/bỏ qua; mức không áp dụng phải ghi lý do |
| R2 | Đúng tiêu chí chấp nhận | B | Mỗi dòng `acceptance_criteria` (và `sprint-contract.md`) ánh xạ tới ít nhất một test có tên cụ thể | Bảng tiêu chí → test |
| R3 | Tuân thủ kiến trúc | B | `bash scripts/check-architecture.sh` đạt; không thêm dòng baseline; đặt code đúng thư mục theo `docs/mcp-architecture.md` §8 | Output script |
| R4 | Đúng contract | B | Input/output tool, payload, bảng, RPC khớp `docs/mcp-architecture.md` và `docs/architecture.md`; mọi lệch đã cập nhật tài liệu trong cùng thay đổi | Đường dẫn class contract + mục tài liệu |
| R5 | Chất lượng evidence | B | `evidence` đạt đủ 5 điểm của `AGENTS.md` mục 6; `scripts/validate_feature_list.py` đạt | Nội dung trường evidence |
| R6 | Đường lỗi và trường hợp biên | B | Ít nhất một test cho mỗi mã lỗi mà feature có thể sinh (§8.5) | Tên test |
| R7 | Độ tin cậy | B | Đáp ứng `docs/RELIABILITY.md`: log có ngữ cảnh, không lộ secret, idempotent khi có ghi, không trạng thái chỉ nằm ở cache | Trích log mẫu, test idempotent |
| R8 | Không hard-code giá trị kỹ thuật | B | Mọi ngưỡng/hệ số đọc từ playbook; test dùng snapshot playbook giả | Tìm kiếm số liệu trong `engines/` |
| R9 | Tính tất định | B (engine, IFC, SLD, CSV) | Chạy hai lần cho cùng output (hash) | Test so hash |
| R10 | Lint, format, type | B | `bash scripts/check.sh` đạt | Output script |
| R11 | Phạm vi | B | Chỉ sửa file thuộc feature; sửa ngoài phạm vi có lý do trong `session-handoff.md` | `git diff --stat` |
| R12 | Clean state | B | Đạt mọi mục `clean-state-checklist.md` | Checklist đã đánh dấu |
| R15 | An toàn MCP | B (feature có tool MCP) | Không có tool đặc quyền; `/mcp` và Workbench tách cổng; lỗi có mã, không lộ stack trace; skill khớp tên và tham số tool | Test danh sách tool, test skill |
| R13 | Tài liệu | K (khuyến nghị) | `docs/` cập nhật khi đổi hành vi/contract/schema | Diff tài liệu |
| R14 | Khả năng đọc | K | Tên rõ, hàm ngắn, docstring cho hàm công khai của engine | Nhận xét review |

## 3. Các tín hiệu tự động bị đánh 0

- Test bị xóa, `skip` hoặc `xfail` mới mà không có lý do trong `session-handoff.md`.
- Ngưỡng kiểm tra bị nới (ví dụ đổi giới hạn trong test cho khớp kết quả sai).
- Evidence dạng "đã implement", "chạy tốt", "đã test".
- Feature `pass` nhưng một feature trong `depends_on` chưa `pass`.
- Server tự gọi LLM, hoặc có tool MCP duyệt/áp dụng/mở lại/xuất.
- Ghi Supabase project chính trong test không có marker `live`.
- Test chạm Supabase cloud mà không có marker `cloud`, không qua guard `tests/support/cloud_guard.py`, hoặc nhắm vào project khác project test (`AGENTS.md` §4.1).

## 4. Mẫu phiếu đánh giá

```markdown
### Đánh giá Mxx — <tên> — <ngày>
| # | Điểm | Bằng chứng |
|---|---|---|
| R1 | 2 | unit 14 passed; integration 3 passed; e2e: không áp dụng (lý do: …) |
| R2 | 2 | AC1 → test_x; AC2 → test_y |
| … | | |
Kết luận: ĐẠT / KHÔNG ĐẠT. Rủi ro còn lại: …
```
