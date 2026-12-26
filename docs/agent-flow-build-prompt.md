# Lệnh làm việc: luồng thiết kế không khóa phase và lõi agent trong Workbench

Người dùng đã chốt hướng này ngày 2026-12-26. Bạn là người viết code. Việc chia làm hai phần:

- **Phần A:** khảo sát, viết tài liệu và kế hoạch. Xong thì **dừng, chờ người dùng duyệt**.
- **Phần B:** code từng feature theo kế hoạch đã duyệt.

Chưa được duyệt phần A thì không viết code, migration hay sửa script kiểm tra.

## 1. Người dùng muốn gì

Thiết kế điện bằng cách trò chuyện với agent từ đầu đến cuối, giống Claude Code:

1. Kỹ sư mở phiên trong Workbench và yêu cầu thiết kế điện.
2. Agent gửi bảng hỏi ngay trong chat để kỹ sư tick.
3. Với mỗi phase (thiết bị → tủ điện → đi tuyến → sizing): agent gọi engine, tự rà và chỉnh cho hợp lý, trình kết quả kèm danh sách đã chỉnh.
4. Kỹ sư "đồng ý, đi tiếp". Đây là mốc tạm, **không khóa gì**.
5. Ở bất kỳ phase nào, kỹ sư và agent vẫn sửa được phần thuộc phase khác.
6. Agent dừng khi xong cả hệ thống. Kỹ sư **duyệt thật một lần ở cuối**.

## 2. Quyết định đã chốt (không hỏi lại)

**Luồng và duyệt**

- Bỏ điều kiện "mọi phase trước phải được duyệt" và việc phải mở lại, duyệt lại từng phase.
- Duyệt cuối là nút bấm của kỹ sư. Nó chốt một bộ version khớp nhau của mọi phase, bắt buộc hết lỗi, rồi mới ghi IFC và cho xuất hồ sơ. Agent không có tool duyệt, áp dụng hay xuất, và lời "đồng ý" trong chat không được tính là duyệt cuối.
- Sửa sau khi duyệt cuối tạo bản nháp mới. Bản đã duyệt và lịch sử revision giữ nguyên.
- Còn lỗi vẫn đi tiếp được, trừ khi phase sau không chạy nổi (ví dụ chưa có tủ tổng). Khi đó agent hỏi kỹ sư.

**Tính lại khi sửa phase trước**

- Bỏ khóa nhưng vẫn theo dõi phụ thuộc. Phần bị ảnh hưởng được đánh dấu "cần cập nhật" và tính lại theo đợt: khi sửa xong một loạt, khi chuyển phase, hoặc khi kỹ sư yêu cầu. Sau đó báo những gì đã đổi.
- Chỉ tính lại phần bị ảnh hưởng:

| Thay đổi | Tính lại |
|---|---|
| Dời thiết bị trong cùng mạch | Tuyến, cáp và CB của mạch đó |
| Đổi công suất, thêm hoặc xóa thiết bị | Mạch đó và các feeder phía trên tới tủ tổng |
| Chuyển thiết bị sang mạch khác | Hai mạch và các feeder liên quan |
| Dời tủ hoặc trục đứng | Mọi tuyến đi qua đó |

- Sau mỗi lần tính lại vẫn kiểm tra sụt áp, ngắn mạch, tủ và ống/máng trên toàn hệ thống.

**Quyền của agent**

- Trong phase đang làm: agent tự chỉnh theo danh sách kiểm tra rõ ràng, liệt kê thay đổi kèm lý do, và mọi thay đổi hoàn tác được.
- Muốn sửa phần thuộc phase trước theo ý mình: agent phải đề xuất trong chat và chờ kỹ sư đồng ý. Nếu chính kỹ sư yêu cầu sửa thì làm luôn.
- Chỗ agent tự ý sửa **không tự khóa**. Chỗ sửa theo yêu cầu của kỹ sư thì khóa. Điều này thay quy tắc tự khóa của M25.
- Không sửa trường kỹ sư đã khóa. Nếu trường đó gây lỗi thì chỉ báo.

**Đề xuất có số liệu**

Ví dụ: khi rà đi tuyến, agent thấy ổ cắm đặt bất lợi thì đề xuất vị trí mới.

- Engine phát hiện vấn đề (tuyến dài bất thường, đi vòng, không có đường, sụt áp gần giới hạn), tìm vị trí hợp lệ và tính thử mà không lưu. Agent chỉ chọn và giải thích, không tự nghĩ ra tọa độ hay con số. Ngưỡng lấy từ playbook.
- Thẻ đề xuất có trước/sau (chiều dài dây, sụt áp…), các nút `Đồng ý`, `Giữ nguyên`, `Chọn vị trí khác`, và hiện vị trí cũ/mới trên mặt bằng.
- Đồng ý thì áp dụng thao tác trong đề xuất rồi tính lại phần liên quan. Nếu bản nháp đã đổi so với lúc đề xuất thì phải tính thử lại.
- Gom đề xuất ở cuối lượt rà, xếp theo lợi ích, bỏ cải thiện nhỏ. Đã chọn "Giữ nguyên" thì không hỏi lại, trừ khi tình hình đổi.
- Cơ chế dùng chung cho mọi phase, ví dụ tách mạch quá tải hoặc dời tủ tầng.

