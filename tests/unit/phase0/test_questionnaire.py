"""F009 — bảng hỏi trên playbook Supabase (fake Supabase, playbook giả, không mạng)."""

from __future__ import annotations

import pytest

from contracts.common import BBox3, ErrorCode, Point3
from contracts.project import Space
from contracts.questionnaire import (
    Answer,
    CustomDeviceInput,
    QuestionnaireSubmitInput,
    QuestionnaireTemplateInput,
)
from database.errors import StoreConflict, VersionConflict
from database.playbook_store import PlaybookRepository
from database.questionnaire_store import QuestionnaireStore
from tests.support.playbook_fixture import fake_playbook_client
from tools.phase0.questionnaire_create_custom_device import questionnaire_create_custom_device
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.phase0.questionnaire_get_template import questionnaire_get_template
from tools.phase0.questionnaire_submit import questionnaire_submit, requirement_id

MODEL = "a" * 64
STOREY = "1o0c33arXF9AEePDYchjCY"
LIVING, BEDROOM, BEDROOM2 = (
    "3w0zWKm7n8SB1qbfwUzt0U",
    "3w0zWKm7n8SB1qbfwUzt0J",
    "3w0zWKm7n8SB1qbfwUzt0X",
)
BOX = BBox3(min=Point3(x=0, y=0, z=0), max=Point3(x=1, y=1, z=1))


def space(space_id: str, long_name: str) -> Space:
    return Space(
        space_id=space_id,
        storey_id=STOREY,
        name=f"1 - {long_name}",
        long_name=long_name,
        space_type=None,
        area_m2=10,
        bbox=BOX,
    )


SPACES = [space(LIVING, "Living room"), space(BEDROOM, "Bedroom"), space(BEDROOM2, "Bedroom")]


@pytest.fixture
def env():
    client = fake_playbook_client()
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    return client, project_id, QuestionnaireStore(client), PlaybookRepository(client)


def supply(phases="1", earthing="TT"):
    answers = [Answer(question_id="supply.phases", value=phases)]
    if earthing is not None:
        answers.append(Answer(question_id="supply.earthing_system", value=earthing))
    return answers


def submit(env, answers, expected=None, model=MODEL):
    client, project_id, store, repo = env
    return questionnaire_submit(
        project_id,
        QuestionnaireSubmitInput(model_revision=model, expected_revision=expected, answers=answers),
        spaces=SPACES,
        model_revision=MODEL,
        snapshot=repo.snapshot(project_id),
        store=store,
    )


def test_template_has_supply_questions_and_room_groups(env):
    _client, project_id, store, repo = env
    template = questionnaire_get_template(
        QuestionnaireTemplateInput(model_revision=MODEL),
        spaces=SPACES,
        model_revision=MODEL,
        snapshot=repo.snapshot(project_id),
        current_revision=store.current_revision(project_id),
    ).data
    ids = {q.question_id for q in template.questions}
    assert {"supply.phases", "supply.earthing_system", "load.TẢI-001"} <= ids
    phases = next(q for q in template.questions if q.question_id == "supply.phases")
    assert phases.required and phases.options == ["1", "3"]
    groups = {g.space_type: g.space_ids for g in template.room_groups}
    assert groups == {"bedroom": sorted([BEDROOM, BEDROOM2]), "living_room": [LIVING]}
    assert template.current_revision == 0
    assert {g["group_name"] for g in template.load_groups} >= {"Chiếu sáng", "Ổ cắm chung"}


def test_template_wrong_model_revision_is_stale(env):
    _client, project_id, store, repo = env
    with pytest.raises(StoreConflict) as error:
        questionnaire_get_template(
            QuestionnaireTemplateInput(model_revision="b" * 64),
            spaces=SPACES,
            model_revision=MODEL,
            snapshot=repo.snapshot(project_id),
            current_revision=0,
        )
    assert error.value.code == ErrorCode.STALE_SOURCE


def test_submit_without_supply_answer_rejected(env):
    with pytest.raises(ValueError, match="nguồn cấp"):
        submit(env, [Answer(question_id="load.TẢI-001", scope_id=LIVING, value=2)])
    _client, project_id, store, _repo = env
    assert store.current_revision(project_id) == 0  # không lưu gì


def test_submit_selects_supply_profile(env):
    result = submit(env, supply("3", "TN-C-S"))
    assert result.data.revision == 1 and result.data.supply_profile_id == "N-3P-TN-C-S"


def test_unknown_earthing_leaves_supply_profile_open(env):
    result = submit(env, supply("1", "unknown"))
    assert result.data.supply_profile_id is None
    assert [m.field for m in result.missing_data] == ["supply.earthing_system"]


def test_submit_wrong_expected_revision_conflicts(env):
    submit(env, supply())
    with pytest.raises(VersionConflict) as error:
        submit(env, supply("3"), expected=None)
    assert error.value.details == {"current_revision": 1}
    assert submit(env, supply("3"), expected=1).data.revision == 2


