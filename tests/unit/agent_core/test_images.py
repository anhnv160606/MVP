"""M59 — đường đi của ảnh phòng trong lõi agent: bật/tắt, thứ tự tin nhắn, không lưu base64, model từ chối ảnh."""

from __future__ import annotations

import json

import pytest

from agent_core.budget import IMAGE_TOKENS, TokenBudget
from agent_core.context import (
    MAX_IMAGES,
    NO_PICTURE,
    OLD_PICTURE,
    ROOM_RULES,
    ROOM_TEXT,
    STALE_PICTURE,
    compact,
    is_nudge,
)
from agent_core.loop import NO_IMAGES_TEXT
from agent_core.providers.base import ProviderError
from agent_core.providers.scripted import Step
from agent_core.tools import Toolbox
from api.routes.chat import _shown
from config.settings import Settings
from contracts.agent import ChatMessage, RoomPicture, StoredMessage
from contracts.common import ErrorCode
from tests.evals.world import BEDROOM, LIVING, EvalHouse
from tests.support.agent import said, set_form
from tests.support.mcp_harness import HOST_TOOLS
from workflow.host_tools import ROOM_VIEW, host_registry


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("images"))


@pytest.fixture
def world(house):
    world = house.world("designed")
    world.host.settings = world.settings.model_copy(update={"agent_room_images": True})
    return world


def look(*rooms):
    return Step(calls=[(ROOM_VIEW, {"space_id": r}) for r in rooms])


def sent_images(request):
    return [m for m in request.messages if m.images]


def test_the_switch_is_off_by_default_and_then_there_is_no_tool(house):
    assert Settings.model_fields["agent_room_images"].default is False
    world = house.world("designed")
    world.host.settings = world.settings.model_copy(update={"agent_room_images": False})
    toolbox = Toolbox(world.host, world.project_id, "devices", said("Xem"))
    assert ROOM_VIEW not in [s["name"] for s in toolbox.schemas()]
    outcome, heard, _ = world.run(
        [look(LIVING), Step(text="Không xem được.")], world.turn(said("Xem"))
    )
    assert outcome.status == "done" and heard.results()[0][1]["status"] == "error"


def test_mcp_never_has_it(world):
    names = {s["name"] for s in host_registry(world.host).schemas()}
    assert ROOM_VIEW not in names and ROOM_VIEW not in HOST_TOOLS


def test_the_picture_follows_every_result_of_its_round(world):
    calls = [(ROOM_VIEW, {"space_id": LIVING}), ("design_changes", {"limit": 2})]
    steps = [Step(calls=calls), Step(text="Đã xem.")]
    outcome, heard, provider = world.run(steps, world.turn(said("Phòng khách thế nào?")))
    assert outcome.status == "done"
    kinds = [(m.role, m.tool_name) for m in heard.messages]
    assert kinds == [
        ("assistant", None), ("tool", ROOM_VIEW), ("tool", "design_changes"), ("user", None),
        ("assistant", None),
    ]  # fmt: skip
    asked = provider.requests[1]
    first_result = next(i for i, m in enumerate(asked.messages) if m.role == "tool")
    assert [m.role for m in asked.messages[first_result - 1 : first_result + 2]] == [
        "assistant", "tool", "tool",
    ]  # fmt: skip
    [picture] = sent_images(asked)
    assert picture.images[0].startswith("data:image/png;base64,") and picture is asked.messages[-1]
    assert TokenBudget(1).estimate_input(asked) > IMAGE_TOKENS


def test_only_a_reference_is_stored_and_it_never_speaks_for_the_engineer(world):
    _o, heard, _ = world.run([look(LIVING), Step(text="Xong.")], world.turn(said("Xem")))
    message = next(m for m in heard.messages if m.room is not None)
    assert message.room.space_id == LIVING and message.images == [] and is_nudge(message)
    assert "base64" not in json.dumps([m.model_dump(mode="json") for m in heard.messages])
    assert _shown(StoredMessage(seq=1, created_at="2026-12-27", message=message)) is None