**Lõi agent**

- Chat nằm trong Workbench, cạnh mặt bằng và SLD. Bảng hỏi, nút đi tiếp, danh sách thay đổi và thẻ đề xuất hiện trong chat. Agent biết các thay đổi kỹ sư làm trên mặt bằng.
- Giữ MCP bên cạnh. Lõi agent và MCP dùng chung logic tool và skill, không chép thành hai bản. MCP phải chạy được với luồng mới.
- Model: **Qwen3.8-27B miễn phí của Alibaba Cloud Model Studio, vùng Singapore**, qua API kiểu OpenAI. Không dùng OpenRouter. Sau này đổi sang vLLM tự host chỉ bằng cấu hình địa chỉ, khóa và tên model.
- Model phải nhận được ảnh. Ảnh chỉ để hiểu ngữ cảnh; tọa độ, kích thước và số lượng luôn lấy từ engine và dữ liệu.
- Phần miễn phí khoảng 1 triệu token, tức khoảng 25 lượt gọi cỡ 40.000 token. Vì vậy phát triển và test bằng **LLM giả theo kịch bản**; mỗi lượt chỉ gửi tool và dữ liệu cần thiết; rút gọn lịch sử; đếm token và có trần cho mỗi phiên.
- Thứ tự: **đổi luồng trước, lõi agent sau.**

## 3. Hiện trạng đã kiểm (đối chiếu lại nếu code đã đổi)

- `workflow/pipeline.py`: `TRANSITIONS` đòi `upstream_approved` khi chạy phase, và `MODIFY_DRAFT` chỉ cho `in_review`. `workflow/orchestrator.py`: `approve()`, `reopen()`, `_auto_reconcile()`; duyệt routing tự chạy sizing.
- `approved_rows()` trong `workflow/runtime_routing.py` và `workflow/runtime_sizing.py`, cùng `workflow/runtime_panels.py`, chỉ đọc bản đã duyệt của phase trước.
- RPC `design_approve_revision` (`supabase/migrations/20261201000000_runtime_schema.sql`) cũng ép phase trước phải `approved`. Đổi bằng migration mới, không sửa migration cũ.
- Đối soát từng phần mới có cho tủ điện: `engines/reconcile/`. Bảng phụ thuộc: `docs/architecture.md` §5.3–5.4.
- Sizing đã có `mode="affected_only"` và `affected_owner_ids` (`engines/sizing/runner.py`), nhưng chỉ dùng khi sửa ngay trong sizing.
- Routing chưa tính lại từng mạch: `_reroute()` (`tools/phase3/routing_drafts.py`) đi lại cả nhóm mạch nhánh. Đổi thiết bị làm đổi `routing_graph_revision()` (`engines/routing/graph.py`) nên đồ thị phải dựng lại. Đây là rủi ro kỹ thuật lớn nhất.
- `pipeline_propose_change` (`tools/common/pipeline_tools.py`) chỉ chứa lời văn và chỉ nhắm vào phase đã duyệt.
- `HostTools` (`workflow/host_tools.py`) có 25 tool, schema khoảng 32.000 ký tự. Khóa của host: `contracts/locks.py`.
- `stage_start(devices)` từng đo 265 giây trên IFC lớn, nên chat phải báo tiến độ và không treo.
- Chính sách hiện tại cấm lõi agent: `AGENTS.md` §2 và §3, `docs/mcp-architecture.md` §1, §2, §6, và `GLOBAL_FORBIDDEN` trong `scripts/check_architecture.py`.
- Vòng lặp agent cũ xem bằng `git show fdeb9e8:agent/agent.py`, `agent/trace.py`, `agent/context_builder.py`. Chỉ tham khảo, không khôi phục nguyên trạng.
- Có sẵn một số test lỗi từ trước, liệt kê ở `session-handoff.md`. Không tính là lỗi mới, không xóa test.

## 4. Phần A: tài liệu và kế hoạch

1. Làm quy trình khởi động ở `AGENTS.md` §1. Grep trước, chỉ đọc đoạn cần trong các tài liệu dài.
2. Viết `docs/agent-flow.md`, gồm:
   - Trạng thái mới của phase và phiên, bảng chuyển trạng thái, ý nghĩa của "đồng ý, đi tiếp", "cần cập nhật" và "duyệt cuối".
   - Phase sau đọc version nào của phase trước; cách bảo đảm bộ version khớp nhau; xử lý khi kỹ sư và agent sửa cùng lúc.
   - Đồ thị phụ thuộc và phạm vi tính lại. Riêng routing: ít nhất hai cách làm, có số đo thời gian trên IFC mẫu, và đề xuất một cách.
   - Contract của đề xuất, tính thử và danh sách thay đổi.
   - Lõi agent: vị trí package và quyền import, vòng lặp, giao diện provider, LLM giả, lưu hội thoại ở Supabase, hủy và tiếp tục phiên, giới hạn token, ghi vết không lộ bí mật.
   - Danh sách kiểm tra khi agent tự rà ở từng phase; ghi rõ mục nào engine kiểm, mục nào LLM đánh giá.
   - Phác thảo giao diện chat, thẻ bảng hỏi, thẻ đề xuất và nút duyệt cuối.
   - Ảnh hưởng tới MCP, skill, dữ liệu project cũ và test hiện có.
