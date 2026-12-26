"""Draft Phase 3 ``routing`` trên ``design_revisions`` (docs/architecture.md §8.3, §8.4, §12.4).

``RoutingDraftService`` bind một lượt chạy (project, ``RoutingTools`` đã ghim working model +
playbook + phương án tủ đã duyệt, ``RevisionStore``, ``SourceRefs``) và cung cấp tool agent
``routing_validate``, ``routing_save_draft``, ``routing_get_draft``, ``routing_modify_draft``; kỹ sư
sửa qua ``modify(..., actor="engineer")`` (API, trường sửa bị khóa).

- M22: ``routing_run()`` (runner, không LLM) chọn trục, đi tuyến feeder + mạch nhánh và lưu một
  draft ``created_by="system"``, giữ phần kỹ sư đã khóa (``engines/routing/run.py``).
- ``routing_graph_revision`` của payload do backend gán (đồ thị với các trục đã chọn).
- Sửa tay MVP (§12.4): ``set`` route ``riser_id`` (feeder), ``stops`` (mạch, hoán vị thiết bị),
  ``via_points`` (mạch, điểm bắt buộc đi qua) rồi **tính lại đường**; ``set`` containment ``kind``.
  Sửa trực tiếp tọa độ đoạn không hỗ trợ. Chỉ tuyến vừa sửa đi lại; tuyến khác giữ đường, ống/máng
  gom lại cho cả nhà (M36).
- M36: ``routing_reconcile()`` đi lại tuyến có đầu vào đổi (``engines/routing/partial.py``).
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, JsonValue, TypeAdapter

from contracts.common import (
    DraftOperation,
    EntityChange,
    EntityMeta,
    ErrorCode,
    GetDraftOutput,
    Issue,
    ModifyDraftOutput,
    Page,
    Point3,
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
    without_agent_locks,
)
from contracts.reconcile import ChangeSet, ReconcileEntity, ReconcileReport
from contracts.routing import (
    ROUTING_DRAFT_SECTIONS,
    ContainmentRun,
    PlaceRiserInput,
    PlaceRiserOutput,
    RiserCandidate,
    RiserCheck,
    RiserProblem,
    Route,
    RoutingPayload,
    RoutingRunOutput,
)
from database.errors import VersionConflict
from database.revision_rows import revision_to_row, same_sources
from database.revision_store import RevisionStore
from engines.routing.graph import RoutingGraph
from engines.routing.partial import (
    EDITED,
    NEW,
    OwnerKey,
    PartialRouting,
    changed_routes,
    kept_points,
    owner_key,
    reroute,
)
from engines.routing.router import FixedOrder, route_feeders
from engines.routing.run import (
    RISER_LOCK,
    assign_circuit_risers,
    assign_risers,
    crosses_storeys,
    locked_orders,
    placed_riser,
    routable_circuits,
    sticky_risers,
)
from engines.validation.routing import (
    CHECKED_RULES,
    ENTITY_SECTIONS,
    RoutingCheckContext,
    has_errors,
    lock_conflicts,
    validate_routing,
)
from tools.phase1.placement_drafts import LockConflict
from tools.phase3.routing_tools import RoutingTools

log = logging.getLogger(__name__)

Actor = Literal["agent", "engineer", "system"]
SCHEMA_VERSION = 1
_META_SECTIONS = ("routes", "containments")  # RiserCandidate không có meta
_ROUTE_PATHS = ("via_points", "stops", "riser_id")
_POINTS = TypeAdapter(list[Point3])
_KINDS = ("conduit", "tray", "trunking")
SHARED_ONLY = "giữ đường đi, chỉ đổi phần đi chung ống/máng"


def _comparable(entity: BaseModel) -> dict[str, Any]:
    return entity.model_dump(mode="json", exclude={"meta"})


def _json_state(entity: Mapping[str, Any]) -> str:
    return canonical_hash({k: v for k, v in entity.items() if k != "meta"})


def _origin(actor: Actor) -> Literal["agent", "engineer", "rule"]:
    return "rule" if actor == "system" else actor


class RoutingDraftService:
    def __init__(
        self,
        project_id: str,
        *,
        tools: RoutingTools,
        revisions: RevisionStore,
        source_refs: SourceRefs,
    ):
        self.project_id = project_id
        self.tools = tools
        self.revisions = revisions
        self.source_refs = source_refs

    # --- kiểm tra ------------------------------------------------------------------------

    def check_context(self, graph: RoutingGraph | None = None) -> RoutingCheckContext:
        graph = graph or self.tools.graph(())
        return RoutingCheckContext(
            circuits=self.tools.circuits,
            feeders=self.tools.feeders,
            obstacles=graph.obstacles,
            forbidden_zones=graph.forbidden_zones,
            exempt_spans=graph.exempt_spans,
            voids=graph.voids,
        )

    def parse(self, payload: Mapping[str, Any]) -> RoutingPayload:
        """Payload của Agent; ``routing_graph_revision`` luôn do backend gán."""
        risers = TypeAdapter(list[RiserCandidate]).validate_python(payload.get("risers") or [])
        data = dict(payload)
        data["risers"] = [r.model_dump(mode="json") for r in risers]
        data["routing_graph_revision"] = self.tools.graph(risers).revision
        return RoutingPayload.model_validate(data)

    def validation(
        self,
        payload: RoutingPayload,
        previous: RoutingPayload | None,
        extra: Sequence[Issue] = (),
        graph: RoutingGraph | None = None,
    ) -> ValidationReport:
        issues = [*validate_routing(payload, self.check_context(graph), previous), *extra]
        return ValidationReport(
            valid=not has_errors(issues),
            validated_payload_hash=canonical_hash(payload),
            issues=issues,
            checked_rules=CHECKED_RULES,
        )

    # --- meta, diff, lưu -------------------------------------------------------------------

    def stamp(
        self,
        payload: RoutingPayload,
        previous: RoutingPayload | None,
        version: int,
        actor: Actor,
        *,
        edited: bool = False,
    ) -> RoutingPayload:
        """Giữ ``meta`` của thực thể không đổi; thực thể đổi/mới nhận ``updated_in_version``.

        ``edited``: payload đến từ ``modify()``/``place_riser()`` (khóa đã được kiểm và ghi) nên lấy khóa
        của payload. Payload khác không gỡ được khóa: hai trường khóa lấy từ bản trước.
        """
        own_locks = edited or actor == "engineer"
        update: dict[str, Any] = {}
        for section in _META_SECTIONS:
            _, id_field = ENTITY_SECTIONS[section]
            old = {getattr(e, id_field): e for e in getattr(previous, section)} if previous else {}
            items = []
            for entity in getattr(payload, section):
                before = old.get(getattr(entity, id_field))
                meta: EntityMeta = entity.meta
                if before is not None and _comparable(before) == _comparable(entity):
                    # đường không đổi nhưng đầu vào có thể đã đổi: ghi fingerprint mới (§5.3)
                    keep: dict[str, Any] = (
                        {"inputs_fingerprint": meta.inputs_fingerprint}
                        if section == "routes"
                        else {}
                    )
                    if own_locks:
                        keep |= {**lock_state(meta), "origin": meta.origin}
                    meta = before.meta.model_copy(update=keep)
                else:
                    # engine: route mới chỉ mang khóa của trục đã đặt tay (M24)
                    if own_locks or (actor == "system" and before is None):
                        locks = lock_state(meta)
                    else:
                        locks = lock_state(before.meta if before is not None else {})
                    origin = meta.origin if actor == "system" or edited else _origin(actor)
                    if actor == "system" and before is not None and locks["locked_fields"]:
                        origin = before.meta.origin  # engine đi lại phần kỹ sư đã khóa
                    if origin == "agent" and before is None and meta.origin == "rule":
                        origin = "rule"  # route/ống do engine sinh, Agent chỉ lưu
                    meta = meta.model_copy(
                        update={
                            "origin": origin,
                            **locks,
                            "updated_in_version": version,
                        }
                    )
                items.append(entity.model_copy(update={"meta": meta}))
            update[section] = sorted(items, key=lambda e: str(getattr(e, id_field)))
        update["risers"] = sorted(payload.risers, key=lambda r: r.riser_id)
        return payload.model_copy(update=update)

    @staticmethod
    def diff(
        previous: RoutingPayload | None, current: RoutingPayload, base: int | None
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
        return self.revisions.latest(self.project_id, Stage.ROUTING)

    @staticmethod
    def payload_of(row: Mapping[str, Any] | None) -> RoutingPayload | None:
        if not row or row.get("schema_version") != SCHEMA_VERSION:
            return None
        return RoutingPayload.model_validate(row["payload"])

    def _save(
        self,
        payload: RoutingPayload,
        previous: RoutingPayload | None,
        latest: Mapping[str, Any] | None,
        request_id: str,
        actor: Actor,
        extra: Sequence[Issue] = (),
        baseline: RoutingPayload | None = None,
        graph: RoutingGraph | None = None,
    ) -> SaveDraftOutput:
        """``baseline``: bản dùng để kiểm khóa; None = ``previous``. ``graph``: đồ thị vừa đi tuyến."""
        base = int(latest["version"]) if latest else None
        validation = self.validation(payload, baseline or previous, extra, graph)
        diff = self.diff(previous, payload, base)
        refs = self.source_refs.model_copy(
            update={"routing_graph_revision": payload.routing_graph_revision}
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
        saved = self.revisions.save(self.project_id, Stage.ROUTING, row, base)["row"]
        log.info(
            "routing draft saved",
            extra={
                "project_id": self.project_id,
                "stage": "routing",
                "version": int(saved["version"]),
                "routes": len(payload.routes),
                "containments": len(payload.containments),
                "valid": validation.valid,
            },
        )
        return SaveDraftOutput(
            plan_id=str(saved["plan_id"]),
            version=int(saved["version"]),
            payload_hash=saved["payload_hash"],
            validation=validation,
            diff=diff,
        )

    # --- tool agent ---------------------------------------------------------------------------

    def routing_validate(self, payload: dict[str, JsonValue]) -> ToolResult[ValidationReport]:
        """Check a complete RoutingPayload (risers, routes, containments) without saving: every non-spare circuit and every feeder has exactly one route (NO_ROUTE), segments contiguous within 1 mm and axis-parallel (ROUTE_INVALID data.check), no segment through beams/columns/openings or forbidden zones (ROUTE_THROUGH_FORBIDDEN_ZONE), stops are exactly the circuit's devices, every segment has a containment_id and each containment lists exactly the routes passing it, via_points lie on the route, engineer-locked fields unchanged (LOCK_CONFLICT)."""
        parsed = self.parse(payload)
        report = self.validation(parsed, self.payload_of(self.latest()))
        return ToolResult[ValidationReport](
            status="ok",
            data=report,
            issues=[i for i in report.issues if i.severity != Severity.INFO],
        )

    def routing_save_draft(
        self, payload: dict[str, JsonValue], request_id: str
    ) -> ToolResult[SaveDraftOutput]:
        """Save the COMPLETE routing plan as the next pending-review revision: risers (chosen candidates), routes (feeders + circuits, as returned by routing_route_feeders/routing_route_circuits) and containments (union of both tools' containments). Backend sets routing_graph_revision, re-validates and stamps meta. Engineer-locked routes/fields cannot be changed or dropped (LOCK_CONFLICT): after engineer edits use routing_modify_draft. request_id makes the save idempotent."""
        parsed = self.parse(payload)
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
        stamped = self.stamp(parsed, previous, version, "agent")
        result = self._save(stamped, previous, latest, f"routing:{request_id}", "agent")
        return ToolResult[SaveDraftOutput](
            status="ok", data=result, issues=result.validation.issues
        )

    def routing_get_draft(
        self,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[GetDraftOutput]:
        """Page the current routing draft. section ∈ routes, containments, risers, riser_candidates (default routes; riser_candidates = every riser the engine suggested, best first); summary gives counts per section, total route length and issues per severity. Items carry stable ids and meta.locked_fields (engineer locks)."""
        return routing_draft_page(self.latest(), section, offset, limit, entity_ids)

    def routing_modify_draft(
        self, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[ModifyDraftOutput]:
        """Apply operations to the current routing draft as a NEW revision. Supported: set route riser_id (feeder, or circuit that already has a riser_id; value = riser_id from routing_list_riser_candidates), set route stops (circuit; value = permutation of the circuit's device ids), set route via_points (circuit; value = list of {x,y,z} points the route must pass, snapped to the nearest graph node) — the backend recomputes the paths and containments; set containment kind (conduit|tray|trunking). Editing segment coordinates directly is not supported. Edited fields are locked for the agent, so engine re-runs keep them; op unlock releases the agent's own locks. Engineer-locked fields → LOCK_CONFLICT; wrong expected_version → VERSION_CONFLICT."""
        result, notes = self.modify(expected_version, operations, "agent")
        return ToolResult[ModifyDraftOutput](
            status="ok", data=result, issues=result.validation.issues, assumptions=notes
        )

    # --- M22: engine đi tuyến cả phương án ------------------------------------------------------

    def compute(self, previous: RoutingPayload | None) -> tuple[RoutingPayload, list[Issue]]:
        """Trục (ứng viên đứng đầu, hoặc trục kỹ sư đã khóa) → feeder → mạch nhánh → payload.

        Giữ ``riser_id``/``stops``/``via_points`` và ``kind`` ống/máng kỹ sư đã khóa. Feeder/mạch
        không có đường → issue ``NO_ROUTE``, không có route (không bịa tuyến).
        """
        tools = self.tools
        params = list(tools.snapshot.parameters.values())
        before = list(previous.routes) if previous else []
        candidates, riser_issues = tools._candidates(None)
        known = {c.riser_id: c for c in [*(previous.risers if previous else []), *candidates]}
        placed = placed_riser(previous.risers if previous else [])
        groups = assign_risers(tools.feeders, tools.panels, candidates, before, placed)
        routes: list[Route] = []
        runs: list[ContainmentRun] = []
        issues: list[Issue] = []
        risers: dict[str, RiserCandidate] = {}
        storey_of = {p.panel_id: p.storey_id for p in tools.panels}
        crossing = tools.crossing()
        if crossing or any(crosses_storeys(f, storey_of) for f in tools.feeders):
            issues += riser_issues  # không có / thiếu trục chỉ đáng báo khi cần trục
        for riser_id, feeders in sorted(groups.items(), key=lambda kv: kv[0] or ""):
            riser = known.get(riser_id) if riser_id is not None else None
            got, got_runs, got_issues = route_feeders(
                tools.graph([riser] if riser is not None else ()), riser, feeders, params
            )
            routes += got
            runs += got_runs
            issues += got_issues
            if riser is not None and (
                any(r.riser_id == riser.riser_id for r in got) or riser is placed
            ):  # trục kỹ sư đặt được giữ cả khi lượt này không đi được tuyến qua nó
                risers[riser.riser_id] = riser
        circuits = routable_circuits(tools.circuits)
        riser_of = assign_circuit_risers(crossing, candidates, before, placed)
        got, got_runs, got_issues = tools.circuit_routes(
            circuits, riser_of, known, locked_orders(circuits, before)
        )
        routes += got
        runs += got_runs
        issues += got_issues
        for route in got:
            if route.riser_id is not None:
                risers[route.riser_id] = known[route.riser_id]
        if placed is not None and placed.riser_id in riser_of.values():
            risers[placed.riser_id] = placed
        graph = tools.graph(list(risers.values()))
        return self._assemble(graph, previous, risers, placed, candidates, routes, runs, issues)

    def _assemble(
        self,
        graph: RoutingGraph,
        previous: RoutingPayload | None,
        risers: Mapping[str, RiserCandidate],
        placed: RiserCandidate | None,
        candidates: list[RiserCandidate],
        routes: list[Route],
        runs: list[ContainmentRun],
        issues: list[Issue],
    ) -> tuple[RoutingPayload, list[Issue]]:
        if placed is not None and placed.riser_id in risers:
            routes = [
                r.model_copy(update={"meta": self._riser_locked(r.meta)})
                if r.riser_id == placed.riser_id
                else r
                for r in routes
            ]
        issues = list(issues)
        # lý do cụ thể từ đồ thị (thiết bị/tủ không nối được, phòng không trần, vùng suy ra…)
        seen = {(i.code, i.entity_type, i.entity_id, i.message) for i in issues}
        for issue in graph.issues:
            key = (issue.code, issue.entity_type, issue.entity_id, issue.message)
            if key not in seen:
                seen.add(key)
                issues.append(issue)
        payload = RoutingPayload(
            routing_graph_revision=graph.revision,
            risers=list(risers.values()),
            routes=routes,
            containments=self._keep_locked_kinds(runs, previous),
            riser_candidates=candidates,
        )
        return payload, issues

    # --- M36: chỉ đi lại tuyến bị ảnh hưởng ---------------------------------------------------

    def compute_partial(
        self, previous: RoutingPayload
    ) -> tuple[RoutingPayload, list[Issue], dict[OwnerKey, str], RoutingGraph]:
        """Như ``compute()`` nhưng tuyến có đầu vào không đổi giữ nguyên đường (cách B, §4.5).

        Trả thêm lý do của từng tuyến đã đi lại và đồ thị đã dùng."""
        tools = self.tools
        params = list(tools.snapshot.parameters.values())
        before = list(previous.routes)
        candidates, riser_issues = tools._candidates(None)
        known = {c.riser_id: c for c in [*previous.risers, *candidates]}
        placed = placed_riser(previous.risers)
        reasons = changed_routes(
            tools.base_revision(),
            tools.feeders,
            tools.circuits,
            tools.panels,
            tools.devices,
            params,
            before,
        )
        sticky, default = sticky_risers(before, candidates, placed)
        crossing = tools.crossing()
        feeder_risers = {
            f.feeder_id: riser_id
            for riser_id, group in assign_risers(
                tools.feeders, tools.panels, candidates, sticky, default
            ).items()
            for f in group
        }
        circuit_risers = assign_circuit_risers(crossing, candidates, sticky, default)
        owners = {("feeder", f.feeder_id) for f in tools.feeders}
        owners |= {("circuit", c.circuit_id) for c in routable_circuits(tools.circuits)}
        result, graph = self._partial(
            [r for r in before if owner_key(r) in owners],
            reasons,
            feeder_risers,
            circuit_risers,
            known,
            locked_orders(routable_circuits(tools.circuits), before),
        )
        routes = [
            r.model_copy(update={"meta": r.meta.model_copy(update={"origin": "reconcile"})})
            if owner_key(r) in result.reasons
            else r
            for r in result.routes
        ]
        risers = {r.riser_id: known[r.riser_id] for r in routes if r.riser_id is not None}
        if placed is not None and placed.riser_id in {
            *feeder_risers.values(),
            *circuit_risers.values(),
        }:  # trục kỹ sư đặt được giữ cả khi lượt này không đi được tuyến qua nó
            risers[placed.riser_id] = placed
        issues = list(result.issues)
        storey_of = {p.panel_id: p.storey_id for p in tools.panels}
        if crossing or any(crosses_storeys(f, storey_of) for f in tools.feeders):
            issues += riser_issues
        payload, issues = self._assemble(
            graph, previous, risers, placed, candidates, routes, result.containments, issues
        )
        return payload, issues, result.reasons, graph

    def routing_reconcile(self) -> tuple[SaveDraftOutput, ReconcileReport]:
        """Đi lại tuyến bị ảnh hưởng, gom lại ống/máng và kiểm tra cả nhà, lưu một bản nháp.

        Cùng nguồn và cùng kết quả với bản mới nhất → không tạo bản mới."""
        latest = self.latest()
        previous = self.payload_of(latest)
        if latest is None or previous is None:
            raise ValueError("Chưa có bản nháp routing để đối soát")
        base = int(latest["version"])
        payload, issues, reasons, graph = self.compute_partial(previous)
        stamped = self.stamp(payload, previous, base + 1, "system")
        issues += self._unconfirmed_risers(stamped.routes)
        extra = [i for i in issues if i.entity_type not in ("feeder", "circuit")]
        report = self._reconcile_report(previous, stamped, reasons, latest)
        if self._same_result(stamped, previous) and same_sources(latest, self.source_refs):
            saved = SaveDraftOutput(
                plan_id=str(latest["plan_id"]),
                version=base,
                payload_hash=latest["payload_hash"],
                validation=ValidationReport.model_validate(latest["validation"]),
                diff=RevisionDiff(base_version=base, changes=[]),
            )
            return saved, report
        request_id = (
            "routing:reconcile:"
            + canonical_hash(
                {
                    "base": base,
                    "payload": stamped,
                    "upstream": [r.model_dump(mode="json") for r in self.source_refs.upstream],
                }
            )[:40]
        )
        saved = self._save(stamped, previous, latest, request_id, "system", extra, graph=graph)
        return saved, report.model_copy(
            update={
                "issues": [
                    i
                    for i in saved.validation.issues
                    if i.code == ErrorCode.LOCK_CONFLICT.value or i.code == ErrorCode.NO_ROUTE.value
                ]
            }
        )

    def _reconcile_report(
        self,
        previous: RoutingPayload,
        current: RoutingPayload,
        reasons: Mapping[OwnerKey, str],
        latest: Mapping[str, Any],
    ) -> ReconcileReport:
        old = {owner_key(r): r for r in previous.routes}
        new = {owner_key(r): r for r in current.routes}
        entities = []
        for key in sorted(set(old) | set(new)):
            before, after = old.get(key), new.get(key)
            reason = reasons.get(key)
            if after is None:
                status = "removed"
                reason = "không đi được tuyến" if reason else "không còn trong phương án tủ"
            elif before is None:
                status = "new"
            elif reason is not None:
                status = "affected"
            else:
                status = "unchanged"
                if _comparable(before) != _comparable(after):
                    reason = SHARED_ONLY
            entities.append(
                ReconcileEntity(entity_type=key[0], entity_id=key[1], status=status, reason=reason)
            )
        pinned = {r["stage"]: r for r in (latest.get("source_refs") or {}).get("upstream") or []}
        target = next((r for r in self.source_refs.upstream if r.stage == Stage.PANELS), None)
        base = pinned.get(Stage.PANELS.value)
        return ReconcileReport(
            stage=Stage.ROUTING,
            changeset=ChangeSet(
                stage=Stage.PANELS,
                base=RevisionRef.model_validate(base) if base else None,
                target=target,
            ),
            entities=entities,
        )

    @staticmethod
    def _riser_locked(meta: EntityMeta, actor: Actor = "engineer") -> EntityMeta:
        return meta.model_copy(update=lock_update(meta, [RISER_LOCK], actor))

    @staticmethod
    def _unconfirmed_risers(routes: list[Route]) -> list[Issue]:
        """Tuyến qua trục mà kỹ sư chưa khóa ``riser_id`` → cảnh báo (engine và host AI chỉ gợi ý)."""
        pending = sorted(
            {
                r.riser_id
                for r in routes
                if r.riser_id is not None and not engineer_locked(r.meta, RISER_LOCK)
            }
        )
        return [
            Issue(
                code=ErrorCode.RISER_UNCONFIRMED.value,
                severity=Severity.WARNING,
                message=(
                    f"Trục đứng '{riser_id}' do engine hoặc AI chọn; kỹ sư chọn và khóa trục "
                    'trên mặt bằng (bấm ứng viên trục → "Chọn trục này").'
                ),
                entity_type="riser",
                entity_id=riser_id,
            )
            for riser_id in pending
        ]

    @staticmethod
    def _keep_locked_kinds(
        runs: list[ContainmentRun], previous: RoutingPayload | None
    ) -> list[ContainmentRun]:
        old = {c.containment_id: c for c in previous.containments} if previous else {}
        kept = []
        for run in runs:
            before = old.get(run.containment_id)
            if before is not None and "kind" in before.meta.locked_fields:
                locks = {**lock_state(before.meta), "origin": before.meta.origin}
                run = run.model_copy(
                    update={"kind": before.kind, "meta": run.meta.model_copy(update=locks)}
                )
            kept.append(run)
        return kept

    @staticmethod
    def _same_result(current: RoutingPayload, previous: RoutingPayload) -> bool:
        """Cùng tuyến, trục, ống/máng. Hash đồ thị không tính: nó còn gồm đường lưới giữ lại (M36)."""
        revision = previous.routing_graph_revision
        return current.model_copy(update={"routing_graph_revision": revision}) == previous

    def routing_run(self, actor: Actor = "system") -> ToolResult[RoutingRunOutput]:
        """Engine đi tuyến cả phương án và lưu một draft (``created_by="system"``). Idempotent: kết quả
        trùng draft mới nhất và cùng nguồn đã ghim → không tạo version mới, trừ khi kiểm tra lại cho ``valid`` khác báo cáo
        đã lưu (quy tắc kiểm tra đã đổi) → lưu version mới kèm báo cáo mới; cùng bản nền + kết quả →
        cùng ``request_id``."""
        latest = self.latest()
        previous = self.payload_of(latest)
        base = int(latest["version"]) if latest else None
        payload, issues = self.compute(previous)
        stamped = self.stamp(payload, previous, (base or 0) + 1, actor)
        issues += self._unconfirmed_risers(stamped.routes)  # khóa của kỹ sư có sau khi stamp
        # NO_ROUTE từng feeder/mạch đã có ở kiểm tra; thêm cảnh báo trục và lý do từ đồ thị.
        extra = [i for i in issues if i.entity_type not in ("feeder", "circuit")]
        if (
            previous is not None
            and latest is not None
            and self._same_result(stamped, previous)
            and same_sources(latest, self.source_refs)
            and latest["validation"]["valid"] == self.validation(stamped, previous, extra).valid
        ):
            report = ValidationReport.model_validate(latest["validation"])
            plan_id, version, saved = str(latest["plan_id"]), base, False
            stored = previous
        else:
            request_id = "routing:run:" + canonical_hash({"base": base, "payload": stamped})[:40]
            result = self._save(stamped, previous, latest, request_id, actor, extra)
            report, plan_id, version, saved = (
                result.validation,
                result.plan_id,
                result.version,
                True,
            )
            stored = stamped
        log.info(
            "routing engine finished",
            extra={
                "project_id": self.project_id,
                "version": version,
                "saved": saved,
                "risers": [r.riser_id for r in stored.risers],
                "issues": len(issues),
            },
        )
        return ToolResult[RoutingRunOutput](
            status="ok" if report.valid else "partial",
            data=RoutingRunOutput(
                plan_id=plan_id,
                version=version,
                saved=saved,
                riser_ids=[r.riser_id for r in stored.risers],
                routes=len(stored.routes),
                containments=len(stored.containments),
                length_total_m=round(sum(r.length_total_m for r in stored.routes), 3),
                validation=report,
            ),
            issues=[i for i in report.issues if i.severity != Severity.INFO],
        )

    def tools_list(self) -> list[Any]:
        return [
            self.routing_validate,
            self.routing_save_draft,
            self.routing_get_draft,
            self.routing_modify_draft,
        ]

    # --- sửa draft (agent + kỹ sư) --------------------------------------------------------------

    def modify(
        self,
        expected_version: int,
        operations: Sequence[DraftOperation | Mapping[str, Any]],
        actor: Actor,
        replace: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> tuple[ModifyDraftOutput, list[str]]:
        """Áp thao tác thành version mới; chỉ đi lại tuyến vừa sửa (M36).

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
        version = expected_version + 1
        routes = {r.route_id: r.model_dump(mode="json") for r in previous.routes}
        runs = {c.containment_id: c.model_dump(mode="json") for c in previous.containments}
        risers = {r.riser_id: r for r in previous.risers}
        before = {key: _json_state(value) for key, value in {**routes, **runs}.items()}
        rerouted: set[OwnerKey] = set()
        kinds: dict[str, str] = {}
        for op in ops:
            self._apply(op, routes, runs, risers, actor, rerouted, kinds)
        self._put_back(replace or {}, routes, runs, risers, rerouted, kinds)
        # Kỹ sư được đổi trường chính mình đã khóa (M11): không so khóa trên thực thể vừa sửa.
        touched = {k for k, v in {**routes, **runs}.items() if _json_state(v) != before.get(k)}

        notes: list[str] = []
        graph: RoutingGraph | None = None
        new_routes = [Route.model_validate(r) for r in routes.values()]
        new_runs = [ContainmentRun.model_validate(c) for c in runs.values()]
        if rerouted:
            new_routes, new_runs, risers, notes, graph = self._reroute(new_routes, risers, rerouted)
            # khóa/kind đã sửa trong lượt này được giữ trên thực thể tính lại
            for rid, route in list(enumerate(new_routes)):
                edited = routes.get(route.route_id, {}).get("meta", {})
                if edited.get("locked_fields"):
                    locks = {**lock_state(edited), "origin": edited["origin"]}
                    new_routes[rid] = route.model_copy(
                        update={"meta": route.meta.model_copy(update=locks)}
                    )
            for i, run in enumerate(new_runs):
                before = runs.get(run.containment_id)
                if before is None:
                    continue
                locked = before["meta"].get("locked_fields", [])
                update: dict[str, Any] = {
                    "meta": run.meta.model_copy(
                        update={**lock_state(before["meta"]), "origin": before["meta"]["origin"]}
                        if locked
                        else {"locked_fields": [], "agent_locked_fields": []}
                    )
                }
                if "kind" in locked or run.containment_id in kinds:
                    update["kind"] = before["kind"]
                new_runs[i] = run.model_copy(update=update)
        payload = RoutingPayload(
            routing_graph_revision=graph.revision if graph else previous.routing_graph_revision,
            risers=list(risers.values()),
            routes=new_routes,
            containments=new_runs,
            riser_candidates=previous.riser_candidates,
        )
        baseline = without_agent_locks(previous, _META_SECTIONS) if actor == "agent" else None
        extra: list[Issue] = []
        if actor == "agent":  # kỹ sư vẫn phải xác nhận trục
            extra = self._unconfirmed_risers(new_routes)
        if actor == "engineer":
            alive = {c.containment_id for c in new_runs}
            lost = [
                c
                for c in previous.containments
                if c.containment_id not in alive and c.meta.locked_fields
            ]
            if lost:
                notes.append(
                    f"{len(lost)} ống/máng kỹ sư đã khóa loại không còn sau khi đi lại tuyến"
                )
            gone = {c.containment_id for c in lost}
            baseline = previous.model_copy(
                update={
                    "routes": [
                        r
                        for r in previous.routes
                        if r.route_id not in touched and r.route_id in routes
                    ],
                    "containments": [
                        c for c in previous.containments if c.containment_id not in touched | gone
                    ],
                }
            )
        stamped = self.stamp(payload, previous, version, actor, edited=True)
        request_id = (
            "modify:"
            + canonical_hash(
                {
                    "base": expected_version,
                    "actor": actor,
                    "ops": [o.model_dump(mode="json") for o in ops],
                    **({"replace": replace} if replace else {}),
                }
            )[:40]
        )
        saved = self._save(stamped, previous, latest, request_id, actor, extra, baseline, graph)
        output = ModifyDraftOutput(
            plan_id=saved.plan_id,
            version=saved.version,
            validation=saved.validation,
            diff=saved.diff,
        )
        return output, notes

    @staticmethod
    def _put_back(
        replace: Mapping[str, Mapping[str, Any]],
        routes: dict[str, dict[str, Any]],
        runs: dict[str, dict[str, Any]],
        risers: dict[str, RiserCandidate],
        rerouted: set[OwnerKey],
        kinds: dict[str, str],
    ) -> None:
        """Hoàn tác: đặt lại trục, stops, điểm đi qua của tuyến rồi đi lại đúng các tuyến đó."""
        for key, value in replace.get("risers", {}).items():
            if value is None:
                risers.pop(key, None)
            else:
                risers[key] = RiserCandidate.model_validate(value)
        for key, value in replace.get("routes", {}).items():
            if value is None:
                routes.pop(key, None)
            else:
                routes[key] = copy.deepcopy(value)
                rerouted.add((value["owner_type"], value["owner_id"]))
        for key, value in replace.get("containments", {}).items():
            if value is not None and key in runs:
                runs[key] = copy.deepcopy(value)
                kinds[key] = str(value["kind"])

    # --- M24, M25: đặt trục đứng bằng tay --------------------------------------------------------------

    def place_riser(self, request: PlaceRiserInput, actor: Actor = "engineer") -> PlaceRiserOutput:
        """Kiểm tra điểm vừa chọn, đi lại cáp trục qua đó và (trừ ``dry_run``) lưu version mới.

        Mọi feeder nối hai tầng và mọi mạch có thiết bị khác tầng với tủ dùng trục này và khóa
        ``riser_id``, kể cả tuyến lượt trước không đi được. Tuyến khác giữ đường, ống/máng gom lại (M36).
        Điểm không đạt, còn feeder không đi được, hoặc mạch đang có tuyến bị mất
        tuyến thì không lưu.
        """
        latest = self.latest()
        previous = self.payload_of(latest)
        if latest is None or previous is None or int(latest["version"]) != request.expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi sửa",
                {"current_version": latest["version"] if latest else None},
            )
        storey_of = {p.panel_id: p.storey_id for p in self.tools.panels}
        crossing = [f for f in self.tools.feeders if crosses_storeys(f, storey_of)]
        crossing_ids = set(self.tools.crossing())
        owners = {("feeder", f.feeder_id) for f in crossing}
        owners |= {("circuit", c) for c in crossing_ids}
        old = [r for r in previous.routes if (r.owner_type, r.owner_id) in owners]
        if actor == "agent" and any(engineer_locked(r.meta, RISER_LOCK) for r in old):
            raise LockConflict("Trục đứng đã được kỹ sư khóa", {"path": RISER_LOCK})
        check = self.tools.check_riser_point(request.x_m, request.y_m)
        check = check.model_copy(
            update={
                "current_feeder_length_m": round(sum(r.length_total_m for r in old), 3)
                if old
                else None
            }
        )
        riser = check.riser
        if riser is None:
            return self._riser_result(check, request)
        # chỉ cáp nối hai tầng (và mạch trước đây chưa có tuyến) đi lại; tuyến khác giữ đường
        have = {owner_key(r) for r in previous.routes}
        circuits = routable_circuits(self.tools.circuits)
        reasons = dict.fromkeys(owners, EDITED)
        reasons |= {k: NEW for c in circuits if (k := ("circuit", c.circuit_id)) not in have}
        reasons |= {
            k: NEW
            for f in self.tools.feeders
            if (k := ("feeder", f.feeder_id)) not in have | owners
        }
        result, graph = self._partial(
            previous.routes,
            reasons,
            dict.fromkeys((f.feeder_id for f in crossing), riser.riser_id),
            dict.fromkeys(crossing_ids, riser.riser_id),
            {**{r.riser_id: r for r in previous.risers}, riser.riser_id: riser},
            locked_orders(circuits, previous.routes),
        )
        got = list(result.routes)
        failed = [
            i
            for i in result.issues
            if i.severity == Severity.ERROR
            and (
                (i.entity_type == "feeder" and ("feeder", i.entity_id) in owners)
                or (i.entity_type, i.entity_id) in have
            )
        ]
        vertical = [r for r in got if (r.owner_type, r.owner_id) in owners]
        if failed or not vertical:
            message = "; ".join(i.message for i in failed) or "không có cáp trục nào nối hai tầng"
            problem = RiserProblem(reason="no_route", message=message)
            check = check.model_copy(update={"fits": False, "riser": None, "problem": problem})
            return self._riser_result(check, request)
        check = check.model_copy(
            update={
                "feeder_length_m": round(sum(r.length_total_m for r in vertical), 3),
                # có tuyến trước đây chưa đi được thì tổng cũ và mới không so được với nhau
                "current_feeder_length_m": check.current_feeder_length_m
                if {r.route_id for r in vertical} == {r.route_id for r in old}
                else None,
            }
        )
        if request.dry_run:
            return PlaceRiserOutput(check=check)

        fresh = {r.route_id for r in got}
        replaced = {r.route_id for r in old} | fresh
        metas = {r.route_id: r.meta for r in previous.routes if r.route_id in replaced}
        through = {r.route_id for r in vertical}
        for i, route in enumerate(got):
            before = metas.get(route.route_id)
            meta = route.meta.model_copy(update=lock_state(before or {}))
            if route.route_id in through:
                meta = self._riser_locked(meta, actor)
            elif before is not None and before.locked_fields:
                meta = meta.model_copy(update={"origin": before.origin})
            got[i] = route.model_copy(update={"meta": meta})
        payload = previous.model_copy(
            update={
                "routing_graph_revision": graph.revision,
                "risers": [riser],
                "routes": got,
                "containments": self._keep_locked_kinds(result.containments, previous),
            }
        )
        stamped = self.stamp(payload, previous, request.expected_version + 1, actor, edited=True)
        alive = {c.containment_id for c in stamped.containments}
        baseline = previous.model_copy(
            update={
                "routes": [r for r in previous.routes if r.route_id not in replaced],
                "containments": [c for c in previous.containments if c.containment_id in alive],
            }
        )
        request_id = f"modify:riser:{request.expected_version}:{riser.riser_id}"
        extra = self._unconfirmed_risers(stamped.routes) if actor == "agent" else []
        saved = self._save(stamped, previous, latest, request_id, actor, extra, baseline, graph)
        return PlaceRiserOutput(
            check=check, saved=True, plan_id=saved.plan_id, version=saved.version
        )

    @staticmethod
    def _riser_result(check: RiserCheck, request: PlaceRiserInput) -> PlaceRiserOutput:
        """Điểm không đạt: ``dry_run`` trả lý do, lưu thì từ chối."""
        if not request.dry_run and check.problem is not None:
            raise ValueError(f"Không đặt được trục ở đây: {check.problem.message}")
        return PlaceRiserOutput(check=check)

    def _apply(
        self,
        op: DraftOperation,
        routes: dict[str, dict[str, Any]],
        runs: dict[str, dict[str, Any]],
        risers: dict[str, RiserCandidate],
        actor: Actor,
        rerouted: set[OwnerKey],
        kinds: dict[str, str],
    ) -> None:
        if op.entity_type not in ("route", "containment"):
            raise ValueError("entity_type hợp lệ: route, containment")
        items = routes if op.entity_type == "route" else runs
        target = items.get(op.entity_id or "")
        if target is None:
            # route cũng tìm được theo owner_id (circuit_id/feeder_id)
            target = (
                next((r for r in routes.values() if r["owner_id"] == op.entity_id), None)
                if op.entity_type == "route"
                else None
            )
        if target is None:
            raise ValueError(f"Không có {op.entity_type} {op.entity_id} trong draft")
        path = op.path or ""
        if op.op in ("lock", "unlock"):
            locks = lock_op_update(target["meta"], op.op, path, actor)
            if locks is None:
                raise LockConflict(AGENT_LOCK_REFUSAL, {"entity_id": op.entity_id})
            target["meta"].update(locks)
            return
        if op.op != "set":
            raise ValueError(
                f"Thao tác {op.op} không hỗ trợ cho routing (chỉ set/lock/unlock; §12.4)"
            )
        if actor == "agent" and engineer_locked(target["meta"], path):
            raise LockConflict(
                f"Trường {path} của {op.entity_type} {op.entity_id} đã được kỹ sư khóa",
                {"entity_id": op.entity_id, "path": path},
            )
        if op.entity_type == "containment":
            if path != "kind" or op.value not in _KINDS:
                raise ValueError(f"Containment chỉ sửa được kind ∈ {', '.join(_KINDS)}")
            target["kind"] = op.value
            kinds[target["containment_id"]] = str(op.value)
        else:
            if path not in _ROUTE_PATHS:
                raise ValueError(
                    "Route chỉ sửa được riser_id, stops, via_points; sửa tọa độ đoạn không hỗ trợ"
                )
            owner = target["owner_type"]
            if path == "riser_id":
                riser_id = op.value
                if owner == "circuit" and (target["riser_id"] is None or riser_id is None):
                    raise ValueError(
                        "riser_id của mạch nhánh chỉ đổi được khi mạch có thiết bị khác tầng với tủ"
                    )
                if riser_id is not None:
                    if not isinstance(riser_id, str):
                        raise ValueError("riser_id phải là chuỗi")
                    if riser_id not in risers:
                        candidates, _ = self.tools._candidates(None)
                        found = next((c for c in candidates if c.riser_id == riser_id), None)
                        if found is None:
                            raise ValueError(
                                f"riser_id '{riser_id}' không có trong routing_list_riser_candidates"
                            )
                        risers[riser_id] = found
                target["riser_id"] = riser_id
            elif owner != "circuit":
                raise ValueError(f"{path} chỉ hỗ trợ route mạch nhánh (MVP)")
            elif path == "stops":
                if not isinstance(op.value, list) or not all(isinstance(v, str) for v in op.value):
                    raise ValueError("stops phải là danh sách device_id")
                target["stops"] = list(op.value)
            else:
                points = _POINTS.validate_python(op.value or [])
                target["via_points"] = [p.model_dump(mode="json") for p in points]
            rerouted.add((owner, target["owner_id"]))
        if actor != "system":
            target["meta"].update(lock_update(target["meta"], [path], actor))

    def _reroute(
        self, routes: list[Route], risers: dict[str, RiserCandidate], edited: set[OwnerKey]
    ) -> tuple[
        list[Route], list[ContainmentRun], dict[str, RiserCandidate], list[str], RoutingGraph
    ]:
        """Đi lại tuyến vừa sửa theo stops/via/trục của nó; tuyến khác giữ đường. Gom lại ống/máng."""
        known = {("circuit", c.circuit_id) for c in self.tools.circuits}
        known |= {("feeder", f.feeder_id) for f in self.tools.feeders}
        missing = [r.owner_id for r in routes if owner_key(r) not in known]
        if missing:
            raise ValueError(f"Tuyến không có trong phương án tủ đang dùng: {missing}")
        riser_of = {owner_key(r): r.riser_id for r in routes}
        result, graph = self._partial(
            routes,
            dict.fromkeys(edited, EDITED),
            {k[1]: v for k, v in riser_of.items() if k[0] == "feeder"},
            {k[1]: v for k, v in riser_of.items() if k[0] == "circuit" and v is not None},
            risers,
            {
                r.owner_id: (list(r.stops), list(r.via_points))
                for r in routes
                if r.owner_type == "circuit"
            },
            only={owner_key(r) for r in routes},
        )
        used = {r.riser_id for r in result.routes if r.riser_id}
        if used:
            risers = {k: v for k, v in risers.items() if k in used}
        failed = [i for i in result.issues if i.severity == Severity.ERROR]
        if failed:
            raise ValueError("Không tính lại được tuyến: " + "; ".join(i.message for i in failed))
        notes = [n for r in result.routes if owner_key(r) in result.reasons for n in r.meta.notes]
        return result.routes, result.containments, risers, notes, graph

    def _partial(
        self,
        previous: Sequence[Route],
        reasons: Mapping[OwnerKey, str],
        feeder_risers: Mapping[str, str | None],
        circuit_risers: Mapping[str, str],
        risers: Mapping[str, RiserCandidate],
        fixed: Mapping[str, FixedOrder],
        only: Collection[OwnerKey] | None = None,
    ) -> tuple[PartialRouting, RoutingGraph]:
        """Đi lại các tuyến trong ``reasons`` trên đồ thị có đường lưới của các tuyến còn lại."""
        used = {r.riser_id for r in previous if owner_key(r) not in reasons}
        used |= {*feeder_risers.values(), *circuit_risers.values()}
        graph = self.tools.graph(
            [risers[r] for r in sorted(x for x in used if x) if r in risers],
            kept_points(previous, reasons),
        )
        result = reroute(
            graph,
            feeders=self.tools.feeders,
            circuits=self.tools.circuits,
            devices=self.tools.devices,
            parameters=list(self.tools.snapshot.parameters.values()),
            previous=previous,
            reasons=reasons,
            feeder_risers=feeder_risers,
            circuit_risers=circuit_risers,
            risers=risers,
            fixed=fixed,
            only=only,
        )
        return result, graph


def routing_draft_page(
    latest: Mapping[str, Any] | None,
    section: str | None = None,
    offset: int = 0,
    limit: int = 50,
    entity_ids: list[str] | None = None,
) -> ToolResult[GetDraftOutput]:
    """Trang của draft routing ``latest`` (dùng cho ``routing_get_draft`` và tool của host, M06):
    chỉ đọc revision, không cần IFC."""
    name = section or "routes"
    if name not in ROUTING_DRAFT_SECTIONS:
        raise ValueError(f"section hợp lệ: {', '.join(ROUTING_DRAFT_SECTIONS)}")
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("offset ≥ 0; limit 1..200")
    payload = RoutingDraftService.payload_of(latest)
    rows: list[dict[str, Any]] = (
        [e.model_dump(mode="json") for e in getattr(payload, name)] if payload else []
    )
    if entity_ids is not None:
        wanted = set(entity_ids)
        key = ENTITY_SECTIONS.get(name, ("riser", "riser_id"))[1]
        rows = [r for r in rows if r.get(key) in wanted or r.get("owner_id") in wanted]
    validation = ValidationReport.model_validate(latest["validation"]) if latest else None
    severities: dict[str, int] = {}
    for issue in validation.issues if validation else []:
        severities[issue.severity] = severities.get(issue.severity, 0) + 1
    summary: dict[str, JsonValue] = {
        s: len(getattr(payload, s)) if payload else 0 for s in ROUTING_DRAFT_SECTIONS
    }
    summary["length_total_m"] = (
        round(sum(r.length_total_m for r in payload.routes), 3) if payload else 0
    )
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
