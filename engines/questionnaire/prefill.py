"""Điền sẵn câu trả lời phiếu khảo sát từ IFC kiến trúc (docs/architecture.md §9.4).

Hàm thuần (contracts + thư viện chuẩn). Quy tắc, từ khóa và giá trị điền đều lấy từ playbook
(``quy_tac_dien_san``, ``lua_chon_khao_sat``), không có danh mục thiết bị trong code.

So khớp từ khóa: không phân biệt hoa thường, theo ranh giới chữ cái (chữ số liền kề vẫn khớp, ví dụ
"TuLanh2Canh" khớp "tulanh"). Trường văn bản có dấu tiếng Việt so với từ khóa giữ dấu ("Phòng bé"
không khớp "bể"); trường không dấu (ASCII) so với từ khóa đã bỏ dấu ("BAN AN 6N" khớp "bàn ăn").
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from pydantic import JsonValue

from contracts.playbook import PrefillRule, SurveyOption, SurveyQuestion
from contracts.project import Space
from contracts.questionnaire import (
    ModelInventory,
    Prefill,
    PrefillEvidence,
    PrefillSource,
)

_SEPARATORS = re.compile(r"[\W_]+")


def _clean(text: str) -> str:
    return " ".join(_SEPARATORS.sub(" ", unicodedata.normalize("NFC", text).casefold()).split())


def strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt (đ → d)."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return unicodedata.normalize("NFC", "".join(c for c in text if unicodedata.category(c) != "Mn"))


@lru_cache(maxsize=4096)
def _pattern(keyword: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![^\W\d_]){re.escape(keyword)}(?![^\W\d_])")


@dataclass(frozen=True)
class _Text:
    accented: str  # đã chuẩn hóa, giữ dấu
    plain: str  # đã bỏ dấu
    has_accents: bool


def _text(raw: str) -> _Text:
    accented = _clean(raw)
    plain = strip_accents(accented)
    return _Text(accented, plain, plain != accented)


def matches(texts: Iterable[str | None], keyword: str) -> bool:
    """``keyword`` có xuất hiện (nguyên chữ) trong một trong các trường văn bản."""
    key = _text(keyword)
    if not key.accented:
        return False
    for raw in texts:
        if not raw:
            continue
        text = _text(raw)
        if text.has_accents:
            if _pattern(key.accented).search(text.accented):
                return True
        elif _pattern(key.plain).search(text.plain):
            return True
    return False


def matches_any(texts: Sequence[str | None], keywords: Iterable[str]) -> bool:
    return any(matches(texts, keyword) for keyword in keywords)


@dataclass(frozen=True)
class _Candidate:
    candidate_id: str
    ifc_class: str
    name: str | None
    texts: tuple[str | None, ...]
    space_id: str | None  # phòng chứa (với phòng: chính nó)
    is_space: bool


@dataclass
class _Acc:
    question: SurveyQuestion
    scope_id: str | None
    value: JsonValue = None
    source: PrefillSource = "inferred"
    option_sources: dict[str, PrefillSource] = field(default_factory=dict)
    evidence: dict[str, PrefillEvidence] = field(default_factory=dict)
    rule_ids: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def note(self, rule: PrefillRule, evidence: Iterable[_Candidate]) -> None:
        if rule.rule_id not in self.rule_ids:
            self.rule_ids.append(rule.rule_id)
        if rule.note and rule.note not in self.notes:
            self.notes.append(rule.note)
        for c in evidence:
            self.evidence.setdefault(
                c.candidate_id,
                PrefillEvidence(
                    element_id=c.candidate_id,
                    ifc_class=c.ifc_class,
                    name=c.name,
                    space_id=c.space_id,
                ),
            )

    def set(self, value: JsonValue, source: PrefillSource) -> None:
        self.value, self.source = value, source

    def add(self, option: str, source: PrefillSource) -> None:
        current = list(self.value) if isinstance(self.value, list) else []
        if option not in current:
            current.append(option)
            self.option_sources[option] = source
        elif source == "ifc":
            self.option_sources[option] = "ifc"
        self.value = current

    def count(self, option: str | None, n: int, source: PrefillSource) -> None:
        cap = self.question.max_value
        n = min(n, cap) if cap is not None else n
        if option is None:
            old = self.value if isinstance(self.value, int) else 0
            if n > old or (n == old and source == "ifc"):
                self.value, self.source = n, source
            return
        counts = dict(self.value) if isinstance(self.value, dict) else {}
        raw = counts.get(option, 0)
        old = raw if isinstance(raw, int) else 0
        if n > old or (n == old and source == "ifc"):
            counts[option] = n
            self.option_sources[option] = source
        self.value = counts

    def result(self) -> Prefill | None:
        if self.value is None or self.value in ([], {}, 0):
            return None
        source = self.source
        if self.question.answer_type in ("multi_choice", "count_by_option"):
            source = "ifc" if all(s == "ifc" for s in self.option_sources.values()) else "inferred"
        return Prefill(
            question_id=self.question.question_id,
            scope_id=self.scope_id,
            value=self.value,
            source=source,
            option_sources=dict(self.option_sources),
            evidence=list(self.evidence.values()),
            rule_ids=self.rule_ids,
            notes=self.notes,
        )


def _candidates(spaces: Sequence[Space], inventory: ModelInventory) -> list[_Candidate]:
    result = [
        _Candidate(
            candidate_id=s.space_id,
            ifc_class="IfcSpace",
            name=s.long_name or s.name,
            texts=(s.name, s.long_name),
            space_id=s.space_id,
            is_space=True,
        )
        for s in spaces
    ]
    result += [
        _Candidate(
            candidate_id=e.element_id,
            ifc_class=e.ifc_class,
            name=e.name,
            texts=(e.name, e.object_type, e.type_name, e.predefined_type),
            space_id=e.space_id,
            is_space=False,
        )
        for e in inventory.elements
    ]
    return result


def _allowed(rule: PrefillRule, c: _Candidate) -> bool:
    if rule.target == "element" and c.is_space:
        return False
    if rule.target == "space" and not c.is_space:
        return False
    if rule.ifc_classes and c.ifc_class not in rule.ifc_classes:
        return False
    return not (rule.exclude_keywords and matches_any(c.texts, rule.exclude_keywords))


def _room_option(options: Sequence[SurveyOption], room: Space | None) -> SurveyOption | None:
    """Lựa chọn có từ khóa phòng khớp tên phòng (ưu tiên từ khóa dài nhất)."""
    if room is None:
        return None
    best: tuple[int, SurveyOption] | None = None
    for option in options:
        for keyword in option.room_keywords:
            if matches((room.name, room.long_name), keyword) and (
                best is None or len(keyword) > best[0]
            ):
                best = (len(keyword), option)
    return best[1] if best else None


def _area_option(options: Sequence[SurveyOption], area: float | None) -> SurveyOption | None:
    sized = sorted(
        ((o.max_area_m2, o.order, o) for o in options if o.max_area_m2 is not None),
        key=lambda t: (t[0], t[1]),
    )
    if area is None or not sized:
        return None
    for limit, _, option in sized:
        if area <= limit:
            return option
    return sized[-1][2]


def _apply(
    acc: _Acc,
    rule: PrefillRule,
    groups: list[list[_Candidate]],
    options: Sequence[SurveyOption],
    rooms: dict[str, Space],
) -> None:
    question = acc.question
    kind = question.answer_type
    primary = groups[0]
    evidence = {c.candidate_id: c for group in groups for c in group}.values()
    source = rule.confidence
    valid = {o.value for o in options}
    if rule.mode in ("set", "add"):
        if rule.value is None or (valid and rule.value not in valid):
            return
        if kind == "multi_choice":
            acc.add(rule.value, source)
        elif kind == "count_by_option":
            acc.count(rule.value, 1, source)
        else:
            acc.set(rule.value, source)
    elif rule.mode == "count":
        unique = len({c.candidate_id for c in primary})
        if kind == "count_by_option":
            if rule.value is None or rule.value not in valid:
                return
            acc.count(rule.value, unique, source)
        elif kind == "integer":
            acc.count(None, unique, source)
        else:
            return
    elif rule.mode == "by_room":
        tally: dict[str, int] = {}
        for c in primary:
            option = _room_option(options, rooms.get(c.space_id or ""))
            if option is not None:
                tally[option.value] = tally.get(option.value, 0) + 1
        if not tally:
            return
        for value, n in tally.items():
            if kind == "multi_choice":
                acc.add(value, source)
            elif kind == "count_by_option":
                acc.count(value, n, source)
            else:
                acc.set(max(tally, key=lambda v: tally[v]), source)
                break
    elif rule.mode == "by_area":
        option = _area_option(options, rooms[acc.scope_id].area_m2 if acc.scope_id else None)
        if option is None:
            return
        acc.set(option.value, source)
    elif rule.mode == "containing_space":
        room_id = next((c.space_id for c in primary if c.space_id), None)
        if room_id is None:
            return
        acc.set(room_id, source)
    else:
        return
    acc.note(rule, evidence)


def _model_value(
    rule: PrefillRule, spaces: Sequence[Space], inventory: ModelInventory
) -> JsonValue:
    if rule.mode == "storey_count":
        return len({s.storey_id for s in spaces}) or None
    if rule.mode == "floor_area":
        total = sum(s.area_m2 or 0.0 for s in spaces)
        return round(total) if total >= 1 else None
    if rule.mode == "project_name":
        return inventory.project_name or None
    return None


def compute_prefill(
    rules: Sequence[PrefillRule],
    questions: Sequence[SurveyQuestion],
    options: Sequence[SurveyOption],
    spaces: Sequence[Space],
    inventory: ModelInventory,
) -> list[Prefill]:
    """Áp quy tắc theo ``order``: câu phạm vi ``room`` xét từng phòng (mọi nhóm từ khóa phải khớp
    trong cùng phòng), câu cấp công trình xét toàn mô hình. Kiểu ``set`` của quy tắc sau ghi đè;
    ``count`` lấy giá trị lớn nhất giữa các quy tắc; ``add`` hợp các lựa chọn."""
    by_id = {q.question_id: q for q in questions}
    options_of: dict[str, list[SurveyOption]] = {}
    for option in sorted(options, key=lambda o: (o.question_id, o.order)):
        options_of.setdefault(option.question_id, []).append(option)
    rooms = {s.space_id: s for s in spaces}
    candidates = _candidates(spaces, inventory)
    accs: dict[tuple[str, str | None], _Acc] = {}

    def acc_for(question: SurveyQuestion, scope_id: str | None) -> _Acc:
        key = (question.question_id, scope_id)
        if key not in accs:
            accs[key] = _Acc(question, scope_id)
        return accs[key]

    for rule in sorted(rules, key=lambda r: (r.order, r.rule_id)):
        question = by_id.get(rule.question_id)
        if question is None:
            continue
        if rule.target == "model":
            value = _model_value(rule, spaces, inventory)
            if value is None or question.scope == "room":
                continue
            if isinstance(value, int) and question.max_value is not None:
                value = min(value, question.max_value)
            acc = acc_for(question, None)
            acc.set(value, rule.confidence)
            acc.note(rule, ())
            continue
        pool = [c for c in candidates if _allowed(rule, c)]
        if rule.keyword_groups:
            groups = [[c for c in pool if matches_any(c.texts, g)] for g in rule.keyword_groups]
        elif rule.ifc_classes:
            groups = [pool]
        else:
            continue
        opts = options_of.get(question.question_id, [])
        if question.scope == "room":
            for room_id in rooms:
                local = [[c for c in g if c.space_id == room_id] for g in groups]
                if all(local):
                    _apply(acc_for(question, room_id), rule, local, opts, rooms)
        elif all(groups):
            _apply(acc_for(question, None), rule, groups, opts, rooms)

    order = {q.question_id: (q.order, q.question_id) for q in questions}
    results = [r for r in (a.result() for a in accs.values()) if r is not None]
    return sorted(results, key=lambda p: (order[p.question_id], p.scope_id or ""))
