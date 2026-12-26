"""Fake Supabase client trong bộ nhớ cho unit test (không mạng).

Mô phỏng tập con PostgREST mà ``database/`` dùng (``table().select/insert/update/upsert``, bộ lọc,
``order``, ``limit``, ``range``) và các RPC runtime của migration
``20261201000000_runtime_schema.sql``. Logic conflict/idempotent viết lại bằng Python, giữ cùng
ngữ nghĩa với SQL; test integration (marker ``cloud``) kiểm chứng bản SQL thật.
"""

from __future__ import annotations

import copy
import itertools
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

STAGE_ORDER = ["questionnaire", "devices", "panels", "routing", "sizing", "export"]
# service_role không có quyền DELETE trên bảng runtime/lịch sử (migration F001).
NO_DELETE = {
    "project_state",
    "stage_states",
    "design_contexts",
    "design_revisions",
    "artifacts",
    "change_proposals",
    "pipeline_events",
    "agent_turns",
    "questionnaire_revisions",
    "project_custom_devices",
    "stage_sessions",
    "questionnaire_drafts",
    "design_change_sets",
    "design_approvals",
    "agent_conversations",
    "agent_messages",
    "agent_runs",
    "agent_steps",
}
ID_TABLES = {
    "projects",
    "project_files",
    "design_revisions",
    "artifacts",
    "change_proposals",
    "design_approvals",
    "agent_conversations",
}

# Giá trị mặc định cột (DEFAULT trong migration).
DEFAULTS: dict[str, dict[str, Any]] = {
    "change_proposals": {
        "status": "pending",
        "decided_at": None,
        "consumed_run_id": None,
        "consumed_at": None,
        "candidate": None,
        "situation_hash": None,
        "explanation": None,
        "replaced_by": None,
    },
    "artifacts": {"status": "pending", "file_id": None, "content_hash": None, "error": None},
    "project_files": {"status": "pending", "bucket": "ifc-files"},
}


class FakeAPIError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def now() -> str:
    return datetime.now(UTC).isoformat()


