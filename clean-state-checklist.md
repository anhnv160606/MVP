# Clean state checklist

Chạy hết danh sách này trước khi kết thúc phiên. Mục nào không đạt phải sửa, hoặc ghi rõ trong báo cáo cuối phiên và `session-handoff.md`.

## Repository

- [ ] `git status` chỉ còn những thay đổi thuộc feature đang làm (hoặc đã commit hết).
- [ ] Không có file rác ở gốc repo hoặc trong package (file nháp, `*.bak`, `out.txt`, ảnh chụp màn hình, IFC tạm).
- [ ] Không commit `.env`, key, token, dump dữ liệu Supabase.
- [ ] File IFC mới chỉ nằm trong `tests/fixtures/` và nhỏ hơn 50 MB.
- [ ] Không có `print()` gỡ lỗi, `breakpoint()`, code bị comment-out để lại.
- [ ] Mọi `TODO`/`FIXME` mới có mã feature, ví dụ `# TODO(M03): ...`.
- [ ] Migration chỉ được thêm mới; không sửa migration cũ.

## Kiểm tra

- [ ] `bash init.sh` thoát 0.
- [ ] `bash scripts/check.sh` đạt.
- [ ] `bash scripts/check-architecture.sh` đạt; baseline không tăng.
- [ ] Các mức kiểm chứng của feature đã chạy đúng thứ tự (unit → integration → e2e).
- [ ] Không có test mới bị `skip`/`xfail` mà thiếu lý do.

## Trạng thái và tài liệu

- [ ] `feature_list.json` cập nhật `status`, `evidence`, `notes`; `scripts/validate_feature_list.py` đạt.
- [ ] `plugin/skills/` khớp tên, tham số, kết quả tool nếu có đổi tool.
- [ ] `docs/` cập nhật nếu thay đổi kiến trúc, contract, schema, vận hành.
- [ ] `session-handoff.md` có mục mới ở đầu: đã làm, còn lại, blocker/quyết định, file đã sửa, benchmark.

## Môi trường chạy

- [ ] Không còn process nền do phiên khởi động (uvicorn, MCP server, stdio bridge).
- [ ] Không còn tunnel nào mở ra Internet.
- [ ] Dữ liệu tạm chỉ nằm trong `data/` (cache, xóa được) hoặc thư mục tạm của hệ điều hành.
- [ ] Không có dữ liệu thử trên Supabase project chính.
- [ ] Project test không còn project `pytest-*` sót lại (`uv run python scripts/cleanup_test_cloud.py --check` thoát 0).
- [ ] Không có lệnh `supabase link` nào đã chạy (`supabase/.temp/project-ref` không đổi).
- [ ] Repository khởi động lại được theo đường chuẩn: clone → `bash init.sh` → đọc `AGENTS.md`.
