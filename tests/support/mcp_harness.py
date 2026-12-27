"""Helper test MCP (M01): fake Supabase + playbook giả, project tạo qua Workbench API, server MCP.

Không mạng: project được tạo bằng ``POST /projects`` của Workbench trên cùng ``FakeSupabase`` mà
MCP server đọc, giống một process thật dùng chung Supabase.
"""

from __future__ import annotations

import copy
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
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.playbook_fixture import fake_playbook_client, one_run_tables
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
M02_TOOLS = {"stage_start", "stage_submit", "stage_cancel"}
# M03: tool của stage devices (TOOLSETS[devices] = chung + ba tool này).
M03_TOOLS = {"placement_get_draft", "placement_modify_draft", "ifc_get_placement_context"}
# M06, M25: routing và sizing đọc, giải thích, sửa mọi phần tử, đặt trục.
M06_TOOLS = {
    "routing_get_draft",
    "routing_modify_draft",
    "routing_place_riser",
    "sizing_get_draft",
    "sizing_explain_entity",
    "sizing_modify_draft",
}
# M04: bảng hỏi qua chat (không cần phiên stage). Không có tool nộp.
M04_TOOLS = {"questionnaire_get_template", "questionnaire_save_draft"}
# M05, M25: stage panels đọc + sửa (engine M20 dựng phương án), đặt tủ tổng trước khi mở phiên.
M05_TOOLS = {"panel_get_draft", "panel_modify_draft", "panel_place_main"}
# M40: sửa theo lời kỹ sư trong chat (mọi giai đoạn, thành khóa của kỹ sư).
ASKED = {"basis": "engineer_request", "request_quote": "sửa giúp tôi chỗ này"}
# M40: đi tiếp, cập nhật phần cũ, danh sách thay đổi.
M40_TOOLS = {"stage_continue", "design_recompute", "design_changes"}
# M42: tìm đề xuất và hiện thẻ cho kỹ sư; quyết định chỉ có trên Workbench.
M42_TOOLS = {"proposal_find", "proposal_present"}
# M47: danh sách tự rà của một giai đoạn (chỉ đọc).
M47_TOOLS = {"design_review"}
# M57: hướng dẫn xử lý theo mã lỗi (chỉ đọc, không cần project).
M57_TOOLS = {"issue_guide"}
# M25: form sửa một phần tử, dùng chung cho mọi stage (chỉ đọc).
M25_TOOLS = {"draft_get_form"}
# M09: khung xem chỉ đọc trong chat (MCP App ui://electrical-design/viewer.html).
M09_TOOLS = {"design_view"}
HOST_TOOLS = (
    M01_TOOLS
    | M02_TOOLS
    | M03_TOOLS
    | M04_TOOLS
    | M05_TOOLS
    | M06_TOOLS
    | M09_TOOLS
    | M25_TOOLS
    | M40_TOOLS
    | M42_TOOLS
    | M47_TOOLS
    | M57_TOOLS
)
READ_ONLY_TOOLS = (
    M01_TOOLS
    | M09_TOOLS
    | M25_TOOLS
    | M47_TOOLS
    | M57_TOOLS
    | {
        "panel_get_draft",
        "questionnaire_get_template",
        "placement_get_draft",
        "ifc_get_placement_context",
        "routing_get_draft",
        "sizing_get_draft",
        "design_changes",
        "sizing_explain_entity",
    }
)

# Nhà mẫu (Ifc4_SampleHouse.ifc): phòng và phiếu khảo sát cho đủ bốn engine (M12–M15).
HALL = "3w0zWKm7n8SB1qbfwUzt0G"
BEDROOM = "3w0zWKm7n8SB1qbfwUzt0J"
LIVING = "3w0zWKm7n8SB1qbfwUzt0U"
LOW_M = {"DTB-DH-TUONG": 1.9, "DTB-NL-THAP": 1.7, "DTB-DN-MAT-NGOAI": 1.5}  # trần nhà mẫu 2,2 m
SURVEY_ANSWERS = [
    {"question_id": "supply.phases", "value": "1"},
    {"question_id": "supply.earthing_system", "value": "TT"},
    {"question_id": "P.dieu_hoa_so_luong", "scope_id": BEDROOM, "value": 1},
    {"question_id": "P.dieu_hoa_cong_suat", "scope_id": BEDROOM, "value": "12000"},
    {"question_id": "P.binh_nong_lanh", "scope_id": BEDROOM, "value": "gian_tiep_20"},
    {"question_id": "P.thiet_bi_khac", "scope_id": LIVING, "value": {"tu_lanh": 1}},
    {"question_id": "KS.2_3.vi_tri_dan_nong", "value": ["treo_mat_ngoai"]},
]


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


def full_playbook_backend(
    tmp_path: Path, **settings_kwargs: Any
) -> tuple[Settings, FakeSupabase, PlacementBackend]:
    """Fake Supabase với playbook đủ bốn engine (``one_run_tables``): engine đặt cả đèn, công tắc,
    ổ cắm, đầu chờ, máy (M03)."""
    tables = one_run_tables()
    for rule in tables["quy_tac_dat_thiet_bi"]:
        rule["cao_do_m"] = LOW_M.get(rule["ma_quy_tac"], rule["cao_do_m"])
    client = FakeSupabase()
    for name, rows in tables.items():
        client.tables[name] = copy.deepcopy(rows)
    settings = Settings(
        _env_file=None,
        workspace_dir=str(tmp_path / "ws"),
        allowed_hosts=TESTCLIENT_HOSTS,
        **settings_kwargs,
    )
    return settings, client, PlacementBackend(settings, client, QuestionnaireStore(client))


def submit_survey(api: TestClient, project_id: str) -> None:
    """Kỹ sư nộp phiếu khảo sát ở Workbench: điều hòa + bình nóng lạnh phòng ngủ, tủ lạnh phòng khách."""
    template = api.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
    submitted = api.post(
        f"/projects/{project_id}/questionnaire/submit",
        json={
            "model_revision": template["model_revision"],
            "expected_revision": None,
            "answers": SURVEY_ANSWERS,
        },
    )
    assert submitted.status_code == 200, submitted.text