def later(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


@dataclass
class Response:
    data: Any


@dataclass
class Query:
    db: FakeSupabase
    table_name: str
    action: str = "select"
    values: Any = None
    filters: list[tuple[str, str, Any]] = field(default_factory=list)
    orders: list[tuple[str, bool]] = field(default_factory=list)
    limit_n: int | None = None
    offset: int = 0
    single_row: bool = False
    on_conflict: str | None = None
    ignore_duplicates: bool = False

    # --- builders ----------------------------------------------------------
    def select(self, *_columns: str) -> Query:
        self.action = "select"
        return self

    def insert(self, values: Any) -> Query:
        self.action, self.values = "insert", values
        return self

    def upsert(self, values: Any, on_conflict: str = "", ignore_duplicates: bool = False) -> Query:
        self.action, self.values = "upsert", values
        self.on_conflict, self.ignore_duplicates = on_conflict, ignore_duplicates
        return self

    def update(self, values: dict[str, Any]) -> Query:
        self.action, self.values = "update", values
        return self

    def delete(self) -> Query:
        self.action = "delete"
        return self

    def eq(self, column: str, value: Any) -> Query:
        self.filters.append((column, "eq", value))
        return self

    def neq(self, column: str, value: Any) -> Query:
        self.filters.append((column, "neq", value))
        return self

    def in_(self, column: str, values: list[Any]) -> Query:
        self.filters.append((column, "in", list(values)))
        return self

    def like(self, column: str, pattern: str) -> Query:
        self.filters.append((column, "like", pattern))
        return self

    def is_(self, column: str, value: str) -> Query:
        self.filters.append((column, "is", value))
        return self

    def filter(self, column: str, operator: str, value: Any) -> Query:
        self.filters.append((column, operator, value))
        return self

    def order(self, column: str, desc: bool = False) -> Query:
        self.orders.append((column, desc))
        return self

    def limit(self, n: int) -> Query:
        self.limit_n = n
        return self

    def range(self, start: int, end: int) -> Query:
        self.offset, self.limit_n = start, end - start + 1
        return self

    def single(self) -> Query:
        self.single_row = True
        return self

    # --- execution ---------------------------------------------------------
    def _match(self, row: dict[str, Any]) -> bool:
        for column, op, value in self.filters:
            current = row.get(column)
            if op == "eq" and str(current) != str(value) and current != value:
                return False
            if op == "neq" and (current == value or str(current) == str(value)):
                return False
            if op == "in" and current not in value and str(current) not in map(str, value):
                return False
            if op == "like" and not str(current or "").startswith(value.rstrip("%")):
                return False
            if op == "is" and value == "null" and current is not None:
                return False
            if op == "not.is" and value == "null" and current is None:
                return False
        return True

    def execute(self) -> Response:
        rows = self.db.tables.setdefault(self.table_name, [])
        if self.action == "insert":
            items = self.values if isinstance(self.values, list) else [self.values]
            return Response([self.db.insert_row(self.table_name, item) for item in items])
        if self.action == "upsert":
            items = self.values if isinstance(self.values, list) else [self.values]
            keys = [k.strip() for k in (self.on_conflict or "").split(",") if k.strip()]
            out = []
            for item in items:
                existing = next(
                    (r for r in rows if keys and all(r.get(k) == item.get(k) for k in keys)), None
                )
                if existing is None:
                    out.append(self.db.insert_row(self.table_name, item))
                elif not self.ignore_duplicates:
                    existing.update(copy.deepcopy(item))
                    out.append(copy.deepcopy(existing))
            return Response(out)
        matched = [row for row in rows if self._match(row)]
        if self.action == "update":
            for row in matched:
                self.db.check_update(self.table_name, row, self.values)
                row.update(copy.deepcopy(self.values))
            return Response(copy.deepcopy(matched))
        if self.action == "delete":
            if self.table_name in NO_DELETE:
                raise FakeAPIError("42501", f"permission denied for table {self.table_name}")
            self.db.tables[self.table_name] = [r for r in rows if r not in matched]
            return Response(copy.deepcopy(matched))
        for column, desc in reversed(self.orders):
            matched.sort(key=lambda r: (r.get(column) is None, r.get(column)), reverse=desc)
        matched = matched[self.offset :]
        if self.limit_n is not None:
            matched = matched[: self.limit_n]
        data = copy.deepcopy(matched)
        if self.single_row:
            if len(data) != 1:
                raise FakeAPIError("PGRST116", "expected a single row")
            return Response(data[0])
        return Response(data)


class FakeBucket:
    def __init__(self, store: dict[str, bytes]):
        self.store = store

    def upload(self, path: str, data: bytes, options: dict[str, str] | None = None) -> Any:
        upsert = str((options or {}).get("upsert", "false")).lower() == "true"
        if path in self.store and not upsert:
            raise FakeAPIError("409", "The resource already exists (Duplicate)")
        self.store[path] = bytes(data)
        return {"Key": path}

    def download(self, path: str) -> bytes:
        if path not in self.store:
            raise FakeAPIError("404", "Object not found")
        return self.store[path]

    def list(self, prefix: str = "") -> list[dict[str, Any]]:
        prefix = prefix.rstrip("/") + "/" if prefix else ""
        names: dict[str, dict[str, Any]] = {}
        for path in self.store:
            if path.startswith(prefix):
                head, _, rest = path[len(prefix) :].partition("/")
                names[head] = {"name": head, "id": None if rest else path}
        return list(names.values())

    def remove(self, paths: list[str]) -> list[dict[str, Any]]:
        for path in paths:
            self.store.pop(path, None)
        return [{"name": path} for path in paths]


@dataclass
class _Bucket:
    id: str


class FakeStorage:
    def __init__(self) -> None:
        self.buckets: dict[str, dict[str, bytes]] = {
            name: {} for name in ("ifc-files", "artifacts", "playbook-snapshots")
        }

    def from_(self, bucket: str) -> FakeBucket:
        if bucket not in self.buckets:
            raise FakeAPIError("404", "Bucket not found")
        return FakeBucket(self.buckets[bucket])

    def list_buckets(self) -> list[_Bucket]:
        return [_Bucket(name) for name in self.buckets]


class _RpcCall:
    def __init__(self, result: Any):
        self.result = result

    def execute(self) -> Response:
        return Response(copy.deepcopy(self.result))


def conflict(code: str, **details: Any) -> dict[str, Any]:
    return {"conflict": {"code": code, **details}}


class FakeSupabase:
    """``client`` giả: ``table()``, ``rpc()``, ``storage``."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self.storage = FakeStorage()
        self._ids = itertools.count(1)
        self.rpc_calls: list[str] = []

    # --- tables ------------------------------------------------------------
    def table(self, name: str) -> Query:
        return Query(self, name)

    def insert_row(self, table: str, item: dict[str, Any]) -> dict[str, Any]:
        row = {**copy.deepcopy(DEFAULTS.get(table, {})), **copy.deepcopy(item)}
        if table in ID_TABLES:
            row.setdefault("id", str(uuid.uuid4()))
        if table == "agent_turns":  # bigint identity
            row["id"] = next(self._ids)
        row.setdefault("created_at", now())
        self.tables.setdefault(table, []).append(row)
        return copy.deepcopy(row)

    def check_update(self, table: str, row: dict[str, Any], values: dict[str, Any]) -> None:
        if table == "change_proposals":  # trigger change_proposals_guard
            old, new = row["status"], values.get("status", row["status"])
            onward = {"found": {"pending", "outdated"}, "pending": {"accepted", "rejected", "kept"}}
            onward["pending"] |= {"replaced", "outdated", "note"}
            if new != old and new not in onward.get(old, set()):
                raise FakeAPIError("P0001", f"proposal đã {row['status']} không thể đổi trạng thái")
            if {"candidate", "situation_hash"} & set(values):
                raise FakeAPIError("P0001", "không sửa được phương án của đề xuất")
            if (new in {"found", "pending"}) != (
                values.get("decided_at", row["decided_at"]) is None
            ):
                raise FakeAPIError("23514", "change_proposals_decided_check")
            if new == "pending" and old != "pending":
                same = self._rows(table, situation_hash=row.get("situation_hash"), status="pending")
                if any(r["project_id"] == row["project_id"] for r in same):
                    raise FakeAPIError("23505", "change_proposals_one_pending")
            if row.get("consumed_at") is not None and "consumed_at" in values:
                raise FakeAPIError("P0001", "feedback của proposal đã được dùng")
            if values.get("consumed_at") is not None and row["status"] != "accepted":
                raise FakeAPIError("23514", "chỉ proposal accepted mới được đánh dấu đã dùng")
        if table == "design_revisions":
            allowed = {"review_status", "reviewed_by", "reviewed_at", "applied_at"}
            if set(values) - allowed:
                raise FakeAPIError("P0001", "design_revisions là bất biến")
            if (
                row["review_status"] in {"approved", "rejected", "superseded"}
                and values.get("review_status", row["review_status"]) != row["review_status"]
            ):
                raise FakeAPIError("P0001", "không đổi review_status")

    def _rows(self, table: str, **match: Any) -> list[dict[str, Any]]:
        return [
            r
            for r in self.tables.get(table, [])
            if all(str(r.get(k)) == str(v) for k, v in match.items())
        ]

    def _stage(self, project_id: str, stage: str) -> dict[str, Any] | None:
        rows = self._rows("stage_states", project_id=project_id, stage=stage)
        return rows[0] if rows else None

    def _ensure_stage(self, project_id: str, stage: str) -> dict[str, Any]:
        row = self._stage(project_id, stage)
        if row is None:
            row = self.insert_row(
                "stage_states",
                {
                    "project_id": project_id,
                    "stage": stage,
                    "status": "not_started",
                    "draft_plan_id": None,
                    "draft_version": None,
                    "approved_plan_id": None,
                    "approved_version": None,
                    "agreed_version": None,
                    "stale_reason": None,
                },
            )
            row = self._stage(project_id, stage)
        assert row is not None
        return row

    # --- rpc ---------------------------------------------------------------
    def rpc(self, name: str, params: dict[str, Any]) -> _RpcCall:
        self.rpc_calls.append(name)
        handler = getattr(self, f"_rpc_{name}", None)
        if handler is None:
            raise FakeAPIError("PGRST202", f"function {name} not found")
        return _RpcCall(handler(**copy.deepcopy(params)))

    def _rpc_project_state_save(self, p_project_id, p_expected_revision, p_patch):
        allowed = {
            "phase",
            "architecture_file_id",
            "model_revision",
            "questionnaire_revision",
            "supply_profile_id",
            "last_error",
        }
        unknown = set(p_patch) - allowed
        if unknown:
            return conflict("INVALID_TOOL_CALL", reason="unknown_field", field=sorted(unknown)[0])
        rows = self._rows("project_state", project_id=p_project_id)
        if not rows:
            if (p_expected_revision or 0) != 0:
                return conflict("VERSION_CONFLICT", current_revision=0)
            for key in ("architecture_file_id", "model_revision"):
                if not p_patch.get(key):
                    raise FakeAPIError("23502", f"null value in column {key}")
            row = self.insert_row(
                "project_state",
                {
                    "project_id": p_project_id,
                    "state_revision": 1,
                    "phase": p_patch.get("phase") or "IFC_LOADED",
                    "architecture_file_id": p_patch["architecture_file_id"],
                    "model_revision": p_patch["model_revision"],
                    "questionnaire_revision": p_patch.get("questionnaire_revision"),
                    "supply_profile_id": p_patch.get("supply_profile_id"),
                    "last_error": p_patch.get("last_error"),
                },
            )
            for stage in STAGE_ORDER:
                self._ensure_stage(p_project_id, stage)
            return {"status": "created", "row": row}
        row = rows[0]
        if p_expected_revision != row["state_revision"]:
            return conflict("VERSION_CONFLICT", current_revision=row["state_revision"])
        row.update(p_patch)
        row["state_revision"] += 1
        row["updated_at"] = now()
        return {"status": "updated", "row": copy.deepcopy(row)}

    def _latest(self, project_id: str, stage: str) -> dict[str, Any] | None:
        rows = self._rows("design_revisions", project_id=project_id, stage=stage)
        return max(rows, key=lambda r: r["version"]) if rows else None

    def _rpc_stage_advance(self, p_project_id, p_stage, p_version, p_current_stage):
        """M33 (migration 20261227000000_agreed_version.sql)."""
        if p_current_stage not in {"questionnaire", "devices", "panels", "routing", "sizing"}:
            return conflict("INVALID_TOOL_CALL", reason="unknown_stage")
        if p_version is not None:
            state = self._stage(p_project_id, p_stage)
            if state is None or state.get("draft_version") is None:
                return conflict("INVALID_TRANSITION", reason="no_draft")
            if state["draft_version"] != p_version:
                return conflict(
                    "VERSION_CONFLICT",
                    reason="expected_version",
                    current_version=state["draft_version"],
                )
            state["agreed_version"] = p_version
        for row in self._rows("project_state", project_id=p_project_id):
            row["current_stage"] = p_current_stage
        return {"status": "ok", "current_stage": p_current_stage}

    # --- M02: stage_sessions (migration 20261222000000_stage_sessions.sql) -------------------

    def _open_session(self, project_id: str, stage: str) -> dict[str, Any] | None:
        for row in self._rows("stage_sessions", project_id=project_id, stage=stage):
            if row.get("closed_at") is None:
                return row
        return None

    def _rpc_stage_session_open(
        self,
        p_project_id,
        p_stage,
        p_run_id,
        p_playbook_revision,
        p_reconcile,
        p_feedback,
        p_expected_status,
    ):
        session = self._open_session(p_project_id, p_stage)
        state = self._stage(p_project_id, p_stage)
        if session is not None:
            return {
                "status": "existing",
                "session": copy.deepcopy(session),
                "stage_state": copy.deepcopy(state),
            }
        if state is None:
            return conflict("INVALID_TRANSITION", reason="no_stage_state")
        if state["status"] != p_expected_status:
            return conflict(
                "VERSION_CONFLICT", reason="stage_status_changed", status=state["status"]
            )
        if state["status"] in {"running", "applying"}:
            return conflict("INVALID_TRANSITION", reason="stage_busy", status=state["status"])
        session = self.insert_row(
            "stage_sessions",
            {
                "id": str(uuid.uuid4()),
                "project_id": p_project_id,
                "stage": p_stage,
                "run_id": p_run_id,
                "playbook_revision": p_playbook_revision,
                "reconcile": bool(p_reconcile),
                "feedback": p_feedback or "",
                "previous_status": state["status"],
                "baseline_draft_version": state.get("draft_version"),
                "opened_at": now(),
                "closed_at": None,
            },
        )
        state["status"] = "running"
        return {"status": "opened", "session": session, "stage_state": copy.deepcopy(state)}

    def _rpc_stage_session_close(self, p_session_id, p_action):
        if p_action not in {"submit", "cancel"}:
            return conflict("INVALID_TOOL_CALL", reason="unknown_action")
        rows = self._rows("stage_sessions", id=p_session_id)
        if not rows or rows[0].get("closed_at") is not None:
            return conflict("INVALID_TRANSITION", reason="no_open_session")
        session = rows[0]
        state = self._stage(session["project_id"], session["stage"])
        if state is None or state["status"] != "running":
            return conflict(
                "INVALID_TRANSITION",
                reason="stage_not_running",
                status=None if state is None else state["status"],
            )
        saved = (state.get("draft_version") or 0) > (session.get("baseline_draft_version") or 0)
        status = "in_review" if p_action == "submit" and saved else session["previous_status"]
        state["status"] = status
        session["closed_at"] = now()
        return {
            "status": status,
            "saved": saved,
            "session": copy.deepcopy(session),
            "stage_state": copy.deepcopy(state),
        }

    def _rpc_design_save_revision(self, p_project_id, p_stage, p_row, p_expected_version):
        if p_stage not in STAGE_ORDER:
            return conflict("INVALID_TOOL_CALL", reason="unknown_stage")
        review = p_row.get("review_status") or "pending_review"
        if review not in {"draft", "pending_review"}:
            return conflict("INVALID_TOOL_CALL", reason="invalid_review_status")
        if not p_row.get("request_id"):
            return conflict("INVALID_TOOL_CALL", reason="missing_request_id")
        existing = self._rows(
            "design_revisions",
            project_id=p_project_id,
            stage=p_stage,
            request_id=p_row["request_id"],
        )
        if existing:
            if existing[0]["payload_hash"] == p_row.get("payload_hash"):
                return {"status": "existing", "row": copy.deepcopy(existing[0])}
            return conflict(
                "VERSION_CONFLICT", reason="request_id_reused", version=existing[0]["version"]
            )
        latest = self._latest(p_project_id, p_stage)
        current = latest["version"] if latest else 0
        if (p_expected_version or 0) != current:
            return conflict("VERSION_CONFLICT", reason="expected_version", current_version=current)
        if latest:
            plan_id = latest["plan_id"]
            if p_row.get("plan_id") and str(p_row["plan_id"]) != str(plan_id):
                return conflict("VERSION_CONFLICT", reason="plan_id_mismatch", plan_id=plan_id)
        else:
            plan_id = p_row.get("plan_id") or str(uuid.uuid4())
        for row in self._rows("design_revisions", project_id=p_project_id, stage=p_stage):
            if row["review_status"] in {"draft", "pending_review"}:
                row["review_status"] = "superseded"
        saved = self.insert_row(
            "design_revisions",
            {
                "project_id": p_project_id,
                "stage": p_stage,
                "plan_id": str(plan_id),
                "version": current + 1,
                "parent_version": latest["version"] if latest else None,
                "restored_from": p_row.get("restored_from"),
                "request_id": p_row["request_id"],
                "payload": p_row["payload"],
                "payload_hash": p_row["payload_hash"],
                "schema_version": p_row["schema_version"],
                "source_refs": p_row["source_refs"],
                "validation": p_row["validation"],
                "diff": p_row["diff"],
                "design_reasons": p_row.get("design_reasons") or [],
                "created_by": p_row["created_by"],
                "review_status": review,
                "reviewed_by": None,
                "reviewed_at": None,
                "applied_at": None,
            },
        )
        state = self._ensure_stage(p_project_id, p_stage)
        state.update(draft_plan_id=saved["plan_id"], draft_version=saved["version"])
        return {"status": "created", "row": saved}

    def _rpc_design_save_batch(self, p_project_id, p_base, p_items, p_change_set):
        if not p_change_set.get("id"):
            return conflict("INVALID_TOOL_CALL", reason="missing_change_set_id")
        if not p_items:
            return conflict("INVALID_TOOL_CALL", reason="empty_batch")
        found = self._rows("design_change_sets", id=p_change_set["id"])
        if found:
            if str(found[0]["project_id"]) != str(p_project_id):
                return conflict("INVALID_TOOL_CALL", reason="change_set_id_reused")
            return {"status": "existing", "change_set": copy.deepcopy(found[0]), "rows": []}
        project = (self._rows("project_state", project_id=p_project_id) or [{}])[0]
        for key, stage in (
            ("model_revision", "model"),
            ("questionnaire_revision", "questionnaire"),
        ):
            if key in p_base and p_base[key] != project.get(key):
                return conflict("VERSION_CONFLICT", reason="source_changed", stage=stage)
        for stage, version in (p_base.get("versions") or {}).items():
            current = (self._stage(p_project_id, stage) or {}).get("draft_version") or 0
            if current != (version or 0):
                return conflict(
                    "VERSION_CONFLICT",
                    reason="source_changed",
                    stage=stage,
                    current_version=current,
                )
        undone = p_change_set.get("undo_of")
        if undone is not None:
            if not self._rows("design_change_sets", id=undone, project_id=p_project_id):
                return conflict("INVALID_TOOL_CALL", reason="unknown_change_set")
            if self._rows("design_change_sets", undo_of=undone):
                return conflict("INVALID_TRANSITION", reason="already_undone")
        if undone is not None or p_change_set["basis"] in {"recompute", "proposal"}:
            for item in p_items:
                state = self._stage(p_project_id, item["stage"])
                if state is not None and state["status"] in {"running", "applying"}:
                    return conflict("INVALID_TRANSITION", reason="stage_busy", stage=item["stage"])
        proposal = p_change_set.get("proposal_id")
        if proposal is not None and not self._rows(
            "change_proposals", id=proposal, project_id=p_project_id, status="pending"
        ):
            return conflict("INVALID_TRANSITION", reason="proposal_not_pending")
        before = copy.deepcopy(self.tables)
        saved = []
        for item in p_items:
            result = self._rpc_design_save_revision(
                p_project_id, item["stage"], item["row"], item["expected_version"]
            )
            if result.get("status") == "existing":
                result = conflict(
                    "VERSION_CONFLICT", reason="request_id_reused", stage=item["stage"]
                )
            if "conflict" in result:
                self.tables = before
                return result
            row = result["row"]
            saved.append({k: row[k] for k in ("stage", "plan_id", "version")})
        change_set = self.insert_row(
            "design_change_sets",
            {
                "seq": next(self._ids),
                "project_id": p_project_id,
                "undo_of": None,
                "request_message_id": None,
                **p_change_set,
            },
        )
        for row in self._rows("change_proposals", id=proposal) if proposal else []:
            row.update(status="accepted", decided_at=now())
        return {"status": "created", "change_set": change_set, "rows": saved}

    # --- M38: duyệt cuối (migration 20261229000000_design_approvals.sql) ------------------------

    def _approval(self, project_id, *statuses):
        rows = [
            r
            for r in self._rows("design_approvals", project_id=project_id)
            if r["status"] in statuses
        ]
        return max(rows, key=lambda r: r["seq"]) if rows else None

    def _rpc_design_finalize(
        self, p_project_id, p_bundle, p_reviewer, p_request_id, p_acknowledged
    ):
        reads = {
            "devices": (),
            "panels": ("devices",),
            "routing": ("devices", "panels"),
            "sizing": ("panels", "routing"),
        }
        for stage in reads:
            item = p_bundle.get(stage) or {}
            if not all(item.get(k) for k in ("plan_id", "version", "payload_hash")):
                return conflict("INVALID_TOOL_CALL", reason="incomplete_bundle", stage=stage)
        bundle = {
            stage: {k: p_bundle[stage][k] for k in ("plan_id", "version", "payload_hash")}
            for stage in reads
        }
        own = self._rows("design_approvals", project_id=p_project_id, request_id=p_request_id)
        if own and own[0]["bundle"] != bundle:
            return conflict("INVALID_TOOL_CALL", reason="request_id_reused")
        found = own[0] if own and own[0]["status"] != "failed" else None
        found = found or self._approval(p_project_id, "applying", "applied")
        if found is not None and found["bundle"] == bundle:
            return {"status": "existing", "approval": copy.deepcopy(found)}
        if found is not None and found["status"] == "applying":
            return conflict("INVALID_TRANSITION", reason="finalize_in_progress")
        targets = {}
        for stage, item in bundle.items():
            rows = self._rows(
                "design_revisions",
                project_id=p_project_id,
                stage=stage,
                plan_id=item["plan_id"],
                version=item["version"],
            )
            state = self._stage(p_project_id, stage) or {"status": None, "draft_version": None}
            if (
                not rows
                or rows[0]["payload_hash"] != item["payload_hash"]
                or state["draft_version"] != item["version"]
            ):
                return conflict(
                    "VERSION_CONFLICT",
                    reason="not_latest_draft",
                    stage=stage,
                    current_version=state["draft_version"],
                )
            if state["status"] in {"running", "applying"}:
                return conflict(
                    "INVALID_TRANSITION", reason="stage_busy", stage=stage, status=state["status"]
                )
            targets[stage] = rows[0]
        projects = self._rows("project_state", project_id=p_project_id)
        if not projects:
            return conflict("STALE_SOURCE", reason="model_revision")
        failed = []
        for stage, target in targets.items():
            refs, validation = target["source_refs"], target["validation"]
            for key in ("model_revision", "questionnaire_revision"):
                if refs.get(key) != projects[0].get(key):
                    return conflict("STALE_SOURCE", reason=key, stage=stage)
            if refs.get("playbook_revision") != targets["devices"]["source_refs"].get(
                "playbook_revision"
            ):
                return conflict("STALE_SOURCE", reason="playbook_revision", stage=stage)
            for source in reads[stage]:
                if not any(
                    ref["stage"] == source
                    and str(ref["plan_id"]) == str(bundle[source]["plan_id"])
                    and ref["version"] == bundle[source]["version"]
                    for ref in refs.get("upstream") or []
                ):
                    return conflict("STALE_SOURCE", reason="upstream", stage=stage, source=source)
            if self._stage(p_project_id, stage)["status"] == "stale":
                return conflict("STALE_SOURCE", reason="needs_update", stage=stage)
            if validation.get("validated_payload_hash") != target["payload_hash"]:
                return conflict("STALE_SOURCE", reason="validation_hash_mismatch", stage=stage)
            if not validation.get("valid"):
                issues = validation.get("issues") or []
                errors = sum(i.get("severity") == "error" for i in issues)
                failed.append({"stage": stage, "errors": errors})
        if failed:
            return conflict("INVALID_TRANSITION", reason="validation_invalid", stages=failed)
        values = {
            "bundle": bundle,
            "reviewer": p_reviewer,
            "acknowledged": list(p_acknowledged or []),
            "status": "applying",
            "error": None,
            "finished_at": None,
        }
        if own:
            own[0].update(values)
            approval = own[0]
        else:
            row = {"project_id": p_project_id, "request_id": p_request_id, **values}
            self.insert_row("design_approvals", {"seq": next(self._ids), **row})
            approval = self._approval(p_project_id, "applying")
        for stage in reads:
            self._stage(p_project_id, stage).update(status="applying", stale_reason=None)
        return {"status": "created", "approval": copy.deepcopy(approval)}

    def _rpc_design_finalize_done(self, p_project_id, p_approval_id, p_files, p_error):
        rows = self._rows("design_approvals", project_id=p_project_id, id=p_approval_id)
        if not rows:
            return conflict("INVALID_TOOL_CALL", reason="unknown_approval")
        approval = rows[0]
        if approval["status"] == "applied":
            return {"status": "existing", "approval": copy.deepcopy(approval)}
        if approval["status"] != "applying":
            return conflict("INVALID_TRANSITION", reason="approval_closed")
        for stage, item in approval["bundle"].items():
            state = self._stage(p_project_id, stage)
            if p_error is None:
                for found in p_files.get(stage) or []:
                    key = {
                        "project_id": p_project_id,
                        "stage": stage,
                        "plan_id": item["plan_id"],
                        "version": item["version"],
                        "kind": found["kind"],
                        "file_id": found["file_id"],
                    }
                    values = {
                        "status": "ready",
                        "content_hash": found.get("content_hash"),
                        "error": None,
                    }
                    match = self._rows("artifacts", **key)
                    if match:
                        match[0].update(values)
                    else:
                        self.insert_row("artifacts", {**key, **values})
                [target] = self._rows(
                    "design_revisions",
                    project_id=p_project_id,
                    stage=stage,
                    version=item["version"],
                )
                if target["review_status"] != "approved":
                    target.update(
                        review_status="approved",
                        reviewed_by=approval["reviewer"],
                        reviewed_at=now(),
                        applied_at=now(),
                    )
                state.update(approved_plan_id=item["plan_id"], approved_version=item["version"])
            if state["status"] == "applying":
                same = state["draft_version"] == state["approved_version"]
                state["status"] = "approved" if same else "in_review"
        approval.update(
            status="applied" if p_error is None else "failed", error=p_error, finished_at=now()
        )
        return {"status": approval["status"], "approval": copy.deepcopy(approval)}

    # --- agent (M45) ---------------------------------------------------------
    def _agent_expire(self, project_id: str) -> None:
        for row in self._rows("agent_conversations", project_id=project_id, status="running"):
            if row["lease_until"] <= now():
                for run in self._rows("agent_runs", id=row["run_id"], status="running"):
                    run["status"] = "interrupted"
                row.update(status="interrupted", lease_until=None, cancel_requested=False,
                           last_finished_at=now())  # fmt: skip

    def _agent_turn(self, run_id: str) -> dict[str, Any] | None:
        return next(iter(self._rows("agent_conversations", run_id=run_id, status="running")), None)

    def _rpc_agent_turn_begin(
        self, p_project_id, p_conversation_id, p_run_id, p_message, p_lease_s, p_token_limit,
        p_stage, p_model,
    ):  # fmt: skip
        self._agent_expire(p_project_id)
        if self._rows("agent_conversations", project_id=p_project_id, status="running"):
            return conflict("AGENT_BUSY", reason="turn_running")
        if p_conversation_id is None:
            made = self.insert_row("agent_conversations", {
                "project_id": p_project_id, "status": "idle", "run_id": None, "lease_until": None,
                "cancel_requested": False, "used_tokens": 0, "token_limit": p_token_limit,
                "next_seq": 1, "last_outcome": None, "last_finished_at": None,
            })  # fmt: skip
            p_conversation_id = made["id"]
        rows = self._rows("agent_conversations", id=p_conversation_id, project_id=p_project_id)
        if not rows:
            return conflict("INVALID_TOOL_CALL", reason="unknown_conversation")
        row = rows[0]
        self._agent_say(row, p_run_id, p_message)
        self.insert_row("agent_runs", {
            "id": p_run_id, "project_id": p_project_id, "conversation_id": row["id"],
            "stage": p_stage, "model": p_model, "status": "running",
            "user_message": p_message.get("content") or "",
        })  # fmt: skip
        row.update(status="running", run_id=p_run_id, cancel_requested=False,
                   lease_until=later(p_lease_s))  # fmt: skip
        return {"conversation": copy.deepcopy(row)}

    def _agent_say(self, row, run_id, message):
        self.insert_row("agent_messages", {
            "conversation_id": row["id"], "project_id": row["project_id"], "seq": row["next_seq"],
            "run_id": run_id, "content": message,
        })  # fmt: skip
        row["next_seq"] += 1

    def _rpc_agent_turn_touch(self, p_run_id, p_lease_s):
        row = self._agent_turn(p_run_id)
        if row is None:
            return conflict("AGENT_TURN_LOST", reason="lease_lost")
        row["lease_until"] = later(p_lease_s)
        return {"conversation": copy.deepcopy(row)}

    def _rpc_agent_turn_append(self, p_run_id, p_message, p_tokens):
        row = self._agent_turn(p_run_id)
        if row is None:
            return conflict("AGENT_TURN_LOST", reason="lease_lost")
        if p_message is not None:
            self._agent_say(row, p_run_id, p_message)
        row["used_tokens"] += p_tokens or 0
        return {"conversation": copy.deepcopy(row), "seq": row["next_seq"] - 1}

    def _rpc_agent_turn_end(self, p_run_id, p_outcome):
        row = self._agent_turn(p_run_id)
        if row is None:
            return conflict("AGENT_TURN_LOST", reason="lease_lost")
        status = p_outcome["status"]
        row.update(status="interrupted" if status == "interrupted" else "idle", lease_until=None,
                   cancel_requested=False, last_outcome=p_outcome, last_finished_at=now())  # fmt: skip
        for run in self._rows("agent_runs", id=p_run_id):
            run.update(status=status, final_text=p_outcome["text"], error_code=p_outcome["code"])
        return {"conversation": copy.deepcopy(row)}

    def _rpc_agent_turn_cancel(self, p_project_id):
        self._agent_expire(p_project_id)
        rows = self._rows("agent_conversations", project_id=p_project_id, status="running")
        for row in rows:
            row["cancel_requested"] = True
        return {"running": bool(rows)}

    def _rpc_agent_set_limit(self, p_conversation_id, p_token_limit):
        for row in self._rows("agent_conversations", id=p_conversation_id):
            if p_token_limit >= row["used_tokens"]:
                row["token_limit"] = p_token_limit
                return {"conversation": copy.deepcopy(row)}
        return conflict("INVALID_TOOL_CALL", reason="bad_limit")

    def _rpc_context_register(self, p_project_id, p_stage, p_context):
        context_id = p_context.get("context_id")
        if not context_id:
            return conflict("INVALID_TOOL_CALL", reason="missing_context_id")
        rows = self._rows("design_contexts", project_id=p_project_id, stage=p_stage)
        existing = next((r for r in rows if r["context_id"] == context_id), None)
        if existing and (
            existing["snapshot"] != p_context.get("snapshot")
            or existing["source_refs"] != p_context.get("source_refs")
        ):
            return conflict("VERSION_CONFLICT", reason="context_id_reused")
        for row in rows:
            row["is_current"] = row["context_id"] == context_id
        if existing is None:
            saved = self.insert_row(
                "design_contexts",
                {
                    "project_id": p_project_id,
                    "stage": p_stage,
                    "context_id": context_id,
                    "snapshot": p_context["snapshot"],
                    "source_refs": p_context["source_refs"],
                    "is_current": True,
                },
            )
            return {"status": "created", "row": saved}
        return {"status": "existing", "row": copy.deepcopy(existing)}

    def _rpc_artifact_set(self, p_project_id, p_artifact):
        if p_artifact.get("id"):
            rows = self._rows("artifacts", project_id=p_project_id, id=p_artifact["id"])
            if not rows:
                return conflict("VERSION_CONFLICT", reason="artifact_not_found")
            for key in ("status", "file_id", "content_hash", "error"):
                if key in p_artifact:
                    rows[0][key] = p_artifact[key]
            return {"status": "updated", "row": copy.deepcopy(rows[0])}
        saved = self.insert_row(
            "artifacts",
            {
                "project_id": p_project_id,
                **{
                    k: p_artifact.get(k)
                    for k in ("stage", "plan_id", "version", "kind", "file_id", "content_hash")
                },
                "status": p_artifact.get("status") or "pending",
                "error": p_artifact.get("error"),
            },
        )
        return {"status": "created", "row": saved}

    # --- M04: questionnaire_drafts (migration 20261223000000_questionnaire_drafts.sql) ----------

    def _rpc_questionnaire_draft_save(
        self, p_project_id, p_expected_version, p_base_revision, p_model_revision, p_answers
    ):
        if not isinstance(p_answers, list):
            return conflict("INVALID_TOOL_CALL", reason="answers_not_array")
        rows = self._rows("questionnaire_drafts", project_id=p_project_id)
        if not rows:
            if (p_expected_version or 0) != 0:
                return conflict("VERSION_CONFLICT", current_version=0)
            row = self.insert_row(
                "questionnaire_drafts",
                {
                    "project_id": p_project_id,
                    "version": 1,
                    "base_revision": p_base_revision or 0,
                    "model_revision": p_model_revision,
                    "answers": p_answers,
                    "updated_at": now(),
                },
            )
            return {"status": "created", "draft": copy.deepcopy(row)}
        row = rows[0]
        if row["version"] != p_expected_version:
            return conflict("VERSION_CONFLICT", current_version=row["version"])
        row.update(
            version=row["version"] + 1,
            base_revision=p_base_revision or 0,
            model_revision=p_model_revision,
            answers=p_answers,
            updated_at=now(),
        )
        return {"status": "updated", "draft": copy.deepcopy(row)}

    def _rpc_questionnaire_save(self, p_project_id, p_expected_revision, p_submission, p_context):
        rows = self._rows("questionnaire_revisions", project_id=p_project_id)
        latest = max(rows, key=lambda r: r["revision"]) if rows else None
        current = latest["revision"] if latest else 0
        if (
            latest
            and latest["snapshot"]["submission"] == p_submission
            and p_expected_revision <= current
        ):
            return latest["snapshot"]
        if p_expected_revision != current:
            return {"conflict_revision": current}
        snapshot = {
            "questionnaire_revision": current + 1,
            "submission": p_submission,
            "context": p_context,
        }
        self.insert_row(
            "questionnaire_revisions",
            {"project_id": p_project_id, "revision": current + 1, "snapshot": snapshot},
        )
        return snapshot
