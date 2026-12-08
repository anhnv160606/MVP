"""Trace Agent và chính sách tool theo stage trên Supabase (§7.5, F037).

Bảng: ``agent_runs`` (một dòng mỗi lượt Agent; chỉ cập nhật cột kết thúc), ``agent_steps`` (append-only),
``agent_stage_policies`` (một dòng mỗi stage, ghi bằng một lệnh upsert).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from contracts.agent_trace import AgentPolicy, AgentRunSummary, AgentStep, StageBudget, ToolPolicy
from contracts.common import Stage

SUMMARY_COLUMNS = ",".join(AgentRunSummary.model_fields)
FINISH_COLUMNS = frozenset(
    {
        "status",
        "rounds",
        "tool_calls",
        "tool_errors",
        "prompt_tokens",
        "completion_tokens",
        "cached_tokens",
        "reasoning_tokens",
        "cost_usd",
        "duration_ms",
        "final_text",
        "error_code",
        "finished_at",
    }
)
MAX_LIST = 200


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _summary(row: Mapping[str, Any]) -> AgentRunSummary:
    # Bỏ None để giá trị mặc định của contract (khớp DEFAULT cột) áp dụng.
    data = {key: row[key] for key in AgentRunSummary.model_fields if row.get(key) is not None}
    for key in ("id", "run_id", "project_id", "started_at", "finished_at"):
        if key in data:
            data[key] = str(data[key])
    if "cost_usd" in data:
        data["cost_usd"] = float(data["cost_usd"])
    return AgentRunSummary.model_validate(data)


class AgentTraceStore:
    def __init__(self, client: Any):
        self.client = client

    # --- trace -------------------------------------------------------------

    def start_run(self, row: Mapping[str, Any]) -> None:
        """Thêm dòng ``agent_runs`` (status ``running``); ``row["id"]`` do backend tạo (UUID)."""
        self.client.table("agent_runs").insert({**row, "status": "running"}).execute()

    def append_step(self, agent_run_id: str, project_id: str, step: AgentStep) -> None:
        self.client.table("agent_steps").insert(
            {
                "agent_run_id": agent_run_id,
                "project_id": project_id,
                **step.model_dump(mode="json"),
            }
        ).execute()

    def finish_run(self, agent_run_id: str, patch: Mapping[str, Any]) -> None:
        unknown = set(patch) - FINISH_COLUMNS
        if unknown:
            raise ValueError(f"Không được sửa cột agent_runs: {sorted(unknown)}")
        self.client.table("agent_runs").update(
            {**patch, "finished_at": patch.get("finished_at") or _now()}
        ).eq("id", agent_run_id).execute()

    def list_runs(
        self, *, project_id: str | None = None, stage: Stage | None = None, limit: int = 50
    ) -> list[AgentRunSummary]:
        if not 1 <= limit <= MAX_LIST:
            raise ValueError(f"limit phải trong 1..{MAX_LIST}")
        query = self.client.table("agent_runs").select(SUMMARY_COLUMNS)
        if project_id is not None:
            query = query.eq("project_id", project_id)
        if stage is not None:
            query = query.eq("stage", str(stage))
        rows = query.order("started_at", desc=True).limit(limit).execute().data or []
        return [_summary(row) for row in rows]

    def get_run(self, agent_run_id: str) -> dict[str, Any] | None:
        """Dòng ``agent_runs`` đầy đủ + ``steps`` theo ``seq``; ``None`` nếu không có."""
        rows = (
            self.client.table("agent_runs").select("*").eq("id", agent_run_id).execute().data or []
        )
        if not rows:
            return None
        steps = (
            self.client.table("agent_steps")
            .select("*")
            .eq("agent_run_id", agent_run_id)
            .order("seq")
            .execute()
            .data
            or []
        )
        run = dict(rows[0])
        run["summary"] = _summary(run).model_dump(mode="json")
        run["steps"] = [
            AgentStep.model_validate(
                {key: step.get(key) for key in AgentStep.model_fields if key in step}
                | {"error_codes": list(step.get("error_codes") or [])}
            ).model_dump(mode="json")
            for step in steps
        ]
        return run

    # --- chính sách --------------------------------------------------------

    def policy(self, stage: Stage) -> AgentPolicy:
        """Chính sách của stage; chưa cấu hình → mặc định (mọi tool bật, không trần)."""
        rows = (
            self.client.table("agent_stage_policies")
            .select("*")
            .eq("stage", str(stage))
            .execute()
            .data
            or []
        )
        if not rows:
            return AgentPolicy(stage=stage)
        row = rows[0]
        return AgentPolicy(
            stage=stage,
            tools=[ToolPolicy.model_validate(item) for item in row.get("tools") or []],
            budget=StageBudget(
                max_rounds=row.get("max_rounds"), max_total_tokens=row.get("max_total_tokens")
            ),
        )

    def save_policy(self, policy: AgentPolicy) -> AgentPolicy:
        self.client.table("agent_stage_policies").upsert(
            {
                "stage": str(policy.stage),
                "tools": [tool.model_dump(mode="json") for tool in policy.tools],
                "max_rounds": policy.budget.max_rounds,
                "max_total_tokens": policy.budget.max_total_tokens,
                "updated_at": _now(),
            },
            on_conflict="stage",
        ).execute()
        return policy
