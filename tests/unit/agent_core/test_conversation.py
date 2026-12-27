"""M45 — lưu, dừng, tiếp tục hội thoại (LLM giả, Supabase giả)."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

from agent_core.conversation import RESUME_TEXT, AgentRunner
from agent_core.loop import AgentLoop
from agent_core.providers.scripted import ScriptedProvider, Step
from agent_core.trace import Scrubber
from contracts.agent import TokenUsage
from contracts.common import ErrorCode, Stage
from database.conversation_store import ConversationStore
from database.errors import StoreConflict
from tests.support.agent import FAKE_KEY, devices_world, said, set_form


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return devices_world(tmp_path_factory.mktemp("agent-store"))


@pytest.fixture
def client(world):
    client = world.backend.client
    for name in ("agent_conversations", "agent_messages", "agent_runs", "agent_steps"):
        client.tables[name] = []
    return client


def runner(world, client, steps, **options):
    world.host.use_loop(asyncio.get_running_loop())
    provider = ScriptedProvider(steps)
    loop = AgentLoop(provider, world.host, scrubber=Scrubber([FAKE_KEY]))
    events = []
    made = AgentRunner(
        loop, ConversationStore(client), token_limit=200_000, model="gia",
        publish=lambda _pid, event: events.append(event), beat_s=0.05, **options,
    )  # fmt: skip
    return made, provider, events


def rename(world, name, version=None):
    device = next(d for d in world.draft()["payload"]["devices"] if not d["meta"]["locked_fields"])
    return {
        "expected_version": version or world.draft()["version"],
        "operations": [set_form(device["device_id"], {"name": name})],
    }


def test_turn_is_stored_and_the_next_one_remembers(world, client):
    async def scenario():
        steps = [
            Step(calls=[("placement_get_draft", {"limit": 2})]),
            Step(text=f"Xong, khóa {FAKE_KEY}."),
            Step(text="Tôi nhớ.", expect=lambda r: any(m.content == "Câu một" for m in r.messages)),
        ]
        agent, provider, events = runner(world, client, steps)
        first = await agent.send(world.project_id, said("Câu một"))
        assert first.status == "running"
        await agent.wait(world.project_id)
        await agent.send(world.project_id, said("Câu hai"))
        await agent.wait(world.project_id)
        assert provider.finished
        return first, events

    first, events = asyncio.run(scenario())
    store = ConversationStore(client)
    now = store.latest(world.project_id)
    assert now.conversation_id == first.conversation_id and now.status == "idle"
    assert now.used_tokens == 360 and now.last_outcome.text == "Tôi nhớ."
    stored = store.messages(now.conversation_id)
    assert [m.seq for m in stored] == list(range(1, 7))
    ids = [m.message.message_id for m in stored]
    assert ids[0] and ids[4] and ids[0] != ids[4] and not any(ids[1:4])
    assert [m.message.role for m in stored] == ["user", "assistant", "tool", "assistant", "user", "assistant"]  # fmt: skip
    assert [e["type"] for e in events].count("turn_ended") == 2
    assert [r["status"] for r in client.tables["agent_runs"]] == ["done", "done"]
    steps = client.tables["agent_steps"]
    assert [s["kind"] for s in steps] == ["llm", "tool", "llm", "llm"]
    assert steps[0]["prompt_tokens"] == 100 and FAKE_KEY not in json.dumps(
        steps, ensure_ascii=False
    )


def test_second_turn_at_the_same_time_is_refused(world, client):
    async def scenario():
        hold = asyncio.Event()
        agent, _provider, _events = runner(world, client, [Step(text="Đang nghĩ", hold=hold)])
        await agent.send(world.project_id, said("Một"))
        # tiến trình thứ hai trên cùng cơ sở dữ liệu
        other, _p, _e = runner(world, client, [])
        for attempt in (agent, other):
            with pytest.raises(StoreConflict) as refused:
                await attempt.send(world.project_id, said("Hai"))
            assert refused.value.code == ErrorCode.AGENT_BUSY
        with pytest.raises(StoreConflict):
            await other.send(world.project_id, said("Ba"), new_conversation=True)
        hold.set()
        await agent.wait(world.project_id)

    asyncio.run(scenario())
    contents = [m["content"]["content"] for m in client.tables["agent_messages"]]
    assert contents == ["Một", "Đang nghĩ"] and len(client.tables["agent_conversations"]) == 1


@pytest.mark.parametrize("same_process", [True, False])
def test_stop_keeps_the_saved_draft(world, client, same_process):
    before = world.draft()["version"]

    async def scenario():
        hold = asyncio.Event()
        steps = [
            Step(calls=[("placement_modify_draft", rename(world, f"Dừng {same_process}"))]),
            Step(text="Để tôi xem thêm", hold=hold),
        ]
        agent, provider, _events = runner(world, client, steps)
        await agent.send(world.project_id, said("Sửa tên"))
        while len(provider.requests) < 2:
            await asyncio.sleep(0.01)
        stopper = agent if same_process else runner(world, client, [])[0]
        assert await stopper.stop(world.project_id)
        await asyncio.wait_for(agent.wait(world.project_id), 5)
        assert not await agent.stop(world.project_id)

    asyncio.run(scenario())
    now = ConversationStore(client).latest(world.project_id)
    assert now.status == "idle" and now.last_outcome.status == "cancelled"
    assert world.draft()["version"] == before + 1


def test_restart_then_continue_never_writes_twice(world, client, monkeypatch):
    """Server chết ngay sau khi bản nháp đã lưu, trước khi kết quả kịp vào hội thoại."""
    before = world.draft()["version"]
    edit = rename(world, "Chỉ một lần")

    async def dies():
        agent, _provider, _events = runner(
            world, client, [Step(calls=[("placement_modify_draft", edit)])], lease_s=1
        )
        real = agent.store.append

        def cut(run_id, message, tokens=0):
            if message is not None and message.role == "tool":
                raise SystemError("mất điện")
            return real(run_id, message, tokens)

        monkeypatch.setattr(agent.store, "append", cut)
        monkeypatch.setattr(agent.store, "end", lambda *_a: (_ for _ in ()).throw(OSError()))
        await agent.send(world.project_id, said("Đổi tên giúp tôi"))
        await agent.wait(world.project_id)

    asyncio.run(dies())
    assert world.draft()["version"] == before + 1
    client.tables["agent_conversations"][0]["lease_until"] = "2020-01-01T00:00:00+00:00"
    assert ConversationStore(client).latest(world.project_id).status == "interrupted"

    async def comes_back():
        steps = [
            Step(
                calls=[("placement_modify_draft", edit)],
                expect=lambda r: (
                    any("không rõ lời gọi này" in m.content for m in r.messages)
                    and r.messages[-1].content == RESUME_TEXT
                ),
            ),
            Step(text="Bản nháp đã có thay đổi này rồi."),
        ]
        agent, provider, _events = runner(world, client, steps)
        await agent.resume(world.project_id)
        await agent.wait(world.project_id)
        assert provider.finished

    asyncio.run(comes_back())
    assert world.draft()["version"] == before + 1
    last_tool = [m["content"] for m in client.tables["agent_messages"] if m["content"]["role"] == "tool"][-1]  # fmt: skip
    assert "VERSION_CONFLICT" in last_tool["content"]
    assert [r["status"] for r in client.tables["agent_runs"]] == ["interrupted", "done"]


def test_edits_made_while_the_agent_was_busy_are_told_next_time(world, client):
    device = next(d for d in world.draft()["payload"]["devices"] if not d["meta"]["locked_fields"])

    async def scenario():
        hold = asyncio.Event()
        steps = [Step(text="Đang nghĩ", hold=hold), Step(text="Tôi thấy rồi.")]
        agent, provider, _events = runner(world, client, steps)
        await agent.send(world.project_id, said("Một"))
        while not provider.requests:
            await asyncio.sleep(0.01)
        await world.host.orchestrator.modify_draft(
            world.project_id,
            Stage.DEVICES,
            world.draft()["plan_id"],
            world.draft()["version"],
            [set_form(device["device_id"], {"name": "Sửa lúc bận"})],
        )
        hold.set()
        await agent.wait(world.project_id)
        await agent.send(world.project_id, said("Hai"))
        await agent.wait(world.project_id)
        return provider.requests[-1]

    request = asyncio.run(scenario())
    note = next(m for m in request.messages if m.content.startswith("[Dữ liệu hệ thống"))
    assert "Sửa lúc bận" in note.content


def test_trace_is_written_off_the_event_loop_and_in_order(world, client, monkeypatch):
    threads = []

    async def scenario():
        steps = [Step(calls=[("design_changes", {})]), Step(text="Xong.")]
        agent, _provider, _events = runner(world, client, steps)
        real = agent.store.trace

        def slow(*args):
            threads.append(threading.current_thread() is threading.main_thread())
            time.sleep(0.02)
            real(*args)

        monkeypatch.setattr(agent.store, "trace", slow)
        await agent.send(world.project_id, said("Xem"))
        await agent.wait(world.project_id)

    asyncio.run(scenario())
    assert threads == [False] * 3
    assert [s["seq"] for s in client.tables["agent_steps"]] == [0, 1, 2]


def test_shutdown_marks_the_turn_and_its_session_is_picked_up_again(world, client):
    async def shut():
        steps = [
            Step(calls=[("stage_start", {"stage": "devices"})]),
            Step(text="…", hold=asyncio.Event()),
        ]
        agent, provider, _events = runner(world, client, steps)
        await agent.send(world.project_id, said("Chạy lại thiết bị"))
        while len(provider.requests) < 2:
            await asyncio.sleep(0.01)
        await agent.close()

    asyncio.run(shut())
    now = ConversationStore(client).latest(world.project_id)
    assert now.status == "interrupted" and now.last_outcome.status == "interrupted"
    state = world.backend.revisions.stage_state(world.project_id, Stage.DEVICES)
    # lúc tắt, phiên được nộp hoặc còn mở; tiếp tục thì không được kẹt ở "đang chạy"
    assert state.status in ("running", "in_review")

    async def back():
        agent, _provider, _events = runner(world, client, [Step(text="Đã xong thiết bị.")] * 2)
        await agent.resume(world.project_id)
        await agent.wait(world.project_id)

    asyncio.run(back())
    state = world.backend.revisions.stage_state(world.project_id, Stage.DEVICES)
    assert state.status == "in_review"


def test_a_turn_that_lost_its_lease_cannot_write(world, client):
    store = ConversationStore(client)
    options = {"lease_s": 30, "token_limit": 5000, "stage": "devices", "model": None}
    started = store.begin(world.project_id, None, run_id="r1", message=said("a"), **options)
    client.tables["agent_conversations"][0]["lease_until"] = "2020-01-01T00:00:00+00:00"
    store.begin(
        world.project_id, started.conversation_id, run_id="r2", message=said("b"), **options
    )
    for call in (
        lambda: store.append("r1", said("c")),
        lambda: store.touch("r1", 30),
        lambda: store.append("r1", None, 10),
    ):
        with pytest.raises(StoreConflict) as lost:
            call()
        assert lost.value.code == ErrorCode.AGENT_TURN_LOST
    assert store.latest(world.project_id).run_id == "r2"


def test_limit_can_be_raised_but_not_below_what_was_used(world, client):
    async def scenario():
        big = TokenUsage(input_tokens=150_000, output_tokens=1_000)
        agent, _provider, _events = runner(world, client, [Step(text="Dài.", usage=big)])
        await agent.send(world.project_id, said("Kể dài"))
        await agent.wait(world.project_id)

    asyncio.run(scenario())
    store = ConversationStore(client)
    conversation = store.latest(world.project_id)
    assert store.set_limit(conversation.conversation_id, 300_000).token_limit == 300_000
    with pytest.raises(StoreConflict):
        store.set_limit(conversation.conversation_id, 100_000)


@pytest.mark.parametrize("real", [True, False])
def test_outcome_keeps_the_cost_of_this_turn_only(world, client, real):
    usage = TokenUsage(input_tokens=100, output_tokens=20) if real else None

    async def scenario():
        steps = [Step(text="Một."), Step(text="Hai.", usage=usage)]
        agent, _provider, events = runner(world, client, steps)
        for text in ("Câu một", "Câu hai"):
            await agent.send(world.project_id, said(text))
            await agent.wait(world.project_id)
        return events

    events = asyncio.run(scenario())
    last = ConversationStore(client).latest(world.project_id).last_outcome
    assert last.duration_s is not None and last.duration_s >= 0
    assert last.tokens_estimated is not real
    assert last.turn_tokens == 120 if real else last.turn_tokens > 0
    assert [e for e in events if e["type"] == "turn_ended"][-1]["payload"] == last.model_dump(
        mode="json"
    )


def test_a_stopped_turn_also_has_its_cost(world, client):
    async def scenario():
        hold = asyncio.Event()
        agent, provider, _events = runner(world, client, [Step(text="Đang viết", hold=hold)])
        await agent.send(world.project_id, said("Xem"))
        while not provider.requests:
            await asyncio.sleep(0.01)
        await agent.stop(world.project_id)
        await agent.wait(world.project_id)

    asyncio.run(scenario())
    last = ConversationStore(client).latest(world.project_id).last_outcome
    assert last.status == "cancelled" and last.tokens_estimated and last.duration_s is not None


def test_outcome_saved_before_these_fields_still_opens(world, client):
    old = {"status": "done", "text": "Xong", "rounds": 1, "used_tokens": 9, "token_limit": 10}
    client.tables["agent_conversations"] = [
        {"id": "c", "project_id": world.project_id, "status": "idle", "used_tokens": 9,
         "token_limit": 10, "last_outcome": old, "created_at": "2026-12-26T00:00:00+00:00"}
    ]  # fmt: skip
    last = ConversationStore(client).latest(world.project_id).last_outcome
    assert (last.turn_tokens, last.duration_s, last.tokens_estimated) == (None, None, False)
