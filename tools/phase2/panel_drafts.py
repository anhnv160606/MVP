"""Draft Phase 2 trên ``design_revisions`` (docs/architecture.md §8.3, §8.4, §11.4).

``PanelDraftService`` bind một lượt chạy (project, ``PanelDesignContext`` đã ghim, ``RevisionStore``,
nguồn hình học tầng của working model) và cung cấp tool agent ``panel_validate``,
``panel_save_draft``, ``panel_get_draft``, ``panel_modify_draft``; kỹ sư sửa qua
``modify(..., actor="engineer")`` (API).

- ``panel_save_draft``: thay toàn bộ payload; backend chạy lại ``panel_calc_currents`` (bước 2.5),
  ``panel_validate``, gán ``meta``, lưu. SLD (``panel_render_sld``, F016) chỉ gọi khi có renderer.
- ``place_main_panel``: kỹ sư đặt/dời tủ tổng (M20). ``save_built``: lưu phương án engine dựng.
- ``modify``: áp thao tác §8.3 tuần tự, rồi tính lại 2.5–2.7 **chỉ cho tủ bị ảnh hưởng** (tủ có mạch
  /tủ/feeder thay đổi, cộng các tủ cấp trên khi cân pha); trường khóa không bị ghi đè.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, JsonValue

from contracts.common import (
    ArtifactRef,
    DraftOperation,
    EntityChange,
    EntityMeta,
    ErrorCode,
    GetDraftOutput,
    Issue,
    MissingData,
    ModifyDraftOutput,
    Page,
    RevisionDiff,
    SaveDraftOutput,
    Severity,
    Stage,
    ToolResult,
    ValidationReport,
    canonical_hash,
)
from contracts.panels import (
    PANEL_DRAFT_SECTIONS,
    BalancePhasesInput,
    Circuit,
    Feeder,
    GroupRcdInput,
    MainPanelCheck,
    Panel,
    PanelDesignContext,
    PanelLocation,
    PanelPlanPayload,
    RcdGroup,
)
from database.errors import VersionConflict
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from engines.circuits.common import PlaybookBlocked, rule_meta, stable_id
from engines.circuits.currents import circuit_currents, feeder_loads
from engines.circuits.phase_balance import balance_phases
from engines.circuits.rcd_groups import group_rcd
from engines.load.summary import dedupe_missing
from engines.location.panel_location import StoreyGeometry
from engines.panels.plan import BuiltPlan, main_only_plan
from engines.panels.pool import main_panel
from engines.reconcile.fingerprint import plan_fingerprints
from engines.reconcile.merge import PanelReconcile
from engines.topology.suggest import topology_id
from engines.validation.panels import (
    CHECKED_RULES,
    ENTITY_SECTIONS,
    has_errors,
    lock_conflicts,
    validate_panel_plan,
)
from tools.phase1.placement_drafts import LockConflict

log = logging.getLogger(__name__)

Actor = Literal["agent", "engineer", "system"]
SCHEMA_VERSION = 3
_MODELS: dict[str, type[BaseModel]] = {
    "panel": Panel,
    "feeder": Feeder,
    "circuit": Circuit,
    "rcd_group": RcdGroup,
}
_SECTION_OF = {entity_type: section for section, (entity_type, _) in ENTITY_SECTIONS.items()}
_ID_FIELD = {entity_type: id_field for entity_type, id_field in ENTITY_SECTIONS.values()}
_TEMP_LOCK = "phases"


def _overlaps(locked: str, path: str) -> bool:
    return locked == path or locked.startswith(path + ".") or path.startswith(locked + ".")


def _comparable(entity: BaseModel) -> dict[str, Any]:
    return entity.model_dump(mode="json", exclude={"meta"})


def _compact_item(item: dict[str, Any], *, keep_devices: bool) -> dict[str, Any]:
    """Bỏ ``meta`` (giữ ``locked_fields`` khi có) và rút ``device_ids`` thành số lượng (F043)."""
    out = {k: v for k, v in item.items() if k != "meta"}
    locked = (item.get("meta") or {}).get("locked_fields") or []
    if locked:
        out["locked_fields"] = locked
    if not keep_devices and isinstance(out.get("device_ids"), list):
        out["device_count"] = len(out.pop("device_ids"))
    return out


def _origin(actor: Actor) -> Literal["agent", "engineer", "rule"]:
    return "rule" if actor == "system" else actor


NOT_RUN = Issue(
    code=ErrorCode.PANEL_PLAN_INVALID,
    severity=Severity.ERROR,
    message="Mới đặt tủ tổng, chưa phân mạch. Bấm Chạy để engine dựng phương án",
    data={"check": "not_run"},
)


def plan_state_issues(payload: PanelPlanPayload) -> list[Issue]:
    """Ghi chú còn hiệu lực của engine, và lỗi "bản nháp đã cũ" khi tủ tổng bị dời sau lượt chạy."""
    issues: list[Issue] = []
    panels = {p.panel_id: p for p in payload.panels}
    main = next((p for p in payload.panels if p.role == "main"), None)
    basis = payload.basis
    if basis is not None and main is not None and main.location is not None:
        if not _same_place(main, basis.main_storey_id, basis.main_location):
            issues.append(
                Issue(
                    code=ErrorCode.STALE_SOURCE,
                    severity=Severity.ERROR,
                    message="Tủ tổng đã được dời sau lượt chạy gần nhất: bản nháp đã cũ, cần chạy lại",
                    entity_type="panel",
                    entity_id=main.panel_id,
                    data={"check": "main_panel_moved"},
                )
            )
    unassigned = set(payload.unassigned_device_ids)
    for note in payload.engine_notes:
        panel = panels.get(note.entity_id or "")
        if note.entity_type == "device" and note.severity == Severity.ERROR:
            if note.entity_id not in unassigned:
                continue  # kỹ sư đã tự gán mạch
        elif note.entity_type == "panel":
            if panel is None or (
                note.code == ErrorCode.PANEL_LOCATION_INVALID and panel.location is not None
            ):
                continue  # kỹ sư đã đặt tay hoặc xóa tủ
        issues.append(
            Issue(
                code=note.code,
                severity=note.severity,
                message=note.message,
                entity_type=note.entity_type,
                entity_id=note.entity_id,
                data={"source": "engine"},
            )
        )
    return issues


def _same_place(panel: Panel, storey_id: str, location: PanelLocation) -> bool:
    now = panel.location
    return (
        now is not None
        and panel.storey_id == storey_id
        and (now.host_id, now.mounting) == (location.host_id, location.mounting)
        and now.position_m == location.position_m
    )


def panel_draft_page(
    latest: dict[str, Any] | None,
    section: str | None = None,
    offset: int = 0,
    limit: int = 50,
    entity_ids: list[str] | None = None,
    compact: bool = True,
) -> ToolResult[GetDraftOutput]:
    """Trang của revision ``panels`` (``latest``; ``None`` = chưa có nháp). Không đọc IFC: dùng cho
    ``panel_get_draft`` của service và của host qua MCP (M05)."""
    name = section or "circuits"
    if name not in PANEL_DRAFT_SECTIONS:
        raise ValueError(f"section hợp lệ: {', '.join(PANEL_DRAFT_SECTIONS)}")
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("offset ≥ 0; limit 1..200")
    payload = PanelDraftService.payload_of(latest)  # schema cũ → coi như chưa có phương án
    rows: list[dict[str, Any]] = (
        [e.model_dump(mode="json") for e in getattr(payload, name)] if payload else []
    )
    if entity_ids is not None:
        wanted = set(entity_ids)
        key = ENTITY_SECTIONS[name][1] if name in ENTITY_SECTIONS else "panel_id"
        rows = [r for r in rows if r.get(key) in wanted]
    validation = ValidationReport.model_validate(latest["validation"]) if latest else None
    severities: dict[str, int] = {}
    for issue in validation.issues if validation else []:
        severities[issue.severity] = severities.get(issue.severity, 0) + 1
    summary: dict[str, JsonValue] = {
        s: len(getattr(payload, s)) if payload else 0 for s in PANEL_DRAFT_SECTIONS
    }
    summary["unassigned_devices"] = len(payload.unassigned_device_ids) if payload else 0
    summary["issues"] = dict(sorted(severities.items()))
    if payload and payload.basis:
        summary["panel_tree_mode"] = payload.basis.tree_mode
        summary["rationale"] = list(payload.rationale)
        summary["engine_notes"] = [n.message for n in payload.engine_notes]
    page = rows[offset : offset + limit]
    if compact:
        page = [_compact_item(r, keep_devices=entity_ids is not None) for r in page]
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


NO_AGENT_PANEL_TREE = "NO_AGENT_PANEL_TREE"
# Host chỉ được đổi tên tủ; cây tủ, vị trí tủ và feeder là việc của engine và kỹ sư (M05).
AGENT_PANEL_PATHS = frozenset({"name"})


def agent_panel_refusal(op: DraftOperation) -> str | None:
    """Lời từ chối nếu host AI (``actor="agent"``) không được làm thao tác này, ngược lại ``None``.

    Host không chọn cây tủ, không đặt tủ (docs/mcp-architecture.md §4): không thêm/xóa/chuyển tủ hay
    feeder, không sửa feeder, chỉ đổi ``name`` của tủ; không khóa/mở khóa (quyền kỹ sư).
    """
    if op.op in ("lock", "unlock"):
        return f"{NO_AGENT_PANEL_TREE}: khóa/mở khóa trường là quyền kỹ sư trên Workbench."
    if op.entity_type == "feeder":
        return (
            f"{NO_AGENT_PANEL_TREE}: cây tủ (feeder) do engine dựng theo kiểu tủ kỹ sư chọn; "
            "mời kỹ sư đổi kiểu tủ và chạy lại trên Workbench."
        )
    if op.entity_type == "panel" and not (op.op == "set" and op.path in AGENT_PANEL_PATHS):
        return (
            f"{NO_AGENT_PANEL_TREE}: host chỉ đổi tên tủ. Thêm, bỏ, dời tủ hay đổi vai trò tủ là "
            "việc của kỹ sư trên Workbench (tủ tổng không bao giờ bị dời)."
        )
    return None


class PanelDraftService:
    def __init__(
        self,
        project_id: str,
        *,
        context: PanelDesignContext,
        revisions: RevisionStore,
        storey_geometry: Callable[[str], StoreyGeometry] | None = None,
        render_sld: Callable[[str, int], list[ArtifactRef]] | None = None,
    ):
        self.project_id = project_id
        self.context = context
        self.revisions = revisions
        self._storey_geometry = storey_geometry
        self._render_sld = render_sld
        self._geometries: dict[str, StoreyGeometry] = {}

    # --- kiểm tra ------------------------------------------------------------------------

    def geometries(self, payload: PanelPlanPayload) -> dict[str, StoreyGeometry] | None:
        if self._storey_geometry is None:
            return None
        result = {}
        for storey_id in sorted({p.storey_id for p in payload.panels}):
            geometry = self.storey(storey_id)
            if geometry is not None:  # tủ cùng tầng là vật cản của nhau (M20)
                here = [p for p in payload.panels if p.storey_id == storey_id]
                result[storey_id] = replace(geometry, panels=here)
        return result

    def storey(self, storey_id: str) -> StoreyGeometry | None:
        """Hình học một tầng của working model (cache theo lượt chạy); None khi không có nguồn."""
        if self._storey_geometry is None:
            return None
        if storey_id not in self._geometries:
            self._geometries[storey_id] = self._storey_geometry(storey_id)
        return self._geometries[storey_id]

    def validation(
        self,
        payload: PanelPlanPayload,
        previous: PanelPlanPayload | None,
        extra: Sequence[Issue] = (),
    ) -> ValidationReport:
        if payload.basis is None and not payload.circuits:
            issues = [NOT_RUN]  # mới đặt tủ tổng: chưa có gì khác để kiểm
        else:
            issues = validate_panel_plan(payload, self.context, self.geometries(payload), previous)
        return self._report(payload, [*issues, *plan_state_issues(payload), *extra])

    @staticmethod
    def _report(payload: PanelPlanPayload, issues: list[Issue]) -> ValidationReport:
        return ValidationReport(
            valid=not has_errors(issues),
            validated_payload_hash=canonical_hash(payload),
            issues=issues,
            checked_rules=CHECKED_RULES,
        )

    # --- tính lại -------------------------------------------------------------------------

    def unassigned(self, circuits: Sequence[Circuit]) -> list[str]:
        assigned = {i for c in circuits for i in c.device_ids}
        return sorted(
            d.device_id
            for d in self.context.devices
            if d.requires_supply and d.device_id not in assigned
        )

    def recalc_currents(
        self, payload: PanelPlanPayload, panel_ids: set[str] | None = None
    ) -> tuple[PanelPlanPayload, list[MissingData]]:
        """Bước 2.5 (``panel_calc_currents``) cho mạch của ``panel_ids`` (None = mọi tủ) + feeder."""
        missing: list[MissingData] = []
        circuits: list[Circuit] = []
        for circuit in payload.circuits:
            if panel_ids is None or circuit.panel_id in panel_ids:
                circuit, lack = circuit_currents(self.context, circuit)
                missing += lack
            circuits.append(circuit)
        update: dict[str, Any] = {
            "circuits": circuits,
            "unassigned_device_ids": self.unassigned(circuits),
        }
        try:
            feeders, phase_loads, lack = feeder_loads(
                self.context, payload.panels, payload.feeders, circuits
            )
        except (ValueError, KeyError):
            log.info("panel draft: cây tủ sai, bỏ qua tính feeder", extra={"stage": "panels"})
        else:
            missing += lack
            update |= {"feeders": feeders, "phase_loads": phase_loads}
        return payload.model_copy(update=update), dedupe_missing(missing)

    def _rebalance(self, payload: PanelPlanPayload, affected: set[str]) -> PanelPlanPayload:
        """Bước 2.6 cho tủ bị ảnh hưởng + tủ cấp trên; mạch/feeder khác được khóa tạm ``phases``."""
        parent = {
            f.downstream_panel_id: f.upstream_panel_id
            for f in payload.feeders
            if f.upstream_panel_id is not None
        }
        scope = set(affected)
        for panel_id in affected:
            seen: set[str] = set()
            current = parent.get(panel_id)
            while current is not None and current not in seen:
                seen.add(current)
                scope.add(current)
                current = parent.get(current)

        def frozen(meta: EntityMeta) -> EntityMeta:
            return meta.model_copy(
                update={"locked_fields": sorted({*meta.locked_fields, _TEMP_LOCK})}
            )

        circuits = [
            c if c.panel_id in scope else c.model_copy(update={"meta": frozen(c.meta)})
            for c in payload.circuits
        ]
        feeders = [
            f if f.upstream_panel_id in scope else f.model_copy(update={"meta": frozen(f.meta)})
            for f in payload.feeders
        ]
        try:
            output, _, _ = balance_phases(
                self.context,
                BalancePhasesInput(circuits=circuits, panels=payload.panels, feeders=feeders),
            )
        except (ValueError, KeyError):
            return payload
        old_c = {c.circuit_id: c.meta for c in payload.circuits}
        old_f = {f.feeder_id: f.meta for f in payload.feeders}
        return payload.model_copy(
            update={
                "circuits": [
                    c.model_copy(update={"meta": old_c[c.circuit_id]}) for c in output.circuits
                ],
                "feeders": [
                    f.model_copy(update={"meta": old_f[f.feeder_id]}) for f in output.feeders
                ],
                "phase_loads": output.phase_loads,
            }
        )

    def _regroup_rcd(
        self, payload: PanelPlanPayload, affected: set[str]
    ) -> tuple[PanelPlanPayload, list[str]]:
        """Bước 2.7 cho tủ bị ảnh hưởng; nhóm có trường khóa và mạch khóa ``rcd_group_id`` giữ nguyên."""
        kept = [
            g
            for g in payload.rcd_groups
            if g.panel_id not in affected
            or g.meta.locked_fields
            or any(
                "rcd_group_id" in c.meta.locked_fields
                for c in payload.circuits
                if c.circuit_id in g.circuit_ids
            )
        ]
        kept_circuits = {i for g in kept for i in g.circuit_ids}
        pending = [
            c.model_copy(update={"rcd_group_id": None})
            for c in payload.circuits
            if c.panel_id in affected and c.circuit_id not in kept_circuits
        ]
        panels = [p for p in payload.panels if p.panel_id in affected]
        try:
            output, notes = group_rcd(self.context, GroupRcdInput(circuits=pending, panels=panels))
        except (PlaybookBlocked, ValueError) as error:
            return payload, [f"Không gom lại nhóm RCD cho tủ bị ảnh hưởng: {error}"]
        new_ids = {g.rcd_group_id for g in kept}
        fresh = _unique_rcd_names(
            kept, [g for g in output.rcd_groups if g.rcd_group_id not in new_ids]
        )
        group_of = {c.circuit_id: c.rcd_group_id for c in output.circuits}
        circuits = [
            c.model_copy(update={"rcd_group_id": group_of[c.circuit_id]})
            if c.circuit_id in group_of
            else c
            for c in payload.circuits
        ]
        return payload.model_copy(update={"rcd_groups": kept + fresh, "circuits": circuits}), notes

    # --- meta, diff, lưu -------------------------------------------------------------------

    def stamp(
        self,
        payload: PanelPlanPayload,
        previous: PanelPlanPayload | None,
        version: int,
        actor: Actor,
    ) -> PanelPlanPayload:
        """Giữ ``meta`` của thực thể không đổi; thực thể đổi/mới nhận ``updated_in_version``.

        Agent không gỡ được khóa: ``locked_fields`` luôn lấy từ bản trước.
        """
        update: dict[str, Any] = {}
        # §5.3: fingerprint = hash đầu vào phụ thuộc (không phải hash của chính thực thể).
        fingerprints = plan_fingerprints(
            payload, self.context.devices, self.context.source_refs.model_revision
        )
        for section, (_, id_field) in ENTITY_SECTIONS.items():
            old = {getattr(e, id_field): e for e in getattr(previous, section)} if previous else {}
            items = []
            for entity in getattr(payload, section):
                before = old.get(getattr(entity, id_field))
                meta: EntityMeta = entity.meta
                fingerprint = fingerprints[(section, str(getattr(entity, id_field)))]
                if before is not None and _comparable(before) == _comparable(entity):
                    keep: dict[str, Any] = {"inputs_fingerprint": fingerprint}
                    if actor == "engineer":
                        keep["locked_fields"] = meta.locked_fields
                    meta = before.meta.model_copy(update=keep)
                else:
                    locked = (
                        meta.locked_fields
                        if actor == "engineer"
                        else (before.meta.locked_fields if before is not None else [])
                    )
                    # M20: kỹ sư sửa một mạch thì mạch khác đổi pha theo vẫn là của engine; thực thể
                    # kỹ sư chạm vào đã được ``_apply`` đặt origin="engineer".
                    origin = _origin(actor) if actor == "agent" else meta.origin
                    meta = meta.model_copy(
                        update={
                            "origin": origin,
                            "locked_fields": list(locked),
                            "inputs_fingerprint": fingerprint,
                            "updated_in_version": version,
                        }
                    )
                items.append(entity.model_copy(update={"meta": meta}))
            update[section] = sorted(items, key=lambda e: str(getattr(e, id_field)))
        return payload.model_copy(update=update)

    @staticmethod
    def diff(
        previous: PanelPlanPayload | None, current: PanelPlanPayload, base: int | None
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

    def latest(self) -> dict[str, Any] | None:
        return self.revisions.latest(self.project_id, Stage.PANELS)

    @staticmethod
    def payload_of(row: Mapping[str, Any] | None) -> PanelPlanPayload | None:
        if not row or row.get("schema_version") != SCHEMA_VERSION:
            return None
        return PanelPlanPayload.model_validate(row["payload"])

    def _save(
        self,
        payload: PanelPlanPayload,
        previous: PanelPlanPayload | None,
        latest: Mapping[str, Any] | None,
        request_id: str,
        actor: Actor,
        *,
        extra_issues: Sequence[Issue] = (),
        removed_reasons: Mapping[tuple[str, str], str] | None = None,
        validation: ValidationReport | None = None,
    ) -> SaveDraftOutput:
        base = int(latest["version"]) if latest else None
        validation = validation or self.validation(payload, previous, extra_issues)
        diff = self.diff(previous, payload, base)
        if removed_reasons:
            entity_section = {entity_type: s for s, (entity_type, _) in ENTITY_SECTIONS.items()}
            diff = diff.model_copy(
                update={
                    "changes": [
                        c.model_copy(
                            update={
                                "reason": removed_reasons.get(
                                    (entity_section.get(c.entity_type, ""), c.entity_id)
                                )
                            }
                        )
                        if c.change == "removed"
                        else c
                        for c in diff.changes
                    ]
                }
            )
        row = revision_to_row(
            request_id=request_id,
            payload=payload,
            schema_version=SCHEMA_VERSION,
            source_refs=self.context.source_refs,
            validation=validation,
            diff=diff,
            created_by=actor,
        )
        saved = self.revisions.save(self.project_id, Stage.PANELS, row, base)["row"]
        plan_id, version = str(saved["plan_id"]), int(saved["version"])
        log.info(
            "panel draft saved",
            extra={
                "project_id": self.project_id,
                "stage": "panels",
                "version": version,
                "circuits": len(payload.circuits),
            },
        )
        artifacts: list[ArtifactRef] = []
        if self._render_sld is not None and payload.circuits:
            try:  # §8.4 (5): artifact lỗi không làm mất revision
                artifacts = self._render_sld(plan_id, version)
            except Exception:  # noqa: BLE001
                log.exception("panel_render_sld failed", extra={"stage": "panels"})
                artifacts = [
                    ArtifactRef(
                        artifact_id=f"sld:{plan_id}:{version}",
                        kind="sld_preliminary",
                        status="failed",
                    )
                ]
        return SaveDraftOutput(
            plan_id=plan_id,
            version=version,
            payload_hash=saved["payload_hash"],
            validation=validation,
            diff=diff,
            artifacts=artifacts,
        )

    # --- M20: tủ tổng do kỹ sư đặt, phương án do engine dựng --------------------------------

    def place_main_panel(
        self, check: MainPanelCheck, expected_version: int | None
    ) -> tuple[SaveDraftOutput, bool]:
        """Lưu vị trí tủ tổng kỹ sư vừa chọn (khóa ``location``, ``storey_id``). Trả (kết quả, đã từng
        chạy engine với vị trí khác). Vị trí không vừa vẫn được giữ và báo lỗi kèm số cm còn thiếu."""
        latest = self.latest()
        if (int(latest["version"]) if latest else None) != expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi đặt tủ tổng",
                {"current_version": latest["version"] if latest else None},
            )
        version = (expected_version or 0) + 1
        previous = self.payload_of(latest)
        old = next((p for p in previous.panels if p.role == "main"), None) if previous else None
        phases = ["L1", "L2", "L3"] if self.context.supply.phases == 3 else ["L1"]
        panel = old or Panel(
            panel_id=topology_id(self.project_id, "panel", "main"),
            name="TĐT",
            role="main",
            storey_id=check.storey_id,
            served_storey_ids=[],
            phases=phases,
            envelope_m=check.envelope_m,
            location=None,
            meta=rule_meta(self.context, "panel", "main", []),
        )
        # Đã chạy rồi thì giữ cỡ ước tính theo số mạch thật.
        envelope = old.envelope_m if old and previous and previous.basis else check.envelope_m
        locked = {f for f in panel.meta.locked_fields if f.split(".")[0] != "location"}
        panel = panel.model_copy(
            update={
                "storey_id": check.storey_id,
                "envelope_m": envelope,
                "location": check.location,
                "meta": panel.meta.model_copy(
                    update={
                        "origin": "engineer",
                        "locked_fields": sorted({*locked, "location", "storey_id"}),
                        "updated_in_version": version,
                    }
                ),
            }
        )
        payload = main_only_plan(self.context, panel, previous if old else None)
        payload = self.stamp(payload, previous, version, "engineer")
        moved = any(i.data.get("check") == "main_panel_moved" for i in plan_state_issues(payload))

        # Phần khác của phương án không đổi nên giữ kết quả kiểm tra cũ, không dựng lại hình cả tầng.
        kept: list[Issue] = []
        if latest is not None and payload.circuits:
            before = ValidationReport.model_validate(latest["validation"])
            state = {"main_panel_moved", "not_run"}
            kept = [
                i
                for i in before.issues
                if i.data.get("source") != "engine"
                and i.data.get("check") not in state
                and not (
                    i.entity_id == panel.panel_id and i.code == ErrorCode.PANEL_LOCATION_INVALID
                )
            ]
        else:
            kept = [NOT_RUN]
        if check.problem is not None:
            kept.append(
                Issue(
                    code=ErrorCode.PANEL_LOCATION_INVALID,
                    severity=Severity.ERROR,
                    message=f"Vị trí tủ {panel.name} không hợp lệ: {check.problem.message}",
                    entity_type="panel",
                    entity_id=panel.panel_id,
                    data={
                        "check": check.problem.reason,
                        "shortfall_m": check.problem.shortfall_m,
                    },
                )
            )
        report = self._report(payload, [*kept, *plan_state_issues(payload)])
        body = {"base": expected_version, "storey": check.storey_id, "location": check.location}
        # Tiền tố ``modify:`` để Hoàn tác/Làm lại coi đây là một lần kỹ sư sửa (§8.3.2).
        request_id = f"modify:main-panel:{canonical_hash(body)[:32]}"
        saved = self._save(payload, previous, latest, request_id, "engineer", validation=report)
        return saved, moved

    def main_panel(self) -> Panel | None:
        return main_panel(self.payload_of(self.latest()))

    def save_built(self, built: BuiltPlan, request_id: str) -> SaveDraftOutput:
        """Lưu phương án ``build_panel_plan`` dựng (``created_by="system"``, ``origin="rule"``), kể cả
        khi còn lỗi để kỹ sư xử lý. Khóa được so với ``built.baseline``."""
        latest = self.latest()
        previous = self.payload_of(latest)
        version = int(latest["version"]) + 1 if latest else 1
        stamped = self.stamp(built.payload, previous, version, "system")
        report = self.validation(stamped, built.baseline)
        return self._save(stamped, previous, latest, request_id, "system", validation=report)

    def save_reconciled(
        self, result: PanelReconcile, previous: PanelPlanPayload, request_id: str
    ) -> SaveDraftOutput:
        """§5.4 bước 7: lưu draft đối soát (``created_by="system"``, ``origin="reconcile"``).

        Tính lại dòng, cân pha và nhóm RCD **chỉ cho tủ bị ảnh hưởng**; issue ``LOCK_CONFLICT`` của
        đối soát được gộp vào validation nên draft không duyệt được tới khi kỹ sư xử lý.
        """
        latest = self.latest()
        version = int(latest["version"]) + 1 if latest else 1
        payload = result.payload
        affected = result.affected_panel_ids
        if affected:
            # Thực thể "unchanged" được ghim tạm (pha của mạch, nhóm RCD) để cân pha / gom RCD
            # của tủ bị ảnh hưởng không đổi chúng; meta gốc khôi phục ngay sau đó.
            keep = {
                (e.entity_type, e.entity_id)
                for e in result.report.entities
                if e.status == "unchanged"
            }
            metas = {
                **{("circuit", c.circuit_id): c.meta for c in payload.circuits},
                **{("rcd_group", g.rcd_group_id): g.meta for g in payload.rcd_groups},
            }

            def pin(entity: Any, key: tuple[str, str]) -> Any:
                if key not in keep:
                    return entity
                locked = sorted({*entity.meta.locked_fields, _TEMP_LOCK})
                return entity.model_copy(
                    update={"meta": entity.meta.model_copy(update={"locked_fields": locked})}
                )

            payload = payload.model_copy(
                update={
                    "circuits": [pin(c, ("circuit", c.circuit_id)) for c in payload.circuits],
                    "rcd_groups": [
                        pin(g, ("rcd_group", g.rcd_group_id)) for g in payload.rcd_groups
                    ],
                }
            )
            payload, _ = self.recalc_currents(payload, affected)
            payload = self._rebalance(payload, affected)
            payload, _ = self._regroup_rcd(payload, affected)

            def restore(entity: Any, key: tuple[str, str]) -> Any:
                meta = metas.get(key)
                return entity if meta is None else entity.model_copy(update={"meta": meta})

            payload = payload.model_copy(
                update={
                    "circuits": [restore(c, ("circuit", c.circuit_id)) for c in payload.circuits],
                    "rcd_groups": [
                        restore(g, ("rcd_group", g.rcd_group_id)) for g in payload.rcd_groups
                    ],
                }
            )
        payload, _ = self.recalc_currents(payload, set())
        stamped = self.stamp(payload, previous, version, "system")
        return self._save(
            stamped,
            previous,
            latest,
            request_id,
            "system",
            extra_issues=result.report.issues,
            removed_reasons=result.removed_reasons,
        )

    # --- tool agent ---------------------------------------------------------------------------

    def panel_validate(self, payload: dict[str, JsonValue]) -> ToolResult[ValidationReport]:
        """Check a complete PanelPlanPayload without saving: one main panel and a connected feeder tree, every device needing supply in exactly one circuit, circuit limits/mixing per quy_tac_phan_mach (CIRCUIT_OVERLOADED), phases vs panel/supply and PHASE_UNBALANCED, mandatory RCD groups, Ib computed and total demand ≤ supply, every panel located without collision, no change to engineer-locked fields (LOCK_CONFLICT)."""
        parsed = PanelPlanPayload.model_validate(payload)
        report = self.validation(parsed, self.payload_of(self.latest()))
        return ToolResult[ValidationReport](
            status="ok",
            data=report,
            issues=[i for i in report.issues if i.severity != Severity.INFO],
        )

    def panel_save_draft(
        self, payload: dict[str, JsonValue], request_id: str
    ) -> ToolResult[SaveDraftOutput]:
        """Save the COMPLETE panel plan (panels, feeders, circuits, rcd_groups) as the next pending-review revision. Backend recomputes Ptt/Ib of circuits and feeders, re-validates and stamps meta; entities missing from the previous draft are removed. Engineer-locked fields cannot be changed or removed (LOCK_CONFLICT). request_id makes the save idempotent."""
        parsed = PanelPlanPayload.model_validate(payload)
        result, missing = self.save_payload(parsed, request_id)
        return ToolResult[SaveDraftOutput](
            status="ok", data=result, issues=result.validation.issues, missing_data=missing
        )

    def save_payload(
        self, parsed: PanelPlanPayload, request_id: str
    ) -> tuple[SaveDraftOutput, list[MissingData]]:
        """Lưu payload đầy đủ do Agent dựng (``panel_save_draft``, chỉ còn cho test):
        LOCK_CONFLICT với bản trước, tính lại dòng, gán meta, kiểm tra, lưu (idempotent)."""
        latest = self.latest()
        previous = self.payload_of(latest)
        version = int(latest["version"]) + 1 if latest else 1
        if previous is not None:
            conflicts = lock_conflicts(previous, parsed)
            if conflicts:
                raise LockConflict(
                    conflicts[0].message,
                    {"conflicts": [c.model_dump(mode="json") for c in conflicts]},
                )
        recalculated, missing = self.recalc_currents(parsed)
        stamped = self.stamp(recalculated, previous, version, "agent")
        result = self._save(stamped, previous, latest, f"panels:{request_id}", "agent")
        return result, missing

    def panel_get_draft(
        self,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
        compact: bool = True,
    ) -> ToolResult[GetDraftOutput]:
        """Page the current panel draft. section ∈ panels, feeders, circuits, rcd_groups, phase_loads (default circuits); summary gives counts per section, issues per severity, and the engine's rationale and notes. Items carry stable ids. compact=true (default) drops meta (engineer locks stay as locked_fields) and, unless entity_ids is given, replaces circuit device_ids by device_count; pass entity_ids to read full device_ids of a few circuits."""
        return panel_draft_page(self.latest(), section, offset, limit, entity_ids, compact)

    def panel_modify_draft(
        self, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[ModifyDraftOutput]:
        """Apply operations to the current panel draft as a NEW revision: set (entity_type panel|feeder|circuit|rcd_group, path = field such as name, phases, device_ids, location.position_m), add (value = full entity object), remove, move_to (device → path "circuit_id", value = target circuit_id; circuit → path "panel_id", value = target panel_id). Backend recomputes currents, phases and RCD groups only for affected panels; engineer-locked fields cannot be changed (LOCK_CONFLICT); wrong expected_version → VERSION_CONFLICT."""
        result, notes = self.modify(expected_version, operations, "agent")
        return ToolResult[ModifyDraftOutput](
            status="ok", data=result, issues=result.validation.issues, assumptions=notes
        )

    # --- sửa draft (agent + kỹ sư) --------------------------------------------------------------

    def modify(
        self,
        expected_version: int,
        operations: Sequence[DraftOperation | Mapping[str, Any]],
        actor: Actor,
    ) -> tuple[ModifyDraftOutput, list[str]]:
        ops = [DraftOperation.model_validate(op) for op in operations]
        if not ops:
            raise ValueError("Cần ít nhất một thao tác")
        latest = self.latest()
        previous = self.payload_of(latest)
        if latest is None or previous is None or int(latest["version"]) != expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi sửa",
                {"current_version": latest["version"] if latest else None},
            )
        version = expected_version + 1
        data: dict[str, dict[str, dict[str, Any]]] = {
            section: {
                str(e[id_field]): e
                for e in (x.model_dump(mode="json") for x in getattr(previous, section))
            }
            for section, (_, id_field) in ENTITY_SECTIONS.items()
        }
        before_groups = {k: list(v["circuit_ids"]) for k, v in data["rcd_groups"].items()}
        for op in ops:
            self._apply(op, data, actor, version)
        pinned = _sync_rcd_membership(ops, data, before_groups)

        payload = PanelPlanPayload.model_validate(
            previous.model_dump(mode="json")
            | {section: list(items.values()) for section, items in data.items()}
        )
        payload = self._rename_feeders(previous, payload)
        baseline = self._unchanged(previous, payload) if actor == "engineer" else previous
        affected = self._affected(previous, payload)
        notes: list[str] = []
        if affected:
            # Nhóm RCD và mạch mà thao tác vừa đặt được ghim tạm như trường khóa, để bước gom lại
            # nhóm RCD theo playbook không ghi đè đúng chỗ vừa sửa (lỗi N1); meta trả lại ngay sau.
            metas = {
                **{("circuit", c.circuit_id): c.meta for c in payload.circuits},
                **{("rcd_group", g.rcd_group_id): g.meta for g in payload.rcd_groups},
            }

            def pin(entity: Any, key: tuple[str, str]) -> Any:
                if key not in pinned:
                    return entity
                locked = sorted({*entity.meta.locked_fields, _TEMP_LOCK})
                return entity.model_copy(
                    update={"meta": entity.meta.model_copy(update={"locked_fields": locked})}
                )

            def restore(entity: Any, key: tuple[str, str]) -> Any:
                meta = metas.get(key)
                return entity if meta is None else entity.model_copy(update={"meta": meta})

            payload = payload.model_copy(
                update={
                    "circuits": [pin(c, ("circuit", c.circuit_id)) for c in payload.circuits],
                    "rcd_groups": [
                        pin(g, ("rcd_group", g.rcd_group_id)) for g in payload.rcd_groups
                    ],
                }
            )
            payload, _ = self.recalc_currents(payload, affected)
            payload = self._rebalance(payload, affected)
            payload, notes = self._regroup_rcd(payload, affected)
            payload = payload.model_copy(
                update={
                    "circuits": [restore(c, ("circuit", c.circuit_id)) for c in payload.circuits],
                    "rcd_groups": [
                        restore(g, ("rcd_group", g.rcd_group_id)) for g in payload.rcd_groups
                    ],
                }
            )
            payload, _ = self.recalc_currents(payload, set())  # feeder + phase_loads theo pha mới
        stamped = self.stamp(payload, previous, version, actor)
        meta_only = any(o.op in ("lock", "unlock") for o in ops)
        if not meta_only and not self.diff(previous, stamped, expected_version).changes:
            # V9: không tạo version rỗng; báo rõ để Agent không tưởng đã sửa được.
            raise ValueError(
                "Thao tác không làm thay đổi bản nháp (giá trị mới trùng giá trị cũ, hoặc bị "
                "engine tính lại về như cũ); không lưu version mới"
            )
        request_id = (
            "modify:"
            + canonical_hash(
                {
                    "base": expected_version,
                    "actor": actor,
                    "ops": [o.model_dump(mode="json") for o in ops],
                }
            )[:40]
        )
        report = self.validation(stamped, baseline)
        saved = self._save(stamped, previous, latest, request_id, actor, validation=report)
        output = ModifyDraftOutput(
            plan_id=saved.plan_id,
            version=saved.version,
            validation=saved.validation,
            diff=saved.diff,
        )
        return output, notes

    @staticmethod
    def _unchanged(previous: PanelPlanPayload, current: PanelPlanPayload) -> PanelPlanPayload:
        """Bản trước bỏ các thực thể kỹ sư vừa tự đổi hoặc xóa: kỹ sư được đổi trường chính mình đã khóa
        (M11); khóa của thực thể khác vẫn được kiểm sau khi engine tính lại."""
        update: dict[str, Any] = {}
        for section, (_, id_field) in ENTITY_SECTIONS.items():
            now = {getattr(e, id_field): _comparable(e) for e in getattr(current, section)}
            update[section] = [
                e
                for e in getattr(previous, section)
                if now.get(getattr(e, id_field)) == _comparable(e)
            ]
        return previous.model_copy(update=update)

    @staticmethod
    def _rename_feeders(previous: PanelPlanPayload, current: PanelPlanPayload) -> PanelPlanPayload:
        """Tên feeder tự đặt ("TĐT → TĐ-T2") theo tên tủ mới; tên kỹ sư tự nhập giữ nguyên."""

        def auto(feeder: Feeder, names: Mapping[str, str]) -> str:
            up = feeder.upstream_panel_id
            source = "Nguồn" if up is None else names.get(up, "")
            return f"{source} → {names.get(feeder.downstream_panel_id, '')}"

        old_names = {p.panel_id: p.name for p in previous.panels}
        new_names = {p.panel_id: p.name for p in current.panels}
        automatic = {f.feeder_id for f in previous.feeders if f.name == auto(f, old_names)}
        return current.model_copy(
            update={
                "feeders": [
                    f.model_copy(update={"name": auto(f, new_names)})
                    if f.feeder_id in automatic and "name" not in f.meta.locked_fields
                    else f
                    for f in current.feeders
                ]
            }
        )

    @staticmethod
    def _affected(previous: PanelPlanPayload, current: PanelPlanPayload) -> set[str]:
        affected: set[str] = set()
        old_c = {c.circuit_id: c for c in previous.circuits}
        new_c = {c.circuit_id: c for c in current.circuits}
        for key in set(old_c) | set(new_c):
            a, b = old_c.get(key), new_c.get(key)
            if a is None or b is None or _comparable(a) != _comparable(b):
                affected |= {c.panel_id for c in (a, b) if c is not None}
        old_p = {p.panel_id: p for p in previous.panels}
        for panel in current.panels:
            before = old_p.get(panel.panel_id)
            if before is None or _comparable(before) != _comparable(panel):
                affected.add(panel.panel_id)
        old_f = {f.feeder_id: f for f in previous.feeders}
        new_f = {f.feeder_id: f for f in current.feeders}
        for key in set(old_f) | set(new_f):
            fa, fb = old_f.get(key), new_f.get(key)
            if fa is None or fb is None or _comparable(fa) != _comparable(fb):
                for item in (fa, fb):
                    if item is not None:
                        affected.add(item.downstream_panel_id)
                        if item.upstream_panel_id is not None:
                            affected.add(item.upstream_panel_id)
        old_g = {g.rcd_group_id: g for g in previous.rcd_groups}
        for group in current.rcd_groups:
            prior = old_g.get(group.rcd_group_id)
            if prior is None or _comparable(prior) != _comparable(group):
                affected.add(group.panel_id)
        valid = {p.panel_id for p in current.panels}
        return affected & valid

    def _apply(
        self,
        op: DraftOperation,
        data: dict[str, dict[str, dict[str, Any]]],
        actor: Actor,
        version: int,
    ) -> None:
        if op.entity_type == "device":
            if op.op != "move_to" or op.path != "circuit_id":
                raise ValueError('Thiết bị chỉ hỗ trợ move_to với path="circuit_id"')
            self._move_device(op, data["circuits"], actor)
            return
        if op.entity_type not in _MODELS:
            raise ValueError("entity_type hợp lệ: panel, feeder, circuit, rcd_group, device")
        section, id_field = _SECTION_OF[op.entity_type], _ID_FIELD[op.entity_type]
        items = data[section]
        if op.op == "add":
            if not isinstance(op.value, dict):
                raise ValueError("add cần value là object thực thể")
            value: dict[str, Any] = dict(op.value)
            if op.entity_type == "rcd_group":
                value = _rcd_group_defaults(value, data)
            value.setdefault(
                id_field, stable_id(self.project_id, op.entity_type, canonical_hash(value))
            )
            value.setdefault(
                "meta",
                EntityMeta(
                    origin=_origin(actor),
                    inputs_fingerprint=canonical_hash(value),
                    updated_in_version=version,
                ).model_dump(mode="json"),
            )
            entity = _MODELS[op.entity_type].model_validate(value)
            key = str(getattr(entity, id_field))
            if key in items:
                raise ValueError(f"{id_field} đã tồn tại: {key}")
            items[key] = entity.model_dump(mode="json")
            return
        target = items.get(op.entity_id or "")
        if target is None:
            raise ValueError(f"Không có {op.entity_type} {op.entity_id} trong draft")
        locked: list[str] = list(target["meta"].get("locked_fields", []))
        if op.op == "remove":
            if actor == "agent" and locked:
                raise LockConflict(
                    f"{op.entity_type} {target.get('name')} có trường đã khóa; Agent không được xóa",
                    {"entity_id": op.entity_id},
                )
            if op.entity_type == "panel":
                self._detach_panel(target, data, actor, op)
            del items[str(op.entity_id)]
            if op.entity_type == "circuit":
                self._drop_from_groups(data["rcd_groups"], str(op.entity_id))
            elif op.entity_type == "rcd_group":
                for circuit in data["circuits"].values():
                    if circuit["rcd_group_id"] == op.entity_id:
                        circuit["rcd_group_id"] = None
            return
        if op.op in ("lock", "unlock"):
            if actor != "engineer":
                raise LockConflict(
                    "Chỉ kỹ sư được khóa/mở khóa trường", {"entity_id": op.entity_id}
                )
            path = op.path or ""
            fields = set(locked) | {path} if op.op == "lock" else set(locked) - {path}
            target["meta"]["locked_fields"] = sorted(fields)
            return
        if op.op == "move_to" and op.entity_type == "circuit" and op.path == "panel_id":
            self._check_lock(actor, locked, "panel_id", op)
            self._move_circuit(target, str(op.value), data)
            self._lock_if_engineer(target, actor, "panel_id")
            return
        if op.op != "set":
            raise ValueError(f"Thao tác {op.op} không áp dụng cho {op.entity_type}")
        path = op.path or ""
        if not path or path.split(".")[0] in (id_field, "meta"):
            raise ValueError(f"Trường không sửa được: {path!r}")
        self._check_lock(actor, locked, path, op)
        node = target
        parts = path.split(".")
        for part in parts[:-1]:
            if node.get(part) is None:
                raise ValueError(f"Trường {path} chưa có giá trị cha; set cả object")
            node = node[part]
        node[parts[-1]] = op.value
        _MODELS[op.entity_type].model_validate(target)
        self._lock_if_engineer(target, actor, path)

    def _move_circuit(
        self, circuit: dict[str, Any], panel_id: str, data: dict[str, dict[str, dict[str, Any]]]
    ) -> None:
        old_panel = circuit["panel_id"]
        used = [
            c["number"]
            for c in data["circuits"].values()
            if c["panel_id"] == panel_id and c["circuit_id"] != circuit["circuit_id"]
        ]
        circuit["panel_id"] = panel_id
        if "number" not in circuit["meta"].get("locked_fields", []) or circuit["number"] in used:
            circuit["number"] = 1 + max(used, default=0)
        if old_panel != panel_id and circuit["rcd_group_id"] is not None:
            self._drop_from_groups(data["rcd_groups"], str(circuit["circuit_id"]))
            circuit["rcd_group_id"] = None

    def _detach_panel(
        self,
        panel: dict[str, Any],
        data: dict[str, dict[str, dict[str, Any]]],
        actor: Actor,
        op: DraftOperation,
    ) -> None:
        """Trước khi xóa tủ (M11): mạch và tủ con chuyển về tủ cấp nguồn; feeder của tủ bị xóa theo."""
        panel_id = str(panel["panel_id"])
        if panel["role"] == "main":
            raise ValueError("Không xóa được tủ tổng; dùng Dời tủ tổng để đổi vị trí")
        feeders = data["feeders"]
        own = [k for k, f in feeders.items() if f["downstream_panel_id"] == panel_id]
        parent = next(
            (feeders[k]["upstream_panel_id"] for k in own if feeders[k]["upstream_panel_id"]), None
        ) or next((k for k, p in data["panels"].items() if p["role"] == "main"), None)
        if parent is None:
            raise ValueError("Không có tủ cấp nguồn để nhận mạch của tủ bị xóa")
        circuits = [c for c in data["circuits"].values() if c["panel_id"] == panel_id]
        for circuit in sorted(circuits, key=lambda c: (c["number"], c["circuit_id"])):
            self._check_lock(actor, circuit["meta"].get("locked_fields", []), "panel_id", op)
            self._move_circuit(circuit, str(parent), data)
        for key in own:
            self._check_lock(
                actor, feeders[key]["meta"].get("locked_fields", []), "downstream_panel_id", op
            )
            del feeders[key]
        for feeder in feeders.values():
            if feeder["upstream_panel_id"] == panel_id:
                locks = feeder["meta"].get("locked_fields", [])
                self._check_lock(actor, locks, "upstream_panel_id", op)
                feeder["upstream_panel_id"] = parent
        groups = data["rcd_groups"]
        for key in [k for k, g in groups.items() if g["panel_id"] == panel_id]:
            del groups[key]

    @staticmethod
    def _check_lock(actor: Actor, locked: Sequence[str], path: str, op: DraftOperation) -> None:
        if actor == "agent" and any(_overlaps(lock, path) for lock in locked):
            raise LockConflict(
                f"Trường {path} của {op.entity_type} {op.entity_id} đã được kỹ sư khóa",
                {"entity_id": op.entity_id, "path": path},
            )

    @staticmethod
    def _lock_if_engineer(target: dict[str, Any], actor: Actor, path: str) -> None:
        if actor == "engineer":
            meta = target["meta"]
            meta["locked_fields"] = sorted({*meta.get("locked_fields", []), path})
            meta["origin"] = "engineer"

    @staticmethod
    def _drop_from_groups(groups: dict[str, dict[str, Any]], circuit_id: str) -> None:
        for key in list(groups):
            ids = [i for i in groups[key]["circuit_ids"] if i != circuit_id]
            if ids:
                groups[key]["circuit_ids"] = ids
            else:
                del groups[key]

    def _move_device(
        self, op: DraftOperation, circuits: dict[str, dict[str, Any]], actor: Actor
    ) -> None:
        device_id = op.entity_id or ""
        if device_id not in {d.device_id for d in self.context.devices}:
            raise ValueError(f"Không có thiết bị {device_id} trong ngữ cảnh thiết kế")
        target = circuits.get(str(op.value))
        if target is None:
            raise ValueError(f"Không có mạch đích {op.value}")
        sources = [c for c in circuits.values() if device_id in c["device_ids"]]
        for circuit in [*sources, target]:
            locked = circuit["meta"].get("locked_fields", [])
            if actor == "agent" and any(_overlaps(lock, "device_ids") for lock in locked):
                raise LockConflict(
                    f"device_ids của mạch {circuit['name']} đã được kỹ sư khóa",
                    {"circuit_id": circuit["circuit_id"], "device_id": device_id},
                )
        for circuit in sources:
            circuit["device_ids"] = [i for i in circuit["device_ids"] if i != device_id]
        if device_id not in target["device_ids"]:
            target["device_ids"] = [*target["device_ids"], device_id]
        if actor == "engineer":
            for circuit in [*sources, target]:
                self._lock_if_engineer(circuit, actor, "device_ids")

    def tools(self) -> list[Any]:
        return [
            self.panel_validate,
            self.panel_save_draft,
            self.panel_get_draft,
            self.panel_modify_draft,
        ]