3. Kiểm trên tài liệu chính thức của Alibaba: tên model, địa chỉ API vùng Singapore, gọi tool, gửi ảnh, chế độ suy luận, hạn mức miễn phí, chế độ "Free Quota Only" và chính sách dùng dữ liệu. Không dựa vào trí nhớ; điều gì chưa xác nhận được thì ghi rõ.
4. Soạn **bản đề xuất thay đổi** cho `AGENTS.md`, `docs/mcp-architecture.md`, `docs/architecture.md`, `sprint-contract.md` và quy tắc kiến trúc, đặt trong phụ lục của `docs/agent-flow.md`. Chưa sửa các file đó.
5. Chia feature nhỏ, mỗi feature kiểm chứng riêng được, kèm tiêu chí chấp nhận và test. Mã `M31` đã dành cho phần DXF, nên bắt đầu từ `M32`. Thứ tự gợi ý:
   1. Bỏ khóa giữa các phase, phase sau đọc bản nháp hiện tại
   2. Theo dõi phụ thuộc và tính lại từng phần, gồm routing từng mạch
   3. Duyệt cuối một lần và xuất hồ sơ
   4. Workbench theo luồng mới
   5. Tính thử và đề xuất có thao tác
   6. Lõi agent với LLM giả
   7. Chat và bảng hỏi trong Workbench
   8. Agent tự rà từng phase và đề xuất trong chat
   9. Nối Qwen, bộ tình huống tiếng Việt để đánh giá
6. **Dừng.** Báo cáo ngắn: quyết định thiết kế chính, số đo routing, rủi ro, và các câu hỏi thật sự cần người dùng trả lời, mỗi câu kèm đề xuất.

## 5. Phần B: code sau khi được duyệt

1. Áp các thay đổi tài liệu và quy tắc kiến trúc đã duyệt, thêm feature vào `feature_list.json`. Quy tắc mới chỉ cho phép SDK LLM trong package của lõi agent, không nới cho chỗ khác.
2. Mỗi lần một feature, theo `AGENTS.md` §2–§7. Hỏi người dùng trước khi tạo nhánh mới từ nhánh hiện tại; commit sau mỗi feature đạt kiểm tra; không push.
3. Test tối thiểu cho phần luồng:
   - Dời ổ cắm khi đang ở sizing: chỉ mạch đó đổi tuyến, cáp và CB; các mạch khác giữ nguyên; kiểm tra toàn hệ thống vẫn chạy.
   - Đổi công suất: feeder phía trên được tính lại.
   - Trường kỹ sư khóa được giữ sau khi tính lại; xung đột được báo.
   - Duyệt cuối bị từ chối khi còn lỗi, còn phần "cần cập nhật" hoặc version không khớp.
   - Agent không gọi được thao tác duyệt, áp dụng, xuất bằng bất kỳ đường nào.
4. Test tối thiểu cho lõi agent, dùng LLM giả: gọi sai tham số, `VERSION_CONFLICT`, `LOCK_CONFLICT`, engine lỗi, hết trần token, hủy giữa chừng, khởi động lại rồi tiếp tục phiên, chữ trong IFC chứa lệnh giả.
5. Thay đổi giao diện phải mở Workbench bằng trình duyệt để kiểm.

## 6. Giới hạn

- Gọi Qwen thật chỉ khi người dùng cho phép trong phiên, và phải nói trước ước tính số token. Người dùng tự tạo khóa và điền vào `.env`; không in, log hay commit khóa. Chỉ thêm tên biến vào `.env.example`.
- Không gửi bản vẽ công trình thật lên API miễn phí. Dùng `tests/fixtures/Ifc4_SampleHouse.ifc`. Muốn dùng `ctr_tran_gia*.ifc` thì hỏi người dùng trước.
- Không đụng Supabase project chính. Migration chỉ thêm mới và chỉ áp lên project test qua `scripts/test-db.sh`.
- Không commit các file sẵn có của người dùng ngoài phạm vi: `.gitignore`, `.claude/`, `.graphifyignore`, `plugin/.mcp.json`, `tempCodeRunnerFile.python`, `*.xlsx`, `tests/fixtures/ctr_tran_gia.*`.
- Không ghi cứng giá trị kỹ thuật điện. Thiếu tham số thì đề xuất tham số playbook mới và hỏi người dùng giá trị.
- Không đổi thuật toán engine ngoài phần cần cho tính lại từng phần và tính thử.
- Báo đúng kết quả: test lỗi thì ghi là lỗi, chưa kiểm thì ghi là chưa kiểm.