def test_resubmit_identical_is_idempotent(env):
    first = submit(env, supply())
    again = submit(env, supply(), expected=None)
    assert again.data.revision == first.data.revision == 1


def test_requirement_ids_stable_across_resubmit(env):
    client, project_id, store, _repo = env
    answers = supply() + [
        Answer(question_id="load.TẢI-001", scope_id="group:bedroom", value=2),
        Answer(question_id="load.TẢI-006", scope_id=LIVING, value={"count": 1, "p_w": 1200}),
    ]
    submit(env, answers)
    first = questionnaire_get_load_context(project_id, store=store).data
    changed = supply() + [
        Answer(question_id="load.TẢI-001", scope_id="group:bedroom", value=3),
        Answer(question_id="load.TẢI-006", scope_id=LIVING, value={"count": 1, "p_w": 1500}),
    ]
    submit(env, changed, expected=1)
    second = questionnaire_get_load_context(project_id, store=store).data
    assert second.questionnaire_revision == 2
    ids = lambda ctx: sorted(r.requirement_id for r in ctx.requirements)  # noqa: E731
    assert ids(first) == ids(second) and len(ids(first)) == 3  # nhóm 2 phòng + 1 phòng
    assert requirement_id(LIVING, "TẢI-006") in ids(second)
    living = questionnaire_get_load_context(project_id, LIVING, store=store).data
    assert [r.p_w for r in living.requirements] == [1500]
    # Đèn chưa có công suất → unknowns (không đoán từ khoảng tham khảo).
    assert {u.field for u in second.unknowns} == {"p_w"}


def test_invalid_answers_rejected(env):
    with pytest.raises(ValueError, match="scope_id"):
        submit(env, supply() + [Answer(question_id="load.TẢI-001", scope_id="x", value=1)])
    with pytest.raises(ValueError, match="trùng"):
        submit(
            env,
            supply()
            + [
                Answer(question_id="load.TẢI-001", scope_id=LIVING, value=1),
                Answer(question_id="load.TẢI-001", scope_id=LIVING, value=2),
            ],
        )
    with pytest.raises(ValueError, match="không tồn tại"):
        submit(env, supply() + [Answer(question_id="ai.ask", value=1)])
    with pytest.raises(ValueError, match="playbook"):
        submit(env, supply() + [Answer(question_id="load.KHONG-CO", scope_id=LIVING, value=1)])


def test_missing_phases_in_playbook_reports_issue(env):
    result = submit(env, supply() + [Answer(question_id="load.TẢI-021", value=1)])
    assert result.data.requirement_count == 0
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA


def test_building_scope_goes_to_unallocated(env):
    _client, project_id, store, _repo = env
    submit(env, supply() + [Answer(question_id="load.TẢI-002", value={"count": 1, "p_w": 200})])
    context = questionnaire_get_load_context(project_id, store=store).data
    assert context.requirements == [] and context.unallocated[0].space_id is None
    assert context.status == "ok"


def test_custom_device_appears_in_load_context(env):
    _client, project_id, store, repo = env
    before = repo.snapshot(project_id).playbook_revision
    created = questionnaire_create_custom_device(
        project_id,
        CustomDeviceInput(request_id="r1", name="Máy lọc nước", p_w=60),
        store=store,
        snapshot=repo.snapshot(project_id),
    ).data
    assert created.load_class_id == f"CUSTOM-{project_id}-1"
    again = questionnaire_create_custom_device(
        project_id,
        CustomDeviceInput(request_id="r1", name="Máy lọc nước", p_w=60),
        store=store,
        snapshot=repo.snapshot(project_id),
    ).data
    assert again == created  # idempotent theo request_id
    with pytest.raises(VersionConflict):
        questionnaire_create_custom_device(
            project_id,
            CustomDeviceInput(request_id="r1", name="Khác", p_w=60),
            store=store,
            snapshot=repo.snapshot(project_id),
        )
    snapshot = repo.snapshot(project_id)
    assert snapshot.playbook_revision != before
    submit(
        env,
        supply() + [Answer(question_id=f"load.{created.load_class_id}", scope_id=LIVING, value=1)],
    )
    context = questionnaire_get_load_context(project_id, store=store).data
    assert context.requirements[0].load_class_id == created.load_class_id
    assert context.requirements[0].phases == 1


def test_custom_device_requires_power_or_group(env):
    _client, project_id, store, repo = env
    with pytest.raises(ValueError):
        questionnaire_create_custom_device(
            project_id,
            CustomDeviceInput(request_id="r2", name="X"),
            store=store,
            snapshot=repo.snapshot(project_id),
        )
    grouped = questionnaire_create_custom_device(
        project_id,
        CustomDeviceInput(request_id="r3", name="Đèn trang trí", load_group="Chiếu sáng"),
        store=store,
        snapshot=repo.snapshot(project_id),
    ).data
    assert grouped.item["reference_power_W"] == {"min": 8, "max": 14}


def test_load_context_missing_before_submit(env):
    _client, project_id, store, _repo = env
    result = questionnaire_get_load_context(project_id, store=store)
    assert result.status == "blocked" and result.data.status == "missing"
