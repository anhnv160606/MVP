"""Environment configuration shared by the Workbench API and the MCP server."""

import base64
import json
from typing import Literal
from uuid import UUID

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
        case_sensitive=False,
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["debug", "info", "warning", "error", "critical"] = "info"
    supabase_url: HttpUrl | None = None
    supabase_key: SecretStr | None = None
    workspace_dir: str = "data/projects"
    api_token: SecretStr | None = None
    # Người duyệt của API local (§16.1): ghi vào design_revisions.reviewed_by khi kỹ sư bấm Duyệt.
    local_reviewer_id: UUID = UUID("00000000-0000-4000-8000-000000000001")
    # docs/mcp-architecture.md §2, §6: Workbench ở 8000, MCP ở 8001, chỉ bind localhost.
    workbench_url: str = "http://127.0.0.1:8000"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001
    # M08: token Bearer cho /mcp. Bắt buộc khi bind ngoài localhost hoặc quảng bá MCP_PUBLIC_URL.
    mcp_auth_token: SecretStr | None = None
    # M08: URL /mcp mà host bên ngoài dùng (tunnel HTTPS), ví dụ https://xxx.trycloudflare.com/mcp.
    mcp_public_url: str | None = None
    # M07: WebSocket của Workbench đọc lại stage_states mỗi chừng này giây để thấy draft/phiên do
    # tiến trình MCP ghi (hai tiến trình khác nhau). 0 = tắt. Tham số giao diện, không phải kỹ thuật điện.
    workbench_state_poll_s: float = 3.0
    # Tên host (không kèm cổng) được nhận ở header Host/Origin của cả hai cổng; chống DNS rebinding.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]"]

    # docs/agent-flow.md §6: agent thiết kế trong Workbench, API kiểu OpenAI. Đổi nhà cung cấp hay vLLM tự
    # host chỉ bằng ba giá trị này. Thiếu một trong ba: chat báo cách cấu hình, phần khác vẫn chạy.
    llm_base_url: HttpUrl | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str | None = None
    # Trần token mỗi hội thoại; kỹ sư quyết định nâng khi chạm.
    agent_max_session_tokens: int = Field(default=500_000, ge=1_000)
    agent_max_turn_tokens: int = Field(default=120_000, ge=1_000)
    # M59: cho model xem ảnh từng phòng. Ảnh là bản vẽ của công trình: AGENTS.md §9.
    agent_room_images: bool = False

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)

    @property
    def mcp_url(self) -> str:
        return f"http://{self.mcp_host}:{self.mcp_port}/mcp"

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    @property
    def supabase_server_key_configured(self) -> bool:
        """Recognize privileged server-key formats without exposing their contents.

        This is a local format check, not token verification or a network probe.
        Public keys can still be used by standalone read-only Playbook clients.
        """
        if not self.supabase_configured:
            return False
        key = self.supabase_key.get_secret_value().strip()
        if key.startswith("sb_secret_"):
            return True
        if key.count(".") == 2:
            try:
                payload = key.split(".")[1]
                claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
                return isinstance(claims, dict) and claims.get("role") == "service_role"
            except (ValueError, UnicodeDecodeError):
                return False
        return False


if __name__ == "__main__":
    settings = Settings()
    print(settings.supabase_configured)
