"""M04 — bảng hỏi qua chat bằng client MCP giả lập (không gọi LLM), kỹ sư nộp ở Workbench.

Kịch bản cố định trên nhà mẫu (fake Supabase, phiếu khảo sát thật của migration):

1. Host: ``pipeline_get_status`` → ``questionnaire_get_template`` (chỉ mục chưa điền sẵn từ IFC).
2. Host lưu câu trả lời của kỹ sư vào nháp (``questionnaire_save_draft``); một câu sai bị từ chối riêng.
3. Host chưa mở được stage ``devices`` (chưa nộp bảng hỏi) và không có tool nộp.
4. Kỹ sư mở Workbench: nạp nháp (nhãn "Từ AI"), sửa một giá trị, nộp → ``questionnaire`` ``approved``,
   yêu cầu tải lấy từ câu trả lời AI điền.
5. Nháp cũ không còn được Workbench nạp; host mở được stage ``devices``.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app import create_app
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    BEDROOM,
    LIVING,
    create_project,
    full_playbook_backend,
    run_client,
)
from workflow.host_tools import HostTools

# Câu trả lời kỹ sư nói trong chat (host điền nháp). Một câu sai: điều hòa phòng khách "hai".
CHAT_ANSWERS = [
    {"question_id": "supply.phases", "value": "1"},
    {"question_id": "supply.earthing_system", "value": "TT"},
    {"question_id": "P.dieu_hoa_so_luong", "scope_id": BEDROOM, "value": 1},
    {"question_id": "P.dieu_hoa_cong_suat", "scope_id": BEDROOM, "value": "12000"},
    {"question_id": "P.binh_nong_lanh", "scope_id": BEDROOM, "value": "gian_tiep_20"},
    {"question_id": "P.thiet_bi_khac", "scope_id": LIVING, "value": {"tu_lanh": 1}},
    {"question_id": "KS.2_3.vi_tri_dan_nong", "value": ["treo_mat_ngoai"]},
    {"question_id": "P.dieu_hoa_so_luong", "scope_id": LIVING, "value": "hai"},
]


def test_host_fills_questionnaire_draft_and_engineer_submits_in_workbench(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    with TestClient(create_app(settings, backend=backend)) as api:
        pid = create_project(settings, backend, name="mcp-m04-e2e")
        server = create_server(build_adapter(settings, tools=HostTools(backend, settings)))

        def host(*steps):
            async def scenario(client):
                out = []
                for name, arguments in steps:
                    result = await client.call_tool(name, {"project_id": pid, **arguments})
                    out.append((result.structured_content, result.is_error))
                return out

            return run_client(server, scenario)

        async def listing(client):
            return {tool.name for tool in (await client.list_tools()).tools}

        # 1. Host đọc trạng thái và các mục cần hỏi.
        (status, e1), (pending, e2) = host(
            ("pipeline_get_status", {}), ("questionnaire_get_template", {"limit": 200})
        )
        assert not (e1 or e2), (status, pending)
        stages = {s["stage"]: s["status"] for s in status["data"]["stages"]}
        assert stages["questionnaire"] == "not_started"
        asked = {(e["question_id"], e["scope_id"]) for e in pending["data"]["entries"]}
        assert ("supply.phases", None) in asked and ("P.dieu_hoa_so_luong", BEDROOM) in asked
        assert (
            pending["data"]["counts"]["prefilled_from_ifc"] + pending["data"]["counts"]["pending"]
            == pending["data"]["counts"]["visible"]
        )

        # 2. Host lưu nháp; câu sai bị từ chối riêng, câu đúng được lưu.
        ((saved, e3),) = host(("questionnaire_save_draft", {"answers": CHAT_ANSWERS}))
        assert not e3 and saved["status"] == "partial", saved
        assert (saved["data"]["saved"], saved["data"]["rejected"]) == (7, 1)
        assert saved["issues"][0]["entity_id"] == "P.dieu_hoa_so_luong"
        assert saved["issues"][0]["data"]["scope_id"] == LIVING
        review_url = saved["data"]["review_url"]
        assert review_url.endswith(f"?project={pid}&stage=questionnaire")

        # 3. Chưa nộp: host không mở được devices, không có tool nộp, chưa có bài nộp nào.
        ((blocked, e4),) = host(("stage_start", {"stage": "devices"}))
        assert e4 and "questionnaire" in blocked["issues"][0]["message"]
        names = run_client(server, listing)
        assert not any("submit" in n and n != "stage_submit" for n in names)
        assert not client.tables.get("questionnaire_revisions")

        # 4. Kỹ sư mở Workbench: nạp nháp, đổi hệ nối đất, nộp.
        template = api.get(f"/projects/{pid}/questionnaire/template").json()["data"]
        draft = api.get(
            f"/projects/{pid}/questionnaire/draft",
            params={"model_revision": template["model_revision"]},
        ).json()
        assert draft["current"] and draft["data"]["version"] == 1
        answers = [
            {"question_id": a["question_id"], "scope_id": a["scope_id"], "value": a["value"]}
            for a in draft["data"]["answers"]
        ]
        assert {a["source"] for a in draft["data"]["answers"]} == {"agent"}
        for answer in answers:
            if answer["question_id"] == "supply.earthing_system":
                answer["value"] = "TN-C-S"  # kỹ sư sửa giá trị AI điền
        submitted = api.post(
            f"/projects/{pid}/questionnaire/submit",
            json={
                "model_revision": template["model_revision"],
                "expected_revision": template["current_revision"] or None,
                "answers": answers,
            },
        )
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["data"]["revision"] == 1
        context = api.get(f"/projects/{pid}/questionnaire/load-context").json()["data"]
        assert context["supply"]["earthing_system"] == "TN-C-S"
        assert any(r["space_id"] == BEDROOM for r in context["requirements"])  # điều hòa AI điền

        # 5. Nháp cũ không còn hiện; host thấy bảng hỏi đã duyệt và mở được devices.
        stale = api.get(
            f"/projects/{pid}/questionnaire/draft",
            params={"model_revision": template["model_revision"]},
        ).json()
        assert stale["current"] is False
        (status, e5), (start, e6) = host(
            ("pipeline_get_status", {}), ("stage_start", {"stage": "devices"})
        )
        assert not (e5 or e6), (status, start)
        stages = {s["stage"]: s["status"] for s in status["data"]["stages"]}
        assert stages["questionnaire"] == "approved"
        assert start["data"]["session"]["stage"] == "devices"
