"""Draft Phase 3 ``sizing`` trên ``design_revisions`` (docs/architecture.md §8.3, §8.4, §12.6).

``SizingDraftService`` bind một lượt chạy (project, ``SizingWorkspace`` = panels + routing đã duyệt và
playbook đã ghim, ``RevisionStore``, ``SourceRefs``, renderer SLD) và cung cấp:

- system: ``sizing_run(mode, affected_owner_ids)`` — chạy ``run_sizing`` (3.3 → 3.8) và lưu draft
  (``created_by="system"``), dùng khi vào stage. Không có trong toolset Agent.
- agent: ``sizing_validate``, ``sizing_get_draft``, ``sizing_explain_entity``,
  ``sizing_modify_draft``, ``sizing_rerun``; kỹ sư sửa qua ``modify(..., actor="engineer")`` (API).

Sửa tay (§12.6): ``set`` line ``cable.catalog_id`` / ``protection.catalog_id``, panel
``cabinet_catalog_id``, containment ``catalog_id`` (``containment.catalog_id``). Trường sửa **tự khóa**
(cả Agent lẫn kỹ sư, để engine giữ nguyên khi kiểm tra lại); Agent không ghi đè được trường do kỹ sư
khóa (``meta.origin="engineer"``). Sau sửa, backend chạy lại 3.4–3.8 với ``mode="affected_only"`` cho
tuyến bị sửa (tuyến khác giữ nguyên, 3.5–3.8 kiểm tra lại toàn bộ), không đổi trường khóa.
Mỗi lần lưu tự render **SLD hoàn chỉnh** (``panel_render_sld(stage="sizing")``, artifact ``sld_final``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, JsonValue

from contracts.common import (
    ArtifactRef,
    DraftOperation,
    EntityChange,
    GetDraftOutput,
    Issue,
    ModifyDraftOutput,
    Page,
    RevisionDiff,
    RevisionRef,
    SaveDraftOutput,
    Severity,
    SourceRefs,
    Stage,
    ToolResult,
    ValidationReport,
    canonical_hash,
)
from contracts.locks import (
    AGENT_LOCK_REFUSAL,
    engineer_locked,
    lock_op_update,
    lock_state,
    lock_update,
)
from contracts.reconcile import ReconcileReport
from contracts.sizing import (
    SIZING_DRAFT_SECTIONS,
    ContainmentSizing,
    ExplainEntityInput,
    ExplainEntityOutput,
    LineSizing,
    PanelSelection,
    SizingPayload,
    SizingRunInput,
    SizingRunOutput,
    SizingWorkspace,
)
from database.errors import VersionConflict
from database.revision_rows import revision_to_row, same_sources
from database.revision_store import RevisionStore
from engines.circuits.common import PlaybookBlocked
from engines.reconcile.locks import lock_violations
from engines.reconcile.sizing import reconcile_sizing
from engines.sizing.cable import cable_spec_for, line_owners
from engines.sizing.common import is_locked
from engines.sizing.explain import explain_entity
from engines.sizing.network import supply_profile
from engines.sizing.protection import protection_candidates, protection_spec
from engines.sizing.runner import SizingLoopResult, run_sizing
from engines.validation.sizing import (
    CHECKED_RULES,
    ENTITY_SECTIONS,
    has_errors,
    validate_sizing,
)
from tools.phase1.placement_drafts import LockConflict
from tools.phase3.routing_tools import blocked

log = logging.getLogger(__name__)

Actor = Literal["agent", "engineer", "system"]
SCHEMA_VERSION = 1
SLD_FINAL_KIND = "sld_final"
LINE_PATHS = ("cable.catalog_id", "protection.catalog_id")
PANEL_PATHS = ("cabinet_catalog_id",)
CONTAINMENT_PATHS = ("catalog_id",)
LOCKABLE = {
    "circuit": ("cable", "protection"),
    "feeder": ("cable", "protection"),
    "panel": PANEL_PATHS,
    "containment": CONTAINMENT_PATHS,
}
_ALIASES = {"containment.catalog_id": "catalog_id"}
RenderSld = Callable[[str, int], list[ArtifactRef]]


def _comparable(entity: BaseModel) -> dict[str, Any]:
    return entity.model_dump(mode="json", exclude={"meta"})


class SizingBlocked(RuntimeError):
    """Engine sizing bị chặn vì thiếu dữ liệu playbook (``PLAYBOOK_MISSING_DATA``)."""

    code = "PLAYBOOK_MISSING_DATA"

    def __init__(self, error: PlaybookBlocked):
        self.error = error
        self.missing = list(error.missing)
        names = ", ".join(sorted({m.entity_id or m.field for m in self.missing}))
        super().__init__(f"Thiếu dữ liệu playbook để tính sizing: {names}")


class SizingDraftService:
    def __init__(
        self,
        project_id: str,
        *,
        workspace: SizingWorkspace,
        revisions: RevisionStore,
        source_refs: SourceRefs,
        panels_ref: RevisionRef,
        routing_ref: RevisionRef,
        render_sld: RenderSld | None = None,
    ):
        self.project_id = project_id
        self.ws = workspace
        self.revisions = revisions
        self.source_refs = source_refs
        self.panels_ref = panels_ref
        self.routing_ref = routing_ref
        self._render_sld = render_sld

    # --- đọc ---------------------------------------------------------------------------------

    def latest(self) -> dict[str, Any] | None:
        return self.revisions.latest(self.project_id, Stage.SIZING)

    @staticmethod
    def payload_of(row: Mapping[str, Any] | None) -> SizingPayload | None:
        if not row or row.get("schema_version") != SCHEMA_VERSION:
            return None
        return SizingPayload.model_validate(row["payload"])

    def _current(self) -> tuple[dict[str, Any], SizingPayload]:
        latest = self.latest()
        payload = self.payload_of(latest)
        if latest is None or payload is None:
            raise ValueError("Chưa có draft sizing; chạy stage sizing trước")
        return latest, payload

    # --- tính --------------------------------------------------------------------------------

    def compute(
        self,
        *,
        mode: Literal["full", "affected_only"] = "full",
        affected_owner_ids: Sequence[str] = (),
        previous: SizingPayload | None = None,
    ) -> tuple[SizingPayload, SizingLoopResult]:
        """``run_sizing`` giữ mọi trường khóa của ``previous`` (cáp/CB, vỏ tủ, cỡ ống/máng)."""
        cabinets, runs = self._locked_choices(previous)
        try:
            result = run_sizing(
                self.ws,
                mode=mode,
                affected_owner_ids=affected_owner_ids,
                previous=list(previous.lines) if previous else [],
                locked_cabinets=cabinets,
                locked_containments=runs,
            )
        except PlaybookBlocked as error:
            raise SizingBlocked(error) from error
        return self._payload(result, previous), result

    @staticmethod
    def _locked_choices(
        previous: SizingPayload | None,
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Vỏ tủ và cỡ ống/máng đã khóa của bản trước."""
        cabinets = {
            p.panel_id: p.cabinet_catalog_id
            for p in (previous.panel_selections if previous else [])
            if is_locked(p.meta.locked_fields, "cabinet_catalog_id")
        }
        runs = {
            c.containment_id: c.catalog_id
            for c in (previous.containment_sizings if previous else [])
            if is_locked(c.meta.locked_fields, "catalog_id")
        }
        return cabinets, runs

    def _payload(self, result: SizingLoopResult, previous: SizingPayload | None) -> SizingPayload:
        payload = SizingPayload(
            routing_ref=self.routing_ref,
            panels_ref=self.panels_ref,
            supply_profile_id=supply_profile(self.ws).supply_profile_id,
            lines=result.lines,
            rcd_selections=result.rcd_selections,
            panel_selections=result.panel_selections,
            containment_sizings=result.containment_sizings,
            unresolved=result.unresolved,
        )
        if previous is not None:
            payload = self._keep_locks(payload, previous)
        return payload

    @staticmethod
    def _keep_locks(payload: SizingPayload, previous: SizingPayload) -> SizingPayload:
        """Engine sinh meta mới cho tủ/ống: mang ``locked_fields``/``origin`` của bản trước sang."""
        update: dict[str, Any] = {}
        for section in ("panel_selections", "containment_sizings", "rcd_selections"):
            _, id_field = ENTITY_SECTIONS[section]
            old = {getattr(e, id_field): e for e in getattr(previous, section)}
            items = []
            for entity in getattr(payload, section):
                before = old.get(getattr(entity, id_field))
                if before is not None and before.meta.locked_fields:
                    meta = entity.meta.model_copy(
                        update={
                            **lock_state(before.meta),
                            "origin": before.meta.origin,
                        }
                    )
                    entity = entity.model_copy(update={"meta": meta})
                items.append(entity)
            update[section] = items
        return payload.model_copy(update=update)

    # --- kiểm tra, meta, diff, lưu -------------------------------------------------------------

    def validation(
        self, payload: SizingPayload, previous: SizingPayload | None = None
    ) -> ValidationReport:
        issues = validate_sizing(payload, self.ws, previous)
        return ValidationReport(
            valid=not has_errors(issues),
            validated_payload_hash=canonical_hash(payload),
            issues=issues,
            checked_rules=CHECKED_RULES,
        )

    @staticmethod
    def stamp(
        payload: SizingPayload, previous: SizingPayload | None, version: int
    ) -> SizingPayload:
        """Thực thể không đổi giữ ``meta`` cũ (khóa/origin theo bản mới); đổi/mới nhận
        ``updated_in_version``. Các mục được sắp theo id để payload tất định."""
        update: dict[str, Any] = {}
        for section, (_entity_type, id_field) in ENTITY_SECTIONS.items():
            old = {getattr(e, id_field): e for e in getattr(previous, section)} if previous else {}
            items = []
            for entity in getattr(payload, section):
                before = old.get(getattr(entity, id_field))
                keep = {**lock_state(entity.meta), "origin": entity.meta.origin}
                if before is not None and _comparable(before) == _comparable(entity):
                    meta = before.meta.model_copy(update=keep)
                else:
                    meta = entity.meta.model_copy(update={**keep, "updated_in_version": version})
                items.append(entity.model_copy(update={"meta": meta}))
            update[section] = sorted(items, key=lambda e: str(getattr(e, id_field)))
        return payload.model_copy(update=update)

    @staticmethod
    def diff(
        previous: SizingPayload | None, current: SizingPayload, base: int | None
    ) -> RevisionDiff:
        changes: list[EntityChange] = []
        for section, (entity_type, id_field) in ENTITY_SECTIONS.items():
            old = {getattr(e, id_field): e for e in getattr(previous, section)} if previous else {}
            new = {getattr(e, id_field): e for e in getattr(current, section)}
            changes += [
                EntityChange(entity_type=entity_type, entity_id=k, change="removed")
                for k in sorted(set(old) - set(new))
            ]
            changes += [
                EntityChange(entity_type=entity_type, entity_id=k, change="added")
                for k in sorted(set(new) - set(old))
            ]
            for key in sorted(set(old) & set(new)):
                a, b = _comparable(old[key]), _comparable(new[key])
                fields = sorted(f for f in a if a[f] != b[f])
                if fields:
                    changes.append(
                        EntityChange(
                            entity_type=entity_type, entity_id=key, change="modified", fields=fields
                        )
                    )
        return RevisionDiff(
            base_version=base,
            changes=sorted(changes, key=lambda c: (c.entity_type, c.entity_id, c.change)),
        )

    def _save(
        self,
        payload: SizingPayload,
        previous: SizingPayload | None,
        latest: Mapping[str, Any] | None,
        request_id: str,
        actor: Actor,
        extra_issues: Sequence[Issue] = (),
    ) -> SaveDraftOutput:
        base = int(latest["version"]) if latest else None
        version = (base or 0) + 1
        payload = self.stamp(payload, previous, version)
        validation = self.validation(payload)
        if extra_issues:
            issues = [*validation.issues, *extra_issues]
            validation = validation.model_copy(
                update={"issues": issues, "valid": not has_errors(issues)}
            )
        diff = self.diff(previous, payload, base)
        refs = self.source_refs.model_copy(
            update={"routing_graph_revision": self.ws.routing.routing_graph_revision}
        )
        row = revision_to_row(
            request_id=request_id,
            payload=payload,
            schema_version=SCHEMA_VERSION,
            source_refs=refs,
            validation=validation,
            diff=diff,
            created_by=actor,
        )
        saved = self.revisions.save(self.project_id, Stage.SIZING, row, base)["row"]
        plan_id, saved_version = str(saved["plan_id"]), int(saved["version"])
        log.info(
            "sizing draft saved",
            extra={
                "project_id": self.project_id,
                "stage": "sizing",
                "version": saved_version,
                "lines": len(payload.lines),
                "unresolved": len(payload.unresolved),
                "valid": validation.valid,
            },
        )
        artifacts: list[ArtifactRef] = []
        if self._render_sld is not None:
            try:  # §8.4 (5): artifact lỗi không làm mất revision
                artifacts = self._render_sld(plan_id, saved_version)
            except Exception:  # noqa: BLE001
                log.exception("panel_render_sld failed", extra={"stage": "sizing"})
                artifacts = [
                    ArtifactRef(
                        artifact_id=f"sld:{plan_id}:{saved_version}",
                        kind=SLD_FINAL_KIND,
                        status="failed",
                    )
                ]
        return SaveDraftOutput(
            plan_id=plan_id,
            version=saved_version,
            payload_hash=saved["payload_hash"],
            validation=validation,
            diff=diff,
            artifacts=artifacts,
        )

    def _request_id(self, kind: str, base: int | None, extra: Any) -> str:
        key = canonical_hash(
            {
                "base": base,
                "playbook": self.source_refs.playbook_revision,
                "panels": self.panels_ref.payload_hash,
                "routing": self.routing_ref.payload_hash,
                "extra": extra,
            }
        )
        return f"sizing:{kind}:{key[:40]}"

    # --- system ------------------------------------------------------------------------------

    def sizing_run(
        self,
        mode: Literal["full", "affected_only"] = "full",
        affected_owner_ids: list[str] | None = None,
        *,
        actor: Actor = "system",
    ) -> ToolResult[SizingRunOutput]:
        """Chạy 3.3 → 3.8 trên draft mới nhất (giữ trường khóa) và lưu revision mới. Idempotent:
        kết quả trùng draft mới nhất và cùng nguồn đã ghim → không tạo version mới; cùng bản nền + đầu vào → cùng
        ``request_id`` (RPC trả bản đã lưu)."""
        request = SizingRunInput(mode=mode, affected_owner_ids=affected_owner_ids or [])
        latest = self.latest()
        previous = self.payload_of(latest)
        base = int(latest["version"]) if latest else None
        payload, result = self.compute(
            mode=request.mode, affected_owner_ids=request.affected_owner_ids, previous=previous
        )
        if self._unchanged(payload, previous, base) and same_sources(latest, self.source_refs):  # type: ignore[arg-type]
            report = ValidationReport.model_validate(latest["validation"])  # type: ignore[index]
            stored = previous
        else:
            request_id = self._request_id("run", base, request.model_dump(mode="json"))
            report = self._save(payload, previous, latest, request_id, actor).validation
            stored = self.payload_of(self.latest()) or payload
        assert stored is not None
        return ToolResult[SizingRunOutput](
            status="ok" if report.valid else "partial",
            data=SizingRunOutput(
                payload=stored,
                iterations_total=result.iterations_total,
                unresolved=stored.unresolved,
            ),
            issues=report.issues,
        )

    def sizing_reconcile(self) -> tuple[SaveDraftOutput, ReconcileReport]:
        """Tính lại phần bị ảnh hưởng (``reconcile_sizing``, M35) và lưu version mới ghim nguồn hiện tại.

        Trường khóa giữ nguyên; giá trị khóa không còn đạt → ``LOCK_CONFLICT`` mức lỗi trong báo cáo."""
        latest, previous = self._current()
        cabinets, runs = self._locked_choices(previous)
        try:
            outcome = reconcile_sizing(
                self.ws,
                previous.lines,
                locked_cabinets=cabinets,
                locked_containments=runs,
                base=previous.routing_ref,
                target=self.routing_ref,
            )
        except PlaybookBlocked as error:
            raise SizingBlocked(error) from error
        payload = self._payload(outcome.result, previous)
        conflicts = lock_violations(
            [
                *((x.owner_type, x.owner_id, f"Tuyến {x.owner_id}", x.meta) for x in payload.lines),
                *(
                    ("panel", s.panel_id, f"Vỏ tủ {s.panel_id}", s.meta)
                    for s in payload.panel_selections
                ),
                *(
                    ("containment", c.containment_id, f"Ống/máng {c.containment_id}", c.meta)
                    for c in payload.containment_sizings
                ),
            ],
            self.validation(payload).issues,
            LOCKABLE,
        )
        conflicted = {i.entity_id for i in conflicts}
        report = outcome.report.model_copy(
            update={
                "issues": conflicts,
                "entities": [
                    e.model_copy(update={"status": "lock_conflict"})
                    if e.entity_id in conflicted
                    else e
                    for e in outcome.report.entities
                ],
            }
        )
        base = int(latest["version"])
        saved = self._save(
            payload,
            previous,
            latest,
            self._request_id(
                "reconcile",
                base,
                [self.panels_ref.version, self.routing_ref.version],
            ),
            "system",
            conflicts,
        )
        return saved, report

    def _unchanged(
        self, payload: SizingPayload, previous: SizingPayload | None, base: int | None
    ) -> bool:
        if previous is None or base is None:
            return False
        stamped = self.stamp(payload, previous, base + 1)
        return canonical_hash(stamped) == canonical_hash(previous)

    # --- tool agent ---------------------------------------------------------------------------

    def sizing_validate(self, payload: dict[str, JsonValue]) -> ToolResult[ValidationReport]:
        """Step 3.9 check of a complete SizingPayload without saving: every routed feeder/circuit has a LineSizing that passes overload (Ib <= In <= Iz, I2 <= 1.45 Iz), voltage drop, breaking capacity, automatic disconnection and thermal withstand; every RCD group has a device; every panel has a cabinet with enough modules incl. DU_PHONG_MO_DUN_PCT spare; every conduit/tray is sized within its fill limit; selectivity upstream/downstream (SELECTIVITY_NOT_MET warning); PLAYBOOK_UNVERIFIED warning per unapproved catalog item; engineer-locked fields unchanged (LOCK_CONFLICT)."""
        parsed = SizingPayload.model_validate(payload)
        report = self.validation(parsed, self.payload_of(self.latest()))
        return ToolResult[ValidationReport](
            status="ok",
            data=report,
            issues=[i for i in report.issues if i.severity != Severity.INFO],
        )

    def sizing_get_draft(
        self,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[GetDraftOutput]:
        """Page the current sizing draft. section ∈ lines, rcd_selections, panel_selections, containment_sizings, unresolved (default lines). entity_ids filters by owner_id/sizing_id/rcd_group_id/panel_id/containment_id. summary gives counts per section, worst voltage drop, iterations and validation issues per severity. Items carry meta.locked_fields (engineer locks)."""
        return sizing_draft_page(self.latest(), section, offset, limit, entity_ids)

    def sizing_explain_entity(
        self, entity_type: str, entity_id: str
    ) -> ToolResult[ExplainEntityOutput]:
        """Explain one result of the current sizing draft with the calculation steps and the numbers substituted (Ib, k factors, In, Iz, I2, voltage drop formula, Ik max/min, trip threshold, cabinet modules, conduit fill). entity_type ∈ line (entity_id = sizing_id or circuit/feeder id), rcd_group, panel, containment. Also returns the playbook parameters and catalog items used. Use it to answer the engineer and to explain unresolved issues."""
        request = ExplainEntityInput.model_validate(
            {"entity_type": entity_type, "entity_id": entity_id}
        )
        _latest, payload = self._current()
        out = explain_entity(self.ws, payload, request.entity_type, request.entity_id)
        return ToolResult[ExplainEntityOutput](status="ok", data=out)

    def sizing_modify_draft(
        self, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[Any]:
        """Apply catalog overrides to the current sizing draft as a NEW revision. Supported: set line cable.catalog_id (entity_id = sizing_id or circuit/feeder id; a cable catalog item with the same insulation as the installation), set line protection.catalog_id (device of an allowed kind/poles/curve for the line), set panel cabinet_catalog_id, set containment catalog_id. The edited field is locked automatically and the backend re-runs the checks 3.4-3.8 for the affected lines (locked fields never change). Engineer-locked fields → LOCK_CONFLICT; wrong expected_version → VERSION_CONFLICT."""
        try:
            result, notes = self.modify(expected_version, operations, "agent")
        except SizingBlocked as error:
            return blocked(error.error)
        return ToolResult[ModifyDraftOutput](
            status="ok", data=result, issues=result.validation.issues, assumptions=notes
        )

    def sizing_rerun(
        self, owner_ids: list[str], mode: Literal["full", "affected_only"] = "affected_only"
    ) -> ToolResult[Any]:
        """Re-run the sizing engine (3.3-3.8 with the upsizing loop) for the given feeders/circuits (mode=affected_only, other lines kept) or for everything (mode=full), keeping every locked field, and save the result as a new revision. Use after the engineer asks to recheck lines; never to override locks."""
        request = SizingRunInput(mode=mode, affected_owner_ids=owner_ids)
        known = {o.owner_id for o in line_owners(self.ws)}
        unknown = [oid for oid in request.affected_owner_ids if oid not in known]
        if unknown:
            raise ValueError(f"owner_id không có trong phương án tủ đã duyệt: {unknown}")
        latest, previous = self._current()
        base = int(latest["version"])
        try:
            payload, _result = self.compute(
                mode=request.mode, affected_owner_ids=request.affected_owner_ids, previous=previous
            )
        except SizingBlocked as error:
            return blocked(error.error)
        request_id = self._request_id("rerun", base, request.model_dump(mode="json"))
        saved = self._save(payload, previous, latest, request_id, "agent")
        return ToolResult[SaveDraftOutput](status="ok", data=saved, issues=saved.validation.issues)

    def tools_list(self) -> list[Any]:
        return [
            self.sizing_validate,
            self.sizing_get_draft,
            self.sizing_explain_entity,
            self.sizing_modify_draft,
            self.sizing_rerun,
        ]

    # --- sửa draft (agent + kỹ sư) --------------------------------------------------------------

    def modify(
        self,
        expected_version: int,
        operations: Sequence[DraftOperation | Mapping[str, Any]],
        actor: Actor,
        replace: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> tuple[ModifyDraftOutput, list[str]]:
        """Áp thao tác thành version mới; tính lại tuyến vừa sửa, kiểm tra cả hệ thống.

        ``replace``: hoàn tác (M37), section → id → phần tử đặt lại nguyên cả khóa (``None`` = bỏ)."""
        ops = [DraftOperation.model_validate(op) for op in operations]
        if not ops and not replace:
            raise ValueError("Cần ít nhất một thao tác")
        latest = self.latest()
        previous = self.payload_of(latest)
        if latest is None or previous is None or int(latest["version"]) != expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi sửa",
                {"current_version": latest["version"] if latest else None},
            )
        sections: dict[str, dict[str, Any]] = {
            "lines": {x.sizing_id: x for x in previous.lines},
            "panel_selections": {x.panel_id: x for x in previous.panel_selections},
            "containment_sizings": {x.containment_id: x for x in previous.containment_sizings},
        }
        touched: set[str] = set()
        notes: list[str] = []
        for op in ops:
            self._apply(op, sections, actor, touched, notes)
        models = {
            "lines": LineSizing,
            "panel_selections": PanelSelection,
            "containment_sizings": ContainmentSizing,
        }
        for section, items in (replace or {}).items():
            for key, value in items.items():
                if value is not None and key in sections[section]:
                    entity: Any = models[section].model_validate(value)
                    sections[section][key] = entity
                    if section == "lines":
                        touched.add(entity.owner_id)
        working = previous.model_copy(
            update={name: list(items.values()) for name, items in sections.items()}
        )
        payload, _result = self.compute(
            mode="affected_only", affected_owner_ids=sorted(touched), previous=working
        )
        request_id = self._request_id(
            "modify",
            expected_version,
            {
                "actor": actor,
                "ops": [o.model_dump(mode="json") for o in ops],
                **({"replace": replace} if replace else {}),
            },
        )
        saved = self._save(payload, previous, latest, request_id, actor)
        output = ModifyDraftOutput(
            plan_id=saved.plan_id,
            version=saved.version,
            validation=saved.validation,
            diff=saved.diff,
        )
        return output, notes

    def _find(self, op: DraftOperation, sections: dict[str, dict[str, Any]]) -> tuple[str, Any]:
        section = {
            "line": "lines",
            "panel": "panel_selections",
            "containment": "containment_sizings",
        }.get(op.entity_type)
        if section is None:
            raise ValueError("entity_type hợp lệ: line, panel, containment")
        items = sections[section]
        target = items.get(op.entity_id or "")
        if target is None and section == "lines":
            target = next((x for x in items.values() if x.owner_id == op.entity_id), None)
        if target is None:
            raise ValueError(f"Không có {op.entity_type} {op.entity_id} trong draft sizing")
        return section, target

    def _apply(
        self,
        op: DraftOperation,
        sections: dict[str, dict[str, Any]],
        actor: Actor,
        touched: set[str],
        notes: list[str],
    ) -> None:
        section, target = self._find(op, sections)
        key = getattr(target, ENTITY_SECTIONS[section][1])
        path = _ALIASES.get(op.path or "", op.path or "")
        if op.op in ("lock", "unlock"):
            locks = lock_op_update(target.meta, op.op, path, actor)
            if locks is None:
                raise LockConflict(AGENT_LOCK_REFUSAL, {"entity_id": key})
            meta = target.meta.model_copy(update=locks)
            sections[section][key] = target.model_copy(update={"meta": meta})
            if section == "lines":
                touched.add(target.owner_id)
            return
        if op.op != "set":
            raise ValueError(f"Thao tác {op.op} không hỗ trợ cho sizing (chỉ set/lock/unlock)")
        allowed = {
            "lines": LINE_PATHS,
            "panel_selections": PANEL_PATHS,
            "containment_sizings": CONTAINMENT_PATHS,
        }[section]
        if path not in allowed:
            raise ValueError(f"{op.entity_type} chỉ sửa được: {', '.join(allowed)} (§12.6)")
        if not isinstance(op.value, str) or not op.value:
            raise ValueError("value phải là catalog_id (chuỗi)")
        if actor == "agent" and engineer_locked(target.meta, path):
            raise LockConflict(
                f"Trường {path} của {op.entity_type} {key} đã được kỹ sư khóa",
                {"entity_id": key, "path": path},
            )
        if section == "lines":
            updated = self._set_line(target, path, op.value)
            touched.add(target.owner_id)
        elif section == "panel_selections":
            self._catalog_item(op.value, ("cabinet",))
            updated = target.model_copy(update={"cabinet_catalog_id": op.value})
        else:
            category = "conduit" if target.kind == "conduit" else "tray"
            self._catalog_item(op.value, (category,))
            updated = target.model_copy(update={"catalog_id": op.value})
        meta = updated.meta.model_copy(update=lock_update(target.meta, [path], actor))
        sections[section][key] = updated.model_copy(update={"meta": meta})
        notes.append(f"{op.entity_type} {key}: {path} = {op.value} (đã khóa trường)")

    def _catalog_item(self, catalog_id: str, categories: Sequence[str]) -> Any:
        item = next((i for i in self.ws.playbook.catalog if i.catalog_id == catalog_id), None)
        if item is None or item.category not in categories:
            raise ValueError(
                f"catalog_id {catalog_id} không có trong catalog loại {', '.join(categories)}"
            )
        return item

    def _set_line(self, line: LineSizing, path: str, catalog_id: str) -> LineSizing:
        if path == "cable.catalog_id":
            item = self._catalog_item(catalog_id, ("cable",))
            spec = cable_spec_for(self.ws, item, line.phases)
            if spec is None:
                raise ValueError(f"Cáp {catalog_id} thiếu số liệu catalog (R20, đường kính, k…)")
            if spec.insulation != line.installation.insulation:
                raise ValueError(
                    f"Cáp {catalog_id} cách điện {spec.insulation} khác điều kiện lắp đặt "
                    f"({line.installation.insulation})"
                )
            return line.model_copy(update={"cable": spec})
        owner = next((o for o in line_owners(self.ws) if o.owner_id == line.owner_id), None)
        if owner is None:
            raise ValueError(f"Tuyến {line.owner_id} không có trong phương án tủ đã duyệt")
        candidates = protection_candidates(
            self.ws.playbook.catalog, owner.kinds, len(owner.phases), owner.rule
        )
        found = next((c for c in candidates if c[2] == catalog_id), None)
        if found is None:
            raise ValueError(
                f"Thiết bị {catalog_id} không hợp lệ cho {line.owner_id} (loại "
                f"{'/'.join(owner.kinds)}, số cực, đường cong)"
            )
        spec = protection_spec(found[3], found[4], line.owner_type, line.owner_id)
        return line.model_copy(update={"protection": spec})


def sizing_draft_page(
    latest: Mapping[str, Any] | None,
    section: str | None = None,
    offset: int = 0,
    limit: int = 50,
    entity_ids: list[str] | None = None,
) -> ToolResult[GetDraftOutput]:
    """Trang của draft sizing ``latest`` (dùng cho ``sizing_get_draft`` và tool của host, M06)."""
    name = section or "lines"
    if name not in SIZING_DRAFT_SECTIONS:
        raise ValueError(f"section hợp lệ: {', '.join(SIZING_DRAFT_SECTIONS)}")
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("offset ≥ 0; limit 1..200")
    payload = SizingDraftService.payload_of(latest)
    rows: list[dict[str, Any]] = (
        [e.model_dump(mode="json") for e in getattr(payload, name)] if payload else []
    )
    if entity_ids is not None:
        wanted = set(entity_ids)
        keys = ("owner_id", "sizing_id", "rcd_group_id", "panel_id", "containment_id")
        rows = [
            r for r in rows if any(r.get(k) in wanted for k in keys) or r.get("entity_id") in wanted
        ]
    validation = ValidationReport.model_validate(latest["validation"]) if latest else None
    severities: dict[str, int] = {}
    for issue in validation.issues if validation else []:
        severities[issue.severity] = severities.get(issue.severity, 0) + 1
    summary: dict[str, JsonValue] = {
        s: len(getattr(payload, s)) if payload else 0 for s in SIZING_DRAFT_SECTIONS
    }
    lines = payload.lines if payload else []
    summary["du_total_max_pct"] = (
        round(max(line.voltage_drop.du_total_pct for line in lines), 3) if lines else None
    )
    summary["iterations_max"] = max((line.iterations for line in lines), default=0)
    summary["issues"] = dict(sorted(severities.items()))
    page = rows[offset : offset + limit]
    return ToolResult[GetDraftOutput](
        status="ok",
        data=GetDraftOutput(
            plan_id=str(latest["plan_id"]) if latest else None,
            version=int(latest["version"]) if latest else None,
            review_status=latest["review_status"] if latest else None,
            summary=summary,
            items=page,
            validation=validation,
        ),
        page=Page(
            offset=offset,
            limit=limit,
            total=len(rows),
            next_offset=offset + limit if offset + limit < len(rows) else None,
        ),
    )