def _unique_rcd_names(kept: list[RcdGroup], fresh: list[RcdGroup]) -> list[RcdGroup]:
    """L1: gom lại chỉ cho tủ bị ảnh hưởng đánh số từ RCD1, trùng tên nhóm được giữ cùng tủ → đánh
    số tiếp, không để hai nhóm "RCD1" trong một tủ."""
    taken = {(g.panel_id, g.name.split(" – ")[0]) for g in kept}
    out = []
    for group in fresh:
        head, sep, rest = group.name.partition(" – ")
        if head.startswith("RCD") and (group.panel_id, head) in taken:
            n = 1
            while (group.panel_id, f"RCD{n}") in taken:
                n += 1
            head = f"RCD{n}"
            group = group.model_copy(update={"name": head + sep + rest})
        taken.add((group.panel_id, head))
        out.append(group)
    return out


def _rcd_group_defaults(
    value: dict[str, Any], data: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, Any]:
    """Nhóm RCD mới (tách nhóm) lấy loại RCD, dòng rò, kiểu thiết bị và quy tắc từ nhóm cũ của mạch
    đầu tiên trong nhóm, để Agent chỉ cần gửi tên, tủ và danh sách mạch."""
    circuit_ids = [str(i) for i in value.get("circuit_ids") or []]
    source: dict[str, Any] | None = None
    for cid in circuit_ids:
        circuit = data["circuits"].get(cid)
        if circuit is not None and circuit.get("rcd_group_id") in data["rcd_groups"]:
            source = data["rcd_groups"][circuit["rcd_group_id"]]
            break
    if source is None:
        return value
    filled = dict(value)
    for key in ("panel_id", "implementation", "required_idn_ma", "required_type", "rule_ids"):
        filled.setdefault(key, source[key])
    filled.setdefault("reason", "Tách nhóm RCD theo yêu cầu kỹ sư")
    return filled


