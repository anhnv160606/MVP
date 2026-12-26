"""``agent_conversations``, ``agent_messages``, vết ``agent_runs``/``agent_steps`` (docs/agent-flow.md §6.4).

Đổi trạng thái và thêm tin nhắn chỉ qua RPC; RPC từ chối lượt đã mất giữ chỗ nên hai tiến trình không ghi
xen vào cùng một hội thoại.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from contracts.agent import ChatMessage, Conversation, StoredMessage, TurnOutcome
from database.errors import raise_for_conflict

PAGE = 500


def to_conversation(row: Mapping[str, Any]) -> Conversation:
    status = row["status"]
    lease = row.get("lease_until")
    if status == "running" and lease and datetime.fromisoformat(str(lease)) <= datetime.now(UTC):
        status = "interrupted"  # tiến trình giữ lượt đã chết; DB cập nhật ở lượt kế
    return Conversation(
        conversation_id=str(row["id"]),
        project_id=str(row["project_id"]),
        status=status,
        run_id=None if row.get("run_id") is None else str(row["run_id"]),
        cancel_requested=bool(row.get("cancel_requested")),
        used_tokens=int(row["used_tokens"]),
        token_limit=int(row["token_limit"]),
        last_outcome=None
        if row.get("last_outcome") is None
        else TurnOutcome.model_validate(row["last_outcome"]),
        last_finished_at=None
        if row.get("last_finished_at") is None
        else str(row["last_finished_at"]),
        created_at=str(row["created_at"]),
    )


class ConversationStore:
    def __init__(self, client: Any):
        self.client = client

    def _call(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        return raise_for_conflict(self.client.rpc(name, params).execute().data, name)

    def latest(self, project_id: str) -> Conversation | None:
        rows = (
            self.client.table("agent_conversations")
            .select("*")
            .eq("project_id", project_id)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
            .data
        )
        return to_conversation(rows[0]) if rows else None

    def messages(self, conversation_id: str, after_seq: int = 0) -> list[StoredMessage]:
        found: list[StoredMessage] = []
        while True:
            rows = (
                self.client.table("agent_messages")
                .select("*")
                .eq("conversation_id", conversation_id)
                .order("seq")
                .range(len(found), len(found) + PAGE - 1)
                .execute()
                .data
            )
            found += [
                StoredMessage(
                    seq=int(row["seq"]),
                    created_at=str(row["created_at"]),
                    message=ChatMessage.model_validate(row["content"]),
                )
                for row in rows
            ]
            if len(rows) < PAGE:
                return [m for m in found if m.seq > after_seq]

    def begin(
        self,
        project_id: str,
        conversation_id: str | None,
        *,
        run_id: str,
        message: ChatMessage,
        lease_s: int,
        token_limit: int,
        stage: str,
        model: str | None,
    ) -> Conversation:
        """Giữ chỗ và ghi tin nhắn mở lượt. Đang có lượt khác chạy → ``AGENT_BUSY``."""
        result = self._call(
            "agent_turn_begin",
            {
                "p_project_id": project_id,
                "p_conversation_id": conversation_id,
                "p_run_id": run_id,
                "p_message": message.model_dump(mode="json"),
                "p_lease_s": lease_s,
                "p_token_limit": token_limit,
                "p_stage": stage,
                "p_model": model,
            },
        )
        return to_conversation(result["conversation"])

    def touch(self, run_id: str, lease_s: int) -> Conversation:
        result = self._call("agent_turn_touch", {"p_run_id": run_id, "p_lease_s": lease_s})
        return to_conversation(result["conversation"])

    def append(self, run_id: str, message: ChatMessage | None, tokens: int = 0) -> int:
        """Số thứ tự của tin nhắn vừa ghi."""
        result = self._call(
            "agent_turn_append",
            {
                "p_run_id": run_id,
                "p_message": None if message is None else message.model_dump(mode="json"),
                "p_tokens": tokens,
            },
        )
        return int(result["seq"])

    def end(self, run_id: str, outcome: TurnOutcome) -> Conversation:
        result = self._call(
            "agent_turn_end",
            {"p_run_id": run_id, "p_outcome": outcome.model_dump(mode="json")},
        )
        return to_conversation(result["conversation"])

    def request_cancel(self, project_id: str) -> bool:
        """``True`` khi có lượt đang chạy để dừng."""
        return bool(self._call("agent_turn_cancel", {"p_project_id": project_id})["running"])

    def set_limit(self, conversation_id: str, token_limit: int) -> Conversation:
        result = self._call(
            "agent_set_limit",
            {"p_conversation_id": conversation_id, "p_token_limit": token_limit},
        )
        return to_conversation(result["conversation"])

    def trace(self, project_id: str, run_id: str, seq: int, step: Mapping[str, Any]) -> None:
        """Một bước đã che bí mật vào ``agent_steps``."""
        usage = step.get("usage") or {}
        code = step.get("code")
        self.client.table("agent_steps").insert(
            {
                "agent_run_id": run_id,
                "project_id": project_id,
                "seq": seq,
                "round": step.get("round") or 0,
                "kind": step["kind"],
                "name": step.get("name"),
                "status": "error" if code else "ok",
                "error_codes": [code] if code else [],
                "duration_ms": step.get("duration_ms"),
                "prompt_tokens": usage.get("input_tokens"),
                "completion_tokens": usage.get("output_tokens"),
                "cached_tokens": usage.get("cached_tokens"),
                "reasoning_tokens": usage.get("reasoning_tokens"),
                "content": dict(step),
            }
        ).execute()
