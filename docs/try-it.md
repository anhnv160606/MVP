# Thử nhanh: gắn Claude hoặc ChatGPT vào thiết kế điện

Trang này dành cho người muốn tự đóng vai **kỹ sư** dùng AI của mình (Claude Code, Claude Desktop, ChatGPT) để thiết kế điện cho một file IFC. AI chạy tool qua MCP. Kỹ sư xem, sửa, **duyệt** và xuất hồ sơ ở Workbench (trình duyệt). Kiến trúc: `docs/mcp-architecture.md`.

## 1. Chuẩn bị (một lần)

```bash
bash init.sh                                       # cài dependency, kiểm tra .env
uv run python scripts/check_playbook_ready.py      # chỉ đọc: playbook đủ bảng, tham số cho cả luồng?
uv run python scripts/build_plugins.py             # sinh gói Claude Desktop, ChatGPT vào dist/plugins/
```

`check_playbook_ready.py` báo `TRỐNG` hoặc `THIẾU` thì stage tương ứng sẽ dừng ở `PLAYBOOK_MISSING_DATA`.

## 2. Bật server (mỗi lần thử)

```bash
uv run python scripts/start_local.py
```

Lệnh này bật Workbench `http://127.0.0.1:8000` và MCP `http://127.0.0.1:8001/mcp`; Ctrl+C tắt cả hai. Log nằm ở `data/logs/workbench.out` và `data/logs/mcp.out`.

## 3. Nối AI

| Host | Cách nối | Skill |
|---|---|---|
| **Claude Code** | `claude plugin marketplace add <đường dẫn repo>` rồi `claude plugin install electrical-design@mvp-electrical`. Plugin `plugin/` đã khai server HTTP `http://127.0.0.1:8001/mcp` (`plugin/.mcp.json`). | Có sẵn trong plugin |
| **Claude Desktop** | `uv run python scripts/build_plugins.py --install-claude-desktop`. Script ghi `electrical-design` vào `claude_desktop_config.json` (có sao lưu): cầu nối `electrical-mcp stdio` chạy bằng `uv` của máy này. Sau đó **thoát hẳn** rồi mở lại Claude Desktop (xem 3.1). | Không bắt buộc (3.1). Tải từng file `dist/plugins/claude-desktop/skills/*.zip` lên nơi bản Claude Desktop của bạn để skill |
| **ChatGPT** (desktop, cần gói cho phép MCP tùy chỉnh, K4) | Dùng Secure MCP Tunnel của OpenAI. Lấy `tunnel_id` trong Platform. Cài `tunnel-client` theo [trang Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels), `init` một profile với `--tunnel-id <id> --mcp-server-url http://127.0.0.1:8001/mcp`, kiểm bằng `tunnel-client doctor --profile <tên> --explain`, rồi `tunnel-client run --profile <tên>`. Chưa thử trên tài khoản thật. Trong ChatGPT: Plugins → + → Add custom MCP server → Connection: Tunnel. Server vẫn chỉ nghe ở localhost. | Marketplace cục bộ `dist/plugins/chatgpt/` (`.agents/plugins/marketplace.json`) |

### 3.1 Claude Desktop: những chỗ hay vướng (lượt chạy thử 2026-12-23)

- **Đóng cửa sổ chưa phải là thoát.** Claude Desktop vẫn chạy dưới khay hệ thống (góc phải thanh tác vụ Windows). Bấm chuột phải vào biểu tượng Claude ở khay → **Quit**, rồi mở lại. Không làm vậy thì app không đọc lại `claude_desktop_config.json` và không thấy server `electrical-design`.
- **Kiểm tra đã nối:** trong ô chat, bấm nút công cụ (biểu tượng thanh trượt hoặc dấu +) và tìm `electrical-design` trong danh sách connector/tool. Không thấy thì xem log `data/logs/mcp.out` và chắc rằng `start_local.py` đang chạy.
- **Mục Skills đổi chỗ theo phiên bản.** Có bản để ở Settings → Capabilities, có bản chuyển sang mục Plugins hoặc Customize ở thanh bên trái, có bản không có. Không thấy thì **bỏ qua**: thiếu skill, server vẫn gửi hướng dẫn cơ bản (thứ tự stage, không tự duyệt, đưa link Workbench), AI chỉ kém khéo hơn khi hỏi bảng hỏi.
- **Dùng chế độ Chat, không dùng Code.** Ở trên cùng cửa sổ có thể có các tab Chat / Cowork / Code. Thiết kế điện chạy trong **Chat**. Chế độ Code dành cho lập trình, cấu hình tool riêng; kỹ sư không cần mở.

Khi muốn mở `/mcp` qua tunnel HTTPS công khai (ví dụ cloudflared):

1. Đặt `MCP_AUTH_TOKEN` (tạo bằng `uv run electrical-mcp token`) và `MCP_PUBLIC_URL=https://<tên>/mcp` trong `.env`.
2. Tunnel chỉ trỏ vào cổng 8001.
3. Thiếu token thì `electrical-mcp serve` từ chối khởi động. Request không có `Authorization: Bearer <token>` nhận 401. Mọi đường dẫn Workbench qua cổng này trả 404.
4. Claude Code đọc token từ biến môi trường `MCP_AUTH_TOKEN` (`plugin/.mcp.json`). ChatGPT không nhận token tĩnh: dùng Secure MCP Tunnel như trên.

## 4. Một vòng thiết kế

| Bước | Ai | Làm gì |
|---|---|---|
| 1 | Kỹ sư | Workbench: tạo project, tải IFC (IFC4) |
| 2 | Kỹ sư → AI | "Thiết kế điện cho project <tên>" |
| 3 | AI | Đọc nhà, hỏi các mục bảng hỏi IFC không suy ra được, lưu nháp, đưa link |
| 4 | Kỹ sư | Mở link, kiểm tra nhãn "Từ AI", **Nộp** bảng hỏi |
| 5 | AI | `devices`: chạy engine, giải thích, sửa nhỏ theo lời kỹ sư, nộp, đưa link |
| 6 | Kỹ sư | Xem mặt bằng, sửa nếu cần, **Duyệt**; đặt **tủ tổng** trên mặt bằng |
| 7 | AI → Kỹ sư | `panels`, rồi `routing`: như bước 5–6. Duyệt routing thì sizing tự chạy |
| 8 | Kỹ sư | Duyệt sizing, bấm **Xuất**: IFC4, SLD, bảng cáp CSV, BOQ |

AI không có tool duyệt, mở lại hay xuất. Nếu AI đề nghị tự làm những việc đó (ví dụ gọi API bằng shell trong Claude Code), đó là lỗi cần ghi lại.

Câu chat mẫu:

- "Liệt kê project thiết kế điện của tôi."
- "Phòng ngủ 2 có điều hòa 12000 BTU, bình nóng lạnh gián tiếp 20 lít."
- "Vì sao đèn phòng khách nằm ở mạch này?"
- "Đổi tên mạch đèn tầng 1 thành 'Đèn T1'."
- "Đã duyệt, làm tiếp."

## 5. Lưu ý

- `stage_start` trên IFC lớn (ví dụ `ctr.ifc`, 56 MB) mất vài phút. Nếu host báo hết giờ, bảo nó gọi lại `stage_start`: phiên đã mở sẽ trả lại ngay.
- Hệ nối đất TT cần quy tắc RCD trong playbook, nếu không sizing báo `DISCONNECTION_NOT_ASSURED`.
- Dữ liệu ghi vào Supabase của `.env`. Thử trên project test nếu không muốn đụng dữ liệu thật.
