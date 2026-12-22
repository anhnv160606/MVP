"""Project dùng chung trên Supabase project test (quyết định người dùng 2026-12-22, AGENTS.md §4).

Upload IFC lên project test qua mạng chậm (~56 KB/s): mỗi IFC chỉ tải lên **một lần mỗi lượt chạy**
bằng fixture ``scope="session"`` (``tests/integration/conftest.py``). Đường tải lên là đường thật
của Workbench (``POST /projects``), như các test cũ.

Quy ước: test **chỉ đọc** dùng chung project này; test **ghi** tạo project riêng (``cloud_project``
hoặc tự upload). Test đo "lần đọc đầu" dùng ``workspace_dir`` riêng để cache cục bộ lạnh.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from api.app import create_app
from config.settings import Settings
from tests.support.stage_api import TESTCLIENT_HOSTS


@dataclass(frozen=True)
class SharedUpload:
    """Kết quả ``POST /projects`` của lần tải lên dùng chung (test tự khẳng định status, body)."""

    status_code: int
    body: dict[str, Any]
    text: str

    @property
    def project_id(self) -> str:
        assert self.status_code == 201, self.text
        return str(self.body["project_id"])


def cloud_settings(cloud_config: Any, workspace: Path, **overrides: Any) -> Settings:
    """Settings trỏ vào project test (không đọc ``.env``), workspace cục bộ riêng."""
    return Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(workspace),
        allowed_hosts=TESTCLIENT_HOSTS,
        **overrides,
    )


def upload_via_workbench(
    settings: Settings, ifc: Path, name: str, backend: Any | None = None
) -> SharedUpload:
    """Tạo project + tải IFC qua Workbench ``POST /projects`` (đường upload thật)."""
    app = create_app(settings) if backend is None else create_app(settings, backend=backend)
    with TestClient(app) as api, ifc.open("rb") as stream:
        response = api.post(
            "/projects",
            data={"name": name},
            files={"file": (ifc.name, stream, "application/octet-stream")},
        )
    body = response.json() if response.status_code == 201 else {}
    return SharedUpload(response.status_code, body, response.text)
