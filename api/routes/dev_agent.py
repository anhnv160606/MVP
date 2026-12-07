"""Trang dev kiểm soát Agent (docs/architecture.md §7.5, §16.1, F037).

- ``GET /dev/agent/runs``: danh sách lượt Agent (token, vòng, tool call, trạng thái).
- ``GET /dev/agent/runs/{agent_run_id}``: chi tiết: prompt, lịch sử, schema tool, từng bước LLM/tool.
- ``GET /dev/agent/policies``, ``PUT /dev/agent/policies/{stage}``: chính sách tool/ngân sách theo stage.

Ghi chính sách đi qua ``agent.dev_control.AgentDevControl`` (tầng api không ghi DB trực tiếp).
"""

from uuid import UUID

from fastapi import APIRouter, Query, Request

from contracts.agent_trace import AgentPolicyUpdate
from contracts.common import Stage


def create_dev_agent_router():
    router = APIRouter(prefix="/dev/agent", tags=["dev"])

    def control(request: Request):
        return request.app.state.agent_dev

    @router.get("/runs")
    def list_runs(
        request: Request,
        project_id: UUID | None = Query(None),
        stage: Stage | None = Query(None),
        limit: int = Query(50, ge=1, le=200),
    ):
        runs = control(request).runs(
            project_id=str(project_id) if project_id else None, stage=stage, limit=limit
        )
        return {"items": [run.model_dump(mode="json") for run in runs]}

    @router.get("/runs/{agent_run_id}")
    def get_run(agent_run_id: UUID, request: Request):
        return control(request).run(str(agent_run_id))

    @router.get("/policies")
    def list_policies(request: Request):
        return {"items": control(request).policies()}

    @router.put("/policies/{stage}")
    def save_policy(stage: Stage, body: AgentPolicyUpdate, request: Request):
        policy = control(request).save_policy(stage, body)
        return {"policy": policy.model_dump(mode="json")}

    return router
