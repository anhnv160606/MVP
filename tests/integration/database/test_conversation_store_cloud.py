"""M45 — hội thoại agent trên Supabase project test: RPC, giữ chỗ, quyền ghi."""

from __future__ import annotations

import time
import uuid

import pytest
from postgrest.exceptions import APIError

from contracts.agent import ChatMessage, TurnOutcome
from contracts.common import ErrorCode
from database.conversation_store import ConversationStore
from database.errors import StoreConflict

pytestmark = pytest.mark.cloud

OPTIONS = {"token_limit": 5000, "stage": "devices", "model": "gia"}


def said(text):
    return ChatMessage(role="user", origin="engineer", content=text)


def begin(store, project_id, conversation_id, text, lease_s=30):
    run_id = str(uuid.uuid4())
    made = store.begin(
        project_id, conversation_id, run_id=run_id, message=said(text), lease_s=lease_s, **OPTIONS
    )
    return run_id, made


def refused(call):
    with pytest.raises(StoreConflict) as error:
        call()
    return error.value.code


def test_conversation_lifecycle(cloud_client, cloud_project):
    store, project_id = ConversationStore(cloud_client), cloud_project["id"]
    assert store.latest(project_id) is None
    run, made = begin(store, project_id, None, "Một")
    assert made.status == "running" and made.token_limit == 5000
    assert (
        refused(lambda: begin(store, project_id, made.conversation_id, "Hai"))
        == ErrorCode.AGENT_BUSY
    )
    assert refused(lambda: begin(store, project_id, None, "Hai")) == ErrorCode.AGENT_BUSY

    assert store.append(run, ChatMessage(role="assistant", content="Chào"), 0) == 2
    store.append(run, None, 120)
    store.trace(project_id, run, 0, {"kind": "llm", "round": 1, "usage": {"input_tokens": 100}})
    assert store.request_cancel(project_id) and store.touch(run, 30).cancel_requested
    done = store.end(run, TurnOutcome(status="cancelled", text="Đã dừng", rounds=1))
    assert done.status == "idle" and done.used_tokens == 120 and not done.cancel_requested
    assert done.last_outcome.status == "cancelled" and not store.request_cancel(project_id)
    assert [m.message.content for m in store.messages(made.conversation_id)] == ["Một", "Chào"]
    assert refused(lambda: store.append(run, said("muộn"))) == ErrorCode.AGENT_TURN_LOST
    row = cloud_client.table("agent_runs").select("*").eq("id", run).execute().data[0]
    assert row["status"] == "cancelled" and row["conversation_id"] == made.conversation_id
    assert store.set_limit(made.conversation_id, 9000).token_limit == 9000
    assert (
        refused(lambda: store.set_limit(made.conversation_id, 100)) == ErrorCode.INVALID_TOOL_CALL
    )

    # tiến trình giữ lượt chết: hết hạn thì lượt sau vào được, lượt cũ không ghi được nữa
    dead, _made = begin(store, project_id, made.conversation_id, "Hai", lease_s=1)
    time.sleep(2.5)
    assert store.latest(project_id).status == "interrupted"
    alive, _made = begin(store, project_id, made.conversation_id, "Ba")
    assert refused(lambda: store.append(dead, said("muộn"))) == ErrorCode.AGENT_TURN_LOST
    row = cloud_client.table("agent_runs").select("status").eq("id", dead).execute().data[0]
    assert row["status"] == "interrupted"
    store.end(alive, TurnOutcome(status="needs_engineer", text="?"))

    # chỉ RPC mới ghi được
    for table, values in (
        ("agent_conversations", {"used_tokens": 0}),
        ("agent_messages", {"content": {}}),
    ):
        with pytest.raises(APIError):
            cloud_client.table(table).update(values).eq("project_id", project_id).execute()
