"""Helper test MCP (M01): fake Supabase + playbook giả, project tạo qua Workbench API, server MCP.

Không mạng: project được tạo bằng ``POST /projects`` của Workbench trên cùng ``FakeSupabase`` mà
MCP server đọc, giống một process thật dùng chung Supabase.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio
from fastapi.testclient import TestClient
from mcp import Client

from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from mcp_server.adapter import RegistryAdapter
from mcp_server.server import build_adapter, create_server
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.stage_api import TESTCLIENT_HOSTS
from workflow.runtime import PlacementBackend

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SAMPLE_IFC = FIXTURES / "Ifc4_SampleHouse.ifc"
M01_TOOLS = {
    "project_list",
    "workbench_open",
    "pipeline_get_status",
    "ifc_get_building_summary",
    "ifc_get_spaces",
}
# M02: phiên stage (tool ghi). Danh sách tool MCP cố định = M01 + M02.
M02_TOOLS = {"stage_start", "stage_submit", "stage_cancel", "pipeline_propose_change"}
HOST_TOOLS = M01_TOOLS | M02_TOOLS


def make_backend(tmp_path: Path, **settings_kwargs: Any) -> tuple[Settings, Any, PlacementBackend]:
    client = fake_playbook_client()
    settings = Settings(
        _env_file=None,
        workspace_dir=str(tmp_path / "ws"),
        allowed_hosts=TESTCLIENT_HOSTS,
        **settings_kwargs,
    )
    return settings, client, PlacementBackend(settings, client, QuestionnaireStore(client))


def create_project(
    settings: Settings, backend: PlacementBackend, ifc: Path = SAMPLE_IFC, name: str = "mcp-m01"
) -> str:
    """Tạo project + tải IFC qua Workbench (``POST /projects``)."""
    with TestClient(create_app(settings, backend=backend)) as api, ifc.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": name},
            files={"file": (ifc.name, stream, "application/octet-stream")},
        )
    assert created.status_code == 201, created.text
    return str(created.json()["project_id"])


def adapter_for(settings: Settings, backend: PlacementBackend) -> RegistryAdapter:
    return build_adapter(settings, backend)


def run_client(server: Any, scenario: Any) -> Any:
    """Chạy ``scenario(client)`` với client MCP nối trong tiến trình tới ``server``."""

    async def main() -> Any:
        async with Client(server, raise_exceptions=True) as client:
            return await scenario(client)

    return anyio.run(main)


def in_process(settings: Settings, backend: PlacementBackend, scenario: Any) -> Any:
    return run_client(create_server(adapter_for(settings, backend)), scenario)
