"""Danh sách tự rà mỗi giai đoạn (docs/agent-flow.md §7, M47).

Phần engine kiểm được thì code đọc từ kết quả kiểm tra đã lưu cùng bản nháp và tự kết luận: agent không
thể báo đạt khi còn lỗi. Phần còn lại agent phải trả lời đủ từng mục. Hàm ở đây không ghi gì.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from contracts.changes import DesignChangeSet
from contracts.common import ErrorCode, Issue, Severity, Stage
from contracts.proposals import Proposal
from contracts.questionnaire import NOTE_QUESTION_PREFIX
from contracts.review import ReviewFinding, ReviewIssue, ReviewItem, StageReview
from engines.proposals.problems import Problem, Thresholds, measure
from workflow.pipeline import DESIGN_STAGES, TransitionError
from workflow.proposals import design_of

if TYPE_CHECKING:
    from database.questionnaire_store import QuestionnaireStore
    from workflow.orchestrator import Orchestrator

log = logging.getLogger(__name__)

MAX_ISSUES_SHOWN = 3
MAX_FACTS_SHOWN = 20  # dữ kiện để agent tự đánh giá thì cần thấy nhiều hơn
CHANGE_SETS_READ = 50
OTHER = "other"
SYSTEM = "system"
HAND_PLACED = "hand_placed"
SURVEY_NOTES = "survey_notes"


@dataclass(frozen=True)
class Check:
    """Một mục của danh sách. ``codes`` hoặc ``checks`` (``Issue.data["check"]``) nhận lỗi về mục này."""

    item_id: str
    title: str
    codes: frozenset[str] = frozenset()
    checks: frozenset[str] = frozenset()
    engineer_only: bool = False  # chỉ kỹ sư xử lý được: code tự ghi "cần kỹ sư"
    judgement: bool = False


def _engine(item_id: str, title: str, *codes: str, **more: Any) -> Check:
    return Check(item_id, title, frozenset(map(str, codes)), **more)


def _judge(item_id: str, title: str) -> Check:
    return Check(item_id, title, judgement=True)


E = ErrorCode
# Mục nhận theo ``checks`` xét trước mục nhận theo mã. Lỗi không mục nào nhận rơi vào "other".
CATALOGUE: Mapping[Stage, tuple[Check, ...]] = {
    Stage.DEVICES: (
        _engine(
            "geometry",
            "Vị trí, cao độ, khoảng cách, vùng ướt hợp lệ",
            E.PLACEMENT_INVALID,
            E.GEOMETRY_MISSING,
        ),
        _engine(
            "complete",
            "Đủ thiết bị theo bảng hỏi và quy tắc phòng",
            E.REQUIREMENT_UNPLACED,
            E.TERMINAL_POINT_MISSING,
        ),
        _engine(
            "links",
            "Đèn có công tắc, dàn nóng nối đúng dàn lạnh, không treo ở thông tầng",
            E.LIGHTING_VOID_UNLIT,
            checks=frozenset({"references", "ceiling"}),
        ),
        _engine(
            "lighting",
            "Độ rọi, khoảng cách đèn và W/m²",
            E.LIGHTING_BELOW_TARGET,
            E.LIGHTING_LPD_EXCEEDED,
            E.LIGHTING_SPACING_EXCEEDED,
        ),
        _engine(HAND_PLACED, "Ổ cắm không bị nội thất che, công tắc không sau cánh cửa"),
        _judge("room_use", "Bố trí hợp cách dùng phòng; phòng tên lạ không bị hiểu sai"),
        _judge(SURVEY_NOTES, "Yêu cầu bằng lời trong bảng hỏi đã được đáp ứng"),
    ),
    Stage.PANELS: (
        _engine(
            "circuits",
            "Đủ mạch, tải mạch, cân pha, nhóm RCD",
            E.DEVICE_UNASSIGNED,
            E.CIRCUIT_OVERLOADED,
            E.PHASE_UNBALANCED,
            E.PANEL_PLAN_INVALID,
        ),
        _engine(
            "location",
            "Vị trí tủ hợp lệ, gần tâm tải",
            E.PANEL_LOCATION_INVALID,
            E.GEOMETRY_MISSING,
            E.PANEL_OFF_CENTER,
        ),
        _judge("naming", "Tên tủ, tên mạch dễ hiểu; nhóm mạch hợp thói quen sử dụng"),
    ),
    Stage.ROUTING: (
        _engine(
            "routes",
            "Mọi mạch có tuyến, không xuyên vùng cấm hay thông tầng",
            E.NO_ROUTE,
            E.ROUTE_INVALID,
            E.ROUTE_THROUGH_FORBIDDEN_ZONE,
            E.GEOMETRY_MISSING,
        ),
        _engine("detours", "Không có tuyến vòng bất thường", E.ROUTE_DETOUR),
        _engine(
            "riser", "Trục đứng đã được kỹ sư xác nhận", E.RISER_UNCONFIRMED, engineer_only=True
        ),
        _judge("comfort", "Phương án đi dây ít bất tiện nhất cho người ở"),
    ),
    Stage.SIZING: (
        _engine(
            "protection",
            "Quá tải, sụt áp, ngắn mạch, tủ, lấp đầy ống và máng",
            E.NO_ROUTE,
            E.OVERLOAD_COORDINATION_FAILED,
            E.VOLTAGE_DROP_EXCEEDED,
            E.VOLTAGE_DROP_UNRESOLVABLE,
            E.BREAKING_CAPACITY_INSUFFICIENT,
            E.DISCONNECTION_NOT_ASSURED,
            E.THERMAL_WITHSTAND_FAILED,
            E.SELECTIVITY_NOT_MET,
            E.CABINET_NOT_FOUND,
            E.CONTAINMENT_OVERFILL,
        ),
        _engine("near_limit", "Sụt áp không sát giới hạn", E.VOLTAGE_DROP_NEAR_LIMIT),
        _judge("unusual", "Lựa chọn lạ đã được giải thích cho kỹ sư"),
        _engine(
            SYSTEM, "Cả hệ thống khớp nhau, hết lỗi, hết phần cần cập nhật", engineer_only=True
        ),
    ),
}
COMMON: tuple[Check, ...] = (
    _engine(
        "playbook",
        "Số liệu playbook đủ và đã được duyệt",
        E.PLAYBOOK_MISSING_DATA,
        E.PLAYBOOK_UNVERIFIED,
        engineer_only=True,
    ),
    _engine(OTHER, "Lỗi và cảnh báo khác"),
)
MEASURED: Mapping[Stage, str] = {
    Stage.PANELS: E.PANEL_OFF_CENTER,
    Stage.ROUTING: E.ROUTE_DETOUR,
    Stage.SIZING: E.VOLTAGE_DROP_NEAR_LIMIT,
}
BLOCKER_TEXT = {
    "no_draft": "chưa có bản nháp",
    "busy": "đang chạy hoặc còn mở phiên",
    "needs_update": "cần cập nhật",
    "validation_invalid": "còn lỗi",
}
STAGE_TEXT = {
    Stage.DEVICES: "thiết bị",
    Stage.PANELS: "tủ điện",
    Stage.ROUTING: "đi tuyến",
    Stage.SIZING: "chọn cáp và CB",
}


@dataclass
class Evidence:
    """Mọi thứ code biết về bản nháp đang rà."""

    issues: list[Issue]
    kept: set[str] = field(default_factory=set)  # mã vấn đề kỹ sư đã chọn giữ nguyên
    waiting: set[str] = field(default_factory=set)  # mã vấn đề đang có thẻ đề xuất
    hand_placed: list[str] = field(default_factory=list)  # ổ cắm, công tắc không do engine chọn chỗ
    survey_notes: list[str] = field(default_factory=list)  # ghi chú kỹ sư viết trong bảng hỏi
    adjusted: bool = False  # agent đã tự chỉnh giai đoạn này
    has_proposal: bool = False
    system: list[str] = field(default_factory=list)  # việc còn chặn duyệt cuối


def _facts(texts: Sequence[str]) -> list[ReviewIssue]:
    return [ReviewIssue(message=text) for text in texts]


def item_of(stage: Stage, issue: Issue) -> str:
    items = (*CATALOGUE[stage], *COMMON)
    check = issue.data.get("check")
    by_check = next((i for i in items if check in i.checks), None)
    if by_check is not None:
        return by_check.item_id
    return next((i.item_id for i in items if str(issue.code) in i.codes), OTHER)


def build(
    stage: Stage, version: int, evidence: Evidence, findings: Sequence[ReviewFinding] = ()
) -> StageReview:
    """Ghép kết quả engine với đánh giá của agent. Đánh giá trái với số liệu thì không nhận."""
    grouped: dict[str, list[Issue]] = {}
    for issue in evidence.issues:
        if issue.severity != Severity.INFO:
            grouped.setdefault(item_of(stage, issue), []).append(issue)
    given = {f.item_id: f for f in findings}
    items: list[ReviewItem] = []
    rejected: list[str] = []
    for check in (*CATALOGUE[stage], *COMMON):
        found = grouped.get(check.item_id, [])
        problems = [
            ReviewIssue(message=i.message, code=str(i.code), entity_id=i.entity_id) for i in found
        ]
        kind: Any = "judgement" if check.judgement else "engine"
        if check.item_id == SYSTEM:
            problems = _facts(evidence.system)
        elif check.item_id == HAND_PLACED and evidence.hand_placed:
            problems, kind = _facts(evidence.hand_placed), "judgement"
        elif check.item_id == SURVEY_NOTES:
            problems = _facts(evidence.survey_notes)
            kind = "judgement" if problems else "engine"
        shown = MAX_FACTS_SHOWN if kind == "judgement" else MAX_ISSUES_SHOWN
        item = ReviewItem(
            item_id=check.item_id,
            title=check.title,
            kind=kind,
            issue_count=len(problems),
            issues=problems[:shown],
        )
        items.append(item)
        codes = {str(i.code) for i in found}
        if kind == "engine" and not problems:
            item.result = "passed"
            if check.codes & evidence.kept:
                item.note = "Kỹ sư đã chọn giữ nguyên."
            elif check.item_id == SURVEY_NOTES:
                item.note = "Bảng hỏi không có ghi chú."
        elif kind == "engine" and check.engineer_only:
            item.result = "needs_engineer"
        elif kind == "engine" and codes and codes <= evidence.waiting:
            item.result = "proposed"
        answer = given.pop(check.item_id, None)
        if answer is None:
            continue
        why = _refused(item, answer, evidence)
        if why is not None:
            rejected.append(f"{check.item_id}: {why}")
            continue
        item.result, item.note = answer.result, answer.note.strip()
    rejected += [f"{name}: không có mục này trong danh sách" for name in given]
    missing = [i.item_id for i in items if i.result is None]
    complete = not missing and not rejected
    return StageReview(
        stage=stage,
        version=version,
        complete=complete,
        items=items,
        missing=missing,
        rejected=rejected,
        next_step=_next_step(stage, complete, items, evidence),
    )


def _refused(item: ReviewItem, answer: ReviewFinding, evidence: Evidence) -> str | None:
    if not answer.note.strip():
        return "cần ghi chú ngắn"
    if item.kind == "engine" and item.issue_count and answer.result in ("passed", "adjusted"):
        return f"còn {item.issue_count} vấn đề nên chưa thể ghi {answer.result}"
    if answer.result == "adjusted" and not evidence.adjusted:
        return "không có lần tự chỉnh nào của bạn ở giai đoạn này trong danh sách thay đổi"
    if answer.result == "proposed" and not evidence.has_proposal:
        return "chưa có thẻ đề xuất nào đang chờ kỹ sư"
    return None


def _next_step(
    stage: Stage, complete: bool, items: Sequence[ReviewItem], evidence: Evidence
) -> str:
    if not complete:
        return (
            "Rà các mục trong missing (và sửa mục trong rejected), rồi gọi lại design_review với "
            "findings cho mọi mục đó: item_id, result, note."
        )
    if stage == Stage.SIZING and not evidence.system:
        return (
            "Cả hệ thống đã xong. Dừng ở đây: tóm tắt cho kỹ sư, nhắc các mục needs_engineer và "
            "proposed, rồi mời kỹ sư tự bấm Duyệt cuối trên Workbench."
        )
    waiting = any(i.result in ("needs_engineer", "proposed") for i in items)
    return (
        "Báo kỹ sư kết quả rà"
        + (", nêu rõ các mục needs_engineer và proposed" if waiting else "")
        + ", rồi hỏi sửa tiếp hay đi tiếp."
    )


# --- đọc dữ liệu -------------------------------------------------------------------------------


class ReviewService:
    def __init__(self, orchestrator: Orchestrator, questionnaires: QuestionnaireStore | None):
        self.orch, self.questionnaires = orchestrator, questionnaires

    def review(
        self, project_id: str, stage: Stage, findings: Sequence[ReviewFinding] = ()
    ) -> StageReview:
        bundle = self.orch.bundle(project_id)
        upto = DESIGN_STAGES[: DESIGN_STAGES.index(stage) + 1]
        entries = {Stage(s["stage"]): s for s in bundle["stages"]}
        if entries[stage]["version"] is None:
            raise TransitionError(f"Stage {stage} chưa có bản nháp để rà", reason="no_draft")
        old = [str(s) for s in upto if entries[s]["needs_update"] is not None]
        if old:
            raise TransitionError(
                f"Cần cập nhật {', '.join(old)} trước khi rà", reason="needs_update"
            )
        rows = {s: row for s in upto if (row := self.orch.revisions.latest(project_id, s))}
        row = rows[stage]
        if stage == Stage.PANELS and not row["payload"].get("circuits"):
            raise TransitionError(
                "Panels mới có tủ tổng, chưa chia mạch nên chưa rà được", reason="circuits_missing"
            )
        evidence = Evidence(issues=validation_issues(row))
        self._measure(project_id, stage, rows, evidence)
        changes = self.orch.changes.list(project_id, CHANGE_SETS_READ)
        live = [c for c in changes if not c.undone and c.undo_of is None and stage in c.versions]
        evidence.adjusted = any(c.actor == "agent" and c.basis == "own_initiative" for c in live)
        if stage == Stage.DEVICES:
            devices = row["payload"]["devices"]
            evidence.issues += unswitched(devices)
            evidence.hand_placed = hand_placed(devices, live)
            evidence.survey_notes = self._survey_notes(project_id)
        if stage == Stage.SIZING:
            evidence.system = [
                f"Giai đoạn {STAGE_TEXT[Stage(b['stage'])]} {BLOCKER_TEXT.get(b['reason'], b['reason'])}"
                for b in bundle["blockers"]
                if (b["stage"], b["reason"]) != (str(stage), "busy")  # phiên của chính lượt rà
            ]
        return build(stage, int(row["version"]), evidence, findings)

    def _survey_notes(self, project_id: str) -> list[str]:
        latest = self.questionnaires.read(project_id) if self.questionnaires else None
        answers = ((latest or {}).get("submission") or {}).get("answers") or []
        return [
            f"{str(a['question_id']).removeprefix(NOTE_QUESTION_PREFIX)}: {a['value']}"
            for a in answers
            if str(a["question_id"]).startswith(NOTE_QUESTION_PREFIX) and a.get("value")
        ]

    def _measure(
        self,
        project_id: str,
        stage: Stage,
        rows: Mapping[Stage, Mapping[str, Any]],
        evidence: Evidence,
    ) -> None:
        """Số đo so với ngưỡng đề xuất (§5.4), kèm việc kỹ sư đã quyết định gì với từng tình hình."""
        advisor, wanted = self.orch.advisor, MEASURED.get(stage)
        if advisor is None:
            return
        cards = advisor.store.proposals(project_id, ("pending", "kept"))
        evidence.has_proposal = any(p.status == "pending" for p in cards)
        if wanted is None:
            return
        try:
            limits = advisor.limits(rows)
        except TransitionError as error:  # playbook thiếu ngưỡng: nêu ra, không coi là đạt
            evidence.issues.append(
                Issue(code=error.code, severity=Severity.WARNING, message=str(error))
            )
            return
        waiting: list[Problem] = []
        fresh: list[Problem] = []
        for at, problem, now in measured(rows, limits, cards):
            if at != stage:
                continue
            if now == "kept":
                evidence.kept.add(str(wanted))
                continue
            (waiting if now == "pending" else fresh).append(problem)
        evidence.issues += [p.issue for p in (*waiting, *fresh)]
        if waiting and not fresh:
            evidence.waiting.add(str(wanted))

    def warnings(self, project_id: str) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """Cảnh báo của mọi bản nháp hiện tại (M56): ``stored`` lưu cùng bản nháp, ``measured`` là số đo
        ở trên. ``settled``: kỹ sư đã chọn giữ nguyên hoặc đang có thẻ chờ. Không đo được thì
        ``measured`` rỗng, còn giai đoạn đo được mà không có gì thì có mặt với danh sách rỗng."""
        rows = {s: row for s in DESIGN_STAGES if (row := self.orch.revisions.latest(project_id, s))}
        if not (rows.get(Stage.PANELS) or {"payload": {}})["payload"].get("circuits"):
            rows.pop(Stage.PANELS, None)  # mới có tủ tổng: engine tủ điện chưa chạy
        stored = {
            str(stage): [
                _brief(i) for i in validation_issues(row) if i.severity == Severity.WARNING
            ]
            for stage, row in rows.items()
        }
        found: dict[str, list[dict[str, Any]]] = {}
        advisor = self.orch.advisor
        if advisor is not None and Stage.PANELS in rows:
            try:
                limits = advisor.limits(rows)
                cards = advisor.store.proposals(project_id, ("pending", "kept"))
                noted = {str(s): list[dict[str, Any]]() for s in MEASURED if s in rows}
                for stage, problem, now in measured(rows, limits, cards):
                    if str(stage) in noted:
                        noted[str(stage)].append(_brief(problem.issue, settled=now is not None))
                found = noted
            except Exception as error:  # noqa: BLE001 — thiếu số đo không được làm hỏng lượt
                log.warning("draft not measured", extra={"error_type": type(error).__name__})
        return {"stored": stored, "measured": found}


def measured(
    rows: Mapping[Stage, Mapping[str, Any]], limits: Thresholds, cards: Sequence[Proposal]
) -> Iterator[tuple[Stage, Problem, str | None]]:
    """Số đo vượt ngưỡng đề xuất, kèm trạng thái thẻ của đúng tình hình đó. Lỗi thật đã nằm trong kết quả
    kiểm tra của bản nháp nên không tính ở đây."""
    status = {p.situation_hash: p.status for p in cards}
    stages = {str(code): stage for stage, code in MEASURED.items()}
    for problem in measure(design_of(rows), limits):
        stage = stages.get(str(problem.issue.code))
        if stage is not None and problem.issue.severity != Severity.ERROR:
            yield stage, problem, status.get(problem.situation_hash)


def _brief(issue: Issue, *, settled: bool = False) -> dict[str, Any]:
    return {
        "code": str(issue.code),
        "entity_type": issue.entity_type,
        "entity_id": issue.entity_id,
        "message": issue.message,
        "settled": settled,
    }


def validation_issues(row: Mapping[str, Any]) -> list[Issue]:
    found = (row.get("validation") or {}).get("issues") or []
    return [Issue.model_validate(i) for i in found]


def _label(device: Mapping[str, Any]) -> str:
    return str(device.get("name") or device["proposed_id"])


def unswitched(devices: Sequence[Mapping[str, Any]]) -> list[Issue]:
    controlled = {i for d in devices for i in d.get("controls_device_ids") or []}
    return [
        Issue(
            code=ErrorCode.PLACEMENT_INVALID,
            severity=Severity.WARNING,
            message=f"{_label(d)} chưa có công tắc điều khiển",
            entity_type="device",
            entity_id=d["device_id"],
            data={"check": "references"},
        )
        for d in devices
        if d["device_type"] == "light" and d["device_id"] not in controlled
    ]


def hand_placed(
    devices: Sequence[Mapping[str, Any]], changes: Sequence[DesignChangeSet]
) -> list[str]:
    """Engine tránh nội thất và cánh cửa khi tự đặt; chỗ do người hay agent chọn thì phải nhìn lại."""
    moved = {
        c.entity_id
        for found in changes
        for c in found.changes
        if c.cause == "direct"
        and (c.kind == "added" or any(f.path == "position_m" for f in c.fields))
    }
    return [
        f"{_label(d)} đặt tay, engine chưa kiểm chỗ này"
        for d in devices
        if d["device_type"] in ("outlet", "switch")
        and (
            d["device_id"] in moved
            or d["meta"]["origin"] in ("engineer", "agent")
            or "position_m" in (d["meta"].get("locked_fields") or [])
        )
    ]