def _sync_rcd_membership(
    ops: Sequence[DraftOperation],
    data: dict[str, dict[str, dict[str, Any]]],
    before_groups: Mapping[str, list[str]],
) -> set[tuple[str, str]]:
    """Giữ ``circuit.rcd_group_id`` và ``rcd_group.circuit_ids`` khớp nhau sau các thao tác, và trả
    các thực thể vừa được đặt (cần ghim khi gom lại RCD).

    - ``set circuit.rcd_group_id = G``: mạch rời nhóm cũ, vào ``G``.
    - ``add``/``set`` nhóm RCD: các mạch trong ``circuit_ids`` trỏ về nhóm; mạch bị bỏ ra khỏi nhóm
      thì không còn nhóm (engine gom lại theo playbook).
    Nhóm rỗng bị xóa.
    """
    groups, circuits = data["rcd_groups"], data["circuits"]
    touched_groups: list[str] = [k for k in groups if k not in before_groups]
    for op in ops:
        if op.entity_type == "rcd_group" and op.op == "set" and op.entity_id in groups:
            touched_groups.append(str(op.entity_id))
    for gid in dict.fromkeys(touched_groups):
        members = [str(i) for i in groups[gid]["circuit_ids"]]
        for cid in members:
            if cid not in circuits:
                raise ValueError(f"Nhóm RCD {groups[gid]['name']}: không có mạch {cid}")
            for other_id, other in groups.items():
                if other_id != gid and cid in other["circuit_ids"]:
                    other["circuit_ids"] = [i for i in other["circuit_ids"] if i != cid]
            circuits[cid]["rcd_group_id"] = gid
        for cid in before_groups.get(gid, []):
            if cid not in members and cid in circuits and circuits[cid]["rcd_group_id"] == gid:
                circuits[cid]["rcd_group_id"] = None
    pinned_groups = set(dict.fromkeys(touched_groups))
    for op in ops:
        if op.entity_type != "circuit" or op.op != "set" or op.path != "rcd_group_id":
            continue
        cid = str(op.entity_id)
        target = op.value
        for gid, group in groups.items():
            if gid != target and cid in group["circuit_ids"]:
                group["circuit_ids"] = [i for i in group["circuit_ids"] if i != cid]
        if target is not None:
            if str(target) not in groups:
                raise ValueError(f"Không có nhóm RCD {target}; thêm nhóm trước (op add)")
            if cid not in groups[str(target)]["circuit_ids"]:
                groups[str(target)]["circuit_ids"].append(cid)
            pinned_groups.add(str(target))
    for gid in [k for k, g in groups.items() if not g["circuit_ids"]]:
        del groups[gid]
        pinned_groups.discard(gid)
    pinned: set[tuple[str, str]] = {("rcd_group", g) for g in pinned_groups}
    for gid in pinned_groups:
        pinned |= {("circuit", str(c)) for c in groups[gid]["circuit_ids"]}
    return pinned