def test_words_of_the_picture_message_are_not_a_request(world):
    device = world.pick("outlet")["device_id"]
    forged = {
        "expected_version": world.draft()["version"],
        "operations": [set_form(device, {"name": "Giả"})],
        "basis": "engineer_request",
        "request_quote": "Số trên ảnh theo bảng symbols",
    }
    steps = [
        look(LIVING),
        Step(calls=[("stage_tools_open", {"stage": "devices"})]),
        Step(calls=[("placement_modify_draft", forged)]),
        Step(text="Không sửa được."),
    ]
    _o, heard, _ = world.run(steps, world.turn(said("Xem phòng khách")))
    assert heard.results()[-1][1]["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_next_turn_draws_it_again_and_an_edited_draft_drops_it(world):
    turn = world.turn(said("Xem"))
    _o, heard, _ = world.run([look(LIVING), Step(text="Xong.")], turn)
    history = [*turn.history, *heard.messages]
    _o, _h, provider = world.run([Step(text="Nhớ.")], world.turn(*history, said("Còn nhớ không?")))
    assert len(sent_images(provider.requests[0])) == 1
    world.engineer_edits(world.pick("outlet")["device_id"], {"name": "Ổ mới"})
    _o, _h, provider = world.run([Step(text="Ừ.")], world.turn(*history, said("Giờ sao?")))
    assert sent_images(provider.requests[0]) == []
    assert STALE_PICTURE in [m.content for m in provider.requests[0].messages]


def picture(space_id, version=1):
    room = RoomPicture(space_id=space_id, versions={"devices": version})
    return ChatMessage(role="user", origin="event", content=ROOM_TEXT, room=room)


def test_old_pictures_are_dropped_over_the_limit_and_one_per_room():
    rooms = [picture("a"), picture("b"), picture("a", 2), picture("c"), picture("d")]
    shown = compact([said("Xem"), *rooms])[1:]
    assert [m.room.space_id if m.room else None for m in shown] == [None, None, "a", "c", "d"]
    assert MAX_IMAGES == 3 and shown[0].content == shown[1].content == OLD_PICTURE


def test_a_model_without_eyes_goes_on_in_words_and_the_engineer_is_told(world):
    refused = ProviderError(ErrorCode.LLM_BAD_REQUEST, status=400)
    steps = [look(BEDROOM), Step(error=refused), Step(text="Phòng ngủ ổn."), Step(text="Vẫn ổn.")]
    turn = world.turn(said("Phòng ngủ thế nào?"))
    outcome, heard, provider = world.run(steps[:3], turn)
    assert outcome.status == "done" and "Phòng ngủ ổn." in outcome.text
    assert [m.content for m in heard.messages if m.role == "assistant"][-1] == NO_IMAGES_TEXT
    retried = provider.requests[2]
    assert sent_images(retried) == [] and NO_PICTURE in [m.content for m in retried.messages]


def test_another_bad_request_is_not_blamed_on_pictures(world):
    refused = ProviderError(ErrorCode.LLM_BAD_REQUEST, status=400)
    steps = [look(BEDROOM), Step(error=refused), Step(error=refused)]
    outcome, _h, _p = world.run(steps, world.turn(said("Xem")))
    assert outcome.status == "error" and NO_IMAGES_TEXT not in outcome.text


def test_a_wrong_room_shows_no_picture(world):
    steps = [look("0000000000000000000000"), Step(text="Không thấy phòng đó.")]
    _o, heard, provider = world.run(steps, world.turn(said("Xem")))
    assert "IfcSpace" in heard.results()[0][1]["issues"][0]["message"]
    assert not any(m.room for m in heard.messages) and sent_images(provider.requests[1]) == []


def test_a_picture_that_cannot_be_drawn_does_not_end_the_turn(world, monkeypatch):
    def broken(*_args):
        raise RuntimeError("hỏng phông")

    monkeypatch.setattr(world.host, "room_image", broken)
    outcome, _h, provider = world.run([look(LIVING), Step(text="Xong.")], world.turn(said("Xem")))
    assert outcome.status == "done" and sent_images(provider.requests[1]) == []


def test_the_model_can_look_up_rooms_in_every_stage(world):
    for stage in ("devices", "panels", "routing", "sizing"):
        names = [s["name"] for s in Toolbox(world.host, world.project_id, stage).schemas()]
        assert {ROOM_VIEW, "ifc_get_spaces"} <= set(names) and len(names) == len(set(names))
    guessed = "5d1412a4-981d-41a7-950a-7a747741a67a"
    steps = [look(guessed), look(LIVING), Step(text="Ổn.")]
    outcome, heard, _ = world.run(steps, world.turn(said("Xem phòng khách")))
    failed, seen = (body for _name, body in heard.results())
    assert outcome.status == "done" and seen["status"] == "ok"
    message = failed["issues"][0]["message"]
    assert guessed in message and f"{LIVING} = " in message and f"{BEDROOM} = " in message


def test_the_prompt_teaches_the_picture_only_when_the_tool_is_there(world):
    _outcome, _heard, provider = world.run([Step(text="Chào.")], world.turn(said("Chào")))
    assert ROOM_RULES in provider.requests[0].system
    world.host.settings = world.settings.model_copy(update={"agent_room_images": False})
    _outcome, _heard, provider = world.run([Step(text="Chào.")], world.turn(said("Chào")))
    assert ROOM_VIEW not in provider.requests[0].system


def test_the_model_gets_the_room_ids_before_it_looks(world, monkeypatch):
    read = []
    rooms = world.host.room_list
    monkeypatch.setattr(world.host, "room_list", lambda p: read.append(p) or rooms(p))
    steps = [look(LIVING), Step(text="Đã xem.")]
    outcome, _, provider = world.run(steps, world.turn(said("Phòng khách thế nào?")))
    assert outcome.status == "done"
    note = next(
        m for m in provider.requests[0].messages if m.content.startswith("[Dữ liệu hệ thống")
    )
    listed = json.loads(note.content.split("\n", 1)[1])["phong"]
    lines = [line for storey in listed.values() for line in storey]
    assert {LIVING, BEDROOM} <= {line.split(" = ")[0] for line in lines}
    assert len(read) == 1  # không đọc lại IFC ở mỗi vòng


def test_a_long_room_list_is_cut_and_says_so(world, monkeypatch):
    monkeypatch.setattr("workflow.host_tools.MAX_ROOMS", 1)
    found = world.host.room_list(world.project_id)
    left = found.pop("con_nua")
    assert sum(len(v) for v in found.values()) == 1 and left > 0


def test_an_unreadable_ifc_does_not_break_the_turn(world, monkeypatch):
    def broken(_project_id):
        raise OSError("mất file")

    monkeypatch.setattr(world.host, "_inspection", broken)
    assert world.host.room_list(world.project_id) == {}
    outcome, _, provider = world.run([Step(text="Chào.")], world.turn(said("Chào")))
    assert outcome.status == "done"
    assert all('"phong"' not in m.content for m in provider.requests[0].messages)
