"""M47 — danh sách tự rà: code tự kết luận phần engine, agent không báo đạt được khi còn lỗi."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Issue, Severity, Stage
from contracts.review import ReviewFinding
from workflow.review import CATALOGUE, COMMON, Evidence, build, hand_placed, unswitched

V = 3


def issue(code: str, message: str = "có vấn đề", severity: str = "warning", **data) -> Issue:
    return Issue(code=code, severity=Severity(severity), message=message, data=data)


def finding(item_id: str, result: str = "passed", note: str = "đã xem") -> ReviewFinding:
    return ReviewFinding(item_id=item_id, result=result, note=note)


def by_id(review):
    return {i.item_id: i for i in review.items}


@pytest.mark.parametrize(
    ("stage", "judged"),
    [
        (Stage.DEVICES, ["room_use"]),
        (Stage.PANELS, ["naming"]),
        (Stage.ROUTING, ["comfort"]),
        (Stage.SIZING, ["unusual"]),
    ],
)
def test_clean_draft_leaves_only_judgement_items(stage, judged):
    first = build(stage, V, Evidence(issues=[]))
    assert first.missing == judged and not first.complete
    assert [i.item_id for i in first.items] == [c.item_id for c in (*CATALOGUE[stage], *COMMON)]
    done = build(stage, V, Evidence(issues=[]), [finding(name) for name in judged])
    assert done.complete and all(i.result == "passed" for i in done.items)
    assert ("Duyệt cuối" in done.next_step) == (stage == Stage.SIZING)


def test_items_in_a_stage_are_unique():
    for stage, checks in CATALOGUE.items():
        names = [c.item_id for c in (*checks, *COMMON)]
        assert len(names) == len(set(names)), stage


def test_agent_cannot_pass_an_item_that_still_has_issues():
    evidence = Evidence(issues=[issue(ErrorCode.CIRCUIT_OVERLOADED, "Mạch Đ1 quá tải", "error")])
    claimed = build(Stage.PANELS, V, evidence, [finding("circuits"), finding("naming")])
    assert not claimed.complete and claimed.missing == ["circuits"]
    assert "chưa thể ghi passed" in claimed.rejected[0]
    honest = build(
        Stage.PANELS, V, evidence, [finding("circuits", "needs_engineer"), finding("naming")]
    )
    assert honest.complete and [(i.message, i.code) for i in by_id(honest)["circuits"].issues] == [
        ("Mạch Đ1 quá tải", "CIRCUIT_OVERLOADED")
    ]
    assert "needs_engineer" in honest.next_step


def test_adjusted_and_proposed_need_proof():
    says = [finding("naming", "adjusted")]
    assert build(Stage.PANELS, V, Evidence(issues=[]), says).missing == ["naming"]
    assert build(Stage.PANELS, V, Evidence(issues=[], adjusted=True), says).complete
    says = [finding("naming", "proposed")]
    assert build(Stage.PANELS, V, Evidence(issues=[]), says).missing == ["naming"]
    assert build(Stage.PANELS, V, Evidence(issues=[], has_proposal=True), says).complete


def test_issues_reach_the_right_item():
    evidence = Evidence(
        issues=[
            issue(ErrorCode.PLACEMENT_INVALID, "treo giữa thông tầng", check="ceiling"),
            issue(ErrorCode.PLACEMENT_INVALID, "ngoài phòng", check="space"),
            issue(ErrorCode.LOCK_CONFLICT, "khóa lệch"),
            issue(ErrorCode.PLAYBOOK_UNVERIFIED),
            issue(ErrorCode.REQUIREMENT_UNPLACED, severity="info"),
        ]
    )
    items = by_id(build(Stage.DEVICES, V, evidence))
    assert [i.message for i in items["links"].issues] == ["treo giữa thông tầng"]
    assert [i.message for i in items["geometry"].issues] == ["ngoài phòng"]
    assert [i.message for i in items["other"].issues] == ["khóa lệch"]
    assert items["playbook"].result == "needs_engineer"  # agent không sửa được số liệu
    assert items["complete"].result == "passed"  # info không phải vấn đề


def test_engineer_decisions_on_a_situation_are_respected():
    code = ErrorCode.ROUTE_DETOUR
    kept = build(Stage.ROUTING, V, Evidence(issues=[], kept={code}))
    assert by_id(kept)["detours"].note == "Kỹ sư đã chọn giữ nguyên."
    shown = build(Stage.ROUTING, V, Evidence(issues=[issue(code)], waiting={code}))
    assert by_id(shown)["detours"].result == "proposed"


def test_system_item_blocks_the_final_step():
    evidence = Evidence(issues=[], system=["Giai đoạn đi tuyến cần cập nhật"])
    review = build(Stage.SIZING, V, evidence, [finding("unusual")])
    assert by_id(review)["system"].result == "needs_engineer"
    assert review.complete and "Duyệt cuối" not in review.next_step


def test_survey_notes_and_hand_placed_must_be_judged():
    evidence = Evidence(
        issues=[], survey_notes=["2.3: ổ cắm sau tivi"], hand_placed=["OC-1 đặt tay"]
    )
    review = build(Stage.DEVICES, V, evidence)
    assert review.missing == ["hand_placed", "room_use", "survey_notes"]
    assert [(i.message, i.code) for i in by_id(review)["survey_notes"].issues] == [
        ("2.3: ổ cắm sau tivi", None)
    ]


def test_unknown_item_and_blank_note_are_rejected():
    says = [finding("la"), finding("comfort", note="  ")]
    review = build(Stage.ROUTING, V, Evidence(issues=[]), says)
    assert len(review.rejected) == 2 and review.missing == ["comfort"]


def device(name: str, kind: str, origin: str = "rule", **more):
    return {
        "device_id": name,
        "proposed_id": name,
        "device_type": kind,
        "meta": {"origin": origin, "locked_fields": more.pop("locked", [])},
        **more,
    }


def test_facts_from_the_draft():
    devices = [
        device("D1", "light"),
        device("D2", "light"),
        device("CT1", "switch", controls_device_ids=["D1"]),
        device("OC1", "outlet"),
        device("OC2", "outlet", locked=["position_m"]),
        device("OC3", "outlet", origin="engineer"),
    ]
    assert [i.entity_id for i in unswitched(devices)] == ["D2"]
    assert [t.split()[0] for t in hand_placed(devices, [])] == ["OC2", "OC3"]
