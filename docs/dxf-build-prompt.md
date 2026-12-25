# Lệnh làm việc: M26 → M30 trong một phiên

Làm lần lượt M26 → M30 (dựng IFC4 từ mặt bằng DXF) trong **một phiên, không có người trực**. Kế hoạch và giao diện M29 đã được duyệt.

## Tự quyết, không hỏi

- Không dùng câu hỏi, không dừng chờ xác nhận. Gặp chỗ chưa rõ: theo `docs/dxf-import-plan.md`, rồi thứ tự ưu tiên tài liệu ở `AGENTS.md`; vẫn chưa rõ thì chọn cách đơn giản, dễ đảo ngược và ghi vào `session-handoff.md`.
- Bị chặn (mạng, quyền, Supabase): thử lại tối đa 2 lần, ghi lại rồi làm phần không phụ thuộc. Lệnh bị từ chối quyền thì không tìm đường vòng.
- Vẫn cấm: đụng Supabase project chính, push, force, viết lại lịch sử git, xóa hay sửa file ngoài phạm vi. Test không đạt thì ghi là không đạt.
- Ngữ cảnh bị rút gọn: đọc lại file này, `git log --oneline -10` và trạng thái M26–M30, rồi làm tiếp từ feature đầu tiên chưa xong.

## Đọc gì

Danh sách này thay cho `AGENTS.md` §1:

- `AGENTS.md`, `docs/dxf-import-plan.md` (mục 11 là các điểm đã kiểm, không khảo sát lại), `tests/fixtures/dxf/README.md`.
- `feature_list.json`: chỉ M26–M30. `session-handoff.md`: chỉ mục trên cùng.
- Code: grep trước, đọc đúng đoạn cần. Không đọc toàn bộ `docs/architecture.md`, `docs/mcp-architecture.md`, `plan.js`, `app.js`, file `.dxf`, `.ifc`.

## Bước 0 — Nền

Đã có commit M26 thì bỏ qua bước này.

1. Tạo nhánh `feat/dxf-import` từ nhánh hiện tại. Commit tài liệu và file mẫu: `docs/dxf-import-plan.md`, `docs/dxf-build-prompt.md`, `docs/PRODUCT.md`, `docs/architecture.md`, `sprint-contract.md`, `feature_list.json`, `session-handoff.md`, `scripts/ifc_to_dxf_sample.py`, `tests/fixtures/dxf/`. Không commit thay đổi khác của người dùng (`.gitignore`, `plugin/.mcp.json`, `.claude/`, `ctr_tran_gia.*`, `*.xlsx`…).
2. **Thay hẳn `tests/fixtures/ctr.ifc` bằng `tests/fixtures/ctr_tran_gia_hop_ky_thuat.ifc`** (người dùng yêu cầu 2026-12-26). Commit riêng, gồm cả việc xóa `ctr.ifc` và thêm file mới (56 MB, bằng cỡ file cũ).
   - Đổi đường dẫn ở: `tests/integration/conftest.py`, `tests/integration/phase0/test_upload.py`, `tests/integration/phase3/{conftest,test_graph_on_fixture,test_route_feeders}.py`, `tests/unit/ifc_engine/test_ceiling_zones.py`, `tests/unit/phase0/test_survey.py`, `tests/unit/phase1/test_void_room.py`. Giữ tên biến và fixture `ctr`.
   - Sửa chữ `ctr.ifc` ở `AGENTS.md` §4.2, `pyproject.toml`, `docs/codebase-map.md`, `docs/browser-checklist.md`, `docs/decision-point-{1,2}.md`, `docs/try-it.md`, `docs/implementation-plan.md`. Không sửa migration, `docs/playbook-assumptions.md`, số đo cũ và lịch sử.
   - File mới giữ mọi GlobalId của file cũ, chỉ **thêm** 9 trần thạch cao, 6 tường hộp, 2 `IfcSpace` "HỘP KỸ THUẬT" (tầng 1, tầng 2) và 2 lỗ sàn. Chỉ đổi giá trị kỳ vọng khi giải thích được bằng các phần thêm này, ghi từng chỗ vào handoff. Lệch vì lý do khác là lỗi thật: giữ test, ghi lại.
3. `bash init.sh`, rồi chạy lượt đầy đủ để lấy mốc M03–M25: `tests/unit`, `tests/integration --run-cloud`, `tests/e2e`. Chạy nền, log ra scratchpad, chạy cả ba dù mức trước lỗi, không sửa code khi đang chạy. Integration từng mất hơn 1 giờ.
4. Chỉ đọc dòng tổng kết và tên test lỗi. Ghi danh sách lỗi có sẵn vào handoff. Không sửa lỗi M03–M25, trừ khi do đổi IFC mẫu hoặc chặn M26–M30.

## Mỗi feature

1. Đọc `acceptance_criteria`, đặt `in_progress`, viết code và test.
2. Chạy test liên quan (`-q --tb=short`), ruff và mypy trên phần đã sửa. Unit test phần DXF dùng `tests/fixtures/dxf/expected.json`, không mở IFC 56 MB, xong dưới 1 phút.
3. Dùng lại code có sẵn: `BuildingReader`, `ifc_engine/writers/common.py`, `ids.py`, `ifc_upload_architecture()`, trình xem 3D. Không viết khung cho việc chưa cần; không làm M31.
4. Không đạt ngưỡng thì sửa thuật toán; không nới ngưỡng, không sửa file mẫu cho dễ đạt. Sau 3 cách khác nhau vẫn không đạt: ghi số đo thật, làm tiếp.
5. `bash scripts/check-architecture.sh`, commit một lần, ghi tối đa 5 dòng vào handoff, sang feature kế.

Riêng:
- **M28**: ghi kết quả chạy 4 engine đặt thiết bị vào handoff, không dừng.
- **M29**: màn hình DXF ở file JS riêng, sửa ít nhất vào `app.js`. Kiểm bằng trình duyệt với file mẫu. Migration chỉ thêm mới, chỉ áp lên project test qua `scripts/test-db.sh`.

## Kết thúc

1. Chạy lại lượt đầy đủ như bước 0, so với mốc, sửa lỗi mới do M26–M30.
2. Đặt `pass` chỉ khi đủ `AGENTS.md` §4 và §6; còn lại giữ `in_progress`, ghi lý do.
3. Cập nhật `docs/architecture.md` §9, handoff. Commit, không push.
4. Báo cáo dưới 20 dòng: làm được gì, số đo so với ngưỡng, test còn lỗi, điều đã tự quyết, việc người dùng cần làm.

## Tiết kiệm token

- Không dùng subagent. Không in log dài, JSON lớn hay nội dung file; đầu ra mỗi lệnh khoảng 30 dòng trở xuống.
- Gộp các lệnh đọc độc lập. Không đọc lại file vừa sửa. Không chạy lại test đã đạt khi code liên quan không đổi.
- Máy ít RAM: tối đa 2 tiến trình Python song song; đặt `PYTHONUTF8=1`.
- Giữa chừng chỉ báo một câu khi xong mỗi feature.
