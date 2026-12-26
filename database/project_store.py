import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from postgrest.exceptions import APIError

from database.errors import raise_for_conflict
from supabase import Client


def ensure_project(client: Client, project_id: str, name: str) -> dict[str, Any]:
    """Tạo project với id cho trước; đã có thì trả project cũ (gửi lại cùng yêu cầu)."""

    def existing() -> list[dict[str, Any]]:
        return client.table("projects").select("*").eq("id", project_id).limit(1).execute().data

    if rows := existing():
        return rows[0]
    try:
        return client.table("projects").insert({"id": project_id, "name": name}).execute().data[0]
    except APIError:
        if rows := existing():  # hai yêu cầu cùng lúc: bên kia vừa tạo xong
            return rows[0]
        raise


def create_project(client: Client, name: str) -> dict[str, Any]:
    name = name.strip()
    if not name:
        raise ValueError("Tên project không được rỗng.")

    response = client.table("projects").insert({"name": name}).execute()
    return response.data[0]


def create_file_record(
    client: Client,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    response = client.table("project_files").insert(metadata).execute()
    return response.data[0]


def set_file_status(
    client: Client,
    file_id: str,
    status: str,
) -> None:
    if status not in {"pending", "ready", "failed"}:
        raise ValueError("Trạng thái file không hợp lệ.")

    (client.table("project_files").update({"status": status}).eq("id", file_id).execute())


def mark_ifc_loaded(client: Client, project_id: str) -> None:
    # TODO(F032): bỏ khi cột projects.phase bị xóa; nguồn sự thật là project_state.phase.
    (client.table("projects").update({"phase": "IFC_LOADED"}).eq("id", project_id).execute())


PROJECT_STATE_PATCH_FIELDS = frozenset(
    {
        "phase",
        "architecture_file_id",
        "model_revision",
        "questionnaire_revision",
        "supply_profile_id",
        "last_error",
    }
)


@dataclass(frozen=True)
class ProjectStateRecord:
    """Một dòng ``project_state`` (thay SQLite ``runtime_projects``)."""

    project_id: str
    state_revision: int
    phase: str
    architecture_file_id: str
    model_revision: str
    questionnaire_revision: int | None = None
    supply_profile_id: str | None = None
    last_error: dict[str, Any] | None = None
    current_stage: str | None = None  # phase đang làm (M33); None với project cũ

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "ProjectStateRecord":
        return cls(
            project_id=str(row["project_id"]),
            state_revision=int(row["state_revision"]),
            phase=row["phase"],
            architecture_file_id=str(row["architecture_file_id"]),
            model_revision=row["model_revision"],
            questionnaire_revision=row.get("questionnaire_revision"),
            supply_profile_id=row.get("supply_profile_id"),
            last_error=row.get("last_error"),
            current_stage=row.get("current_stage"),
        )


class ProjectStore:
    """``projects`` + ``project_state`` với optimistic concurrency (RPC ``project_state_save``)."""

    def __init__(self, client: Client):
        self.client = client

    def get_project(self, project_id: str) -> dict[str, Any]:
        rows = (
            self.client.table("projects")
            .select("id,name,created_at")
            .eq("id", project_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows:
            raise KeyError(project_id)
        return rows[0]

    def list_projects(self, limit: int = 200) -> list[dict[str, Any]]:
        """Danh sách project (§16.1 ``GET /projects``), mới nhất trước, kèm ``phase``."""
        projects = (
            self.client.table("projects")
            .select("id,name,created_at")
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
            .data
            or []
        )
        ids = [row["id"] for row in projects]
        states = (
            {
                str(row["project_id"]): row
                for row in self.client.table("project_state")
                .select("project_id,phase,last_error")
                .in_("project_id", ids)
                .execute()
                .data
                or []
            }
            if ids
            else {}
        )
        return [
            {
                "project_id": str(row["id"]),
                "name": row["name"],
                "created_at": row.get("created_at"),
                "phase": states.get(str(row["id"]), {}).get("phase"),
                "last_error": states.get(str(row["id"]), {}).get("last_error"),
            }
            for row in projects
        ]

    def get_state(self, project_id: str) -> ProjectStateRecord:
        rows = (
            self.client.table("project_state")
            .select("*")
            .eq("project_id", project_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows:
            raise KeyError(project_id)
        return ProjectStateRecord.from_row(rows[0])

    def create_state(
        self,
        project_id: str,
        *,
        architecture_file_id: str,
        model_revision: str,
        phase: str = "IFC_LOADED",
    ) -> ProjectStateRecord:
        """Tạo ``project_state`` (revision 1) và 6 dòng ``stage_states`` trong một transaction."""
        return self._save(
            project_id,
            0,
            {
                "phase": phase,
                "architecture_file_id": architecture_file_id,
                "model_revision": model_revision,
            },
        )

    def save_state(
        self, project_id: str, expected_revision: int, patch: dict[str, Any]
    ) -> ProjectStateRecord:
        """Cập nhật nếu ``state_revision`` khớp; sai → ``VersionConflict`` (``VERSION_CONFLICT``)."""
        unknown = set(patch) - PROJECT_STATE_PATCH_FIELDS
        if unknown:
            raise ValueError(f"Trường project_state không hợp lệ: {sorted(unknown)}")
        if expected_revision < 1:
            raise ValueError("expected_revision phải >= 1; dùng create_state() để tạo mới")
        return self._save(project_id, expected_revision, patch)

    def _save(
        self, project_id: str, expected_revision: int, patch: dict[str, Any]
    ) -> ProjectStateRecord:
        result = raise_for_conflict(
            self.client.rpc(
                "project_state_save",
                {
                    "p_project_id": project_id,
                    "p_expected_revision": expected_revision,
                    "p_patch": patch,
                },
            )
            .execute()
            .data,
            "Lưu project_state",
        )
        return ProjectStateRecord.from_row(result["row"])


def get_file_record(
    client: Client,
    project_id: str,
    file_id: str,
) -> dict[str, Any]:
    response = (
        client.table("project_files")
        .select("*")
        .eq("project_id", project_id)
        .eq("id", file_id)
        .single()
        .execute()
    )
    return response.data


@dataclass(frozen=True)
class ProjectSnapshot:
    plan_id: str
    plan_revision: str
    plan_status: str
    playbook_revision: str | None
    model: Any  # ifc_engine.reader.SpatialIndex (database không import ifc_engine)
    zones: dict[str, set[tuple[str, str]]]
    placements: list[dict]
    requirements: list[dict]
    scenarios: dict[str, list[str]]

    def room_ids(self, scope_type: str, scope_id: str) -> set[str]:
        if scope_type == "room" and scope_id in self.model.rooms:
            return {scope_id}
        if scope_type == "floor" and scope_id in self.model.floors:
            return {room for room, floor in self.model.rooms.items() if floor == scope_id}
        if scope_type == "zone" and scope_id in self.zones:
            return {room for room, _ in self.zones[scope_id]}
        raise ValueError(f"Unknown scope {scope_type}: {scope_id}")


def require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def read_snapshot(path: str | Path, model: Any) -> ProjectSnapshot:
    return snapshot_from_dict(json.loads(Path(path).read_text(encoding="utf-8")), model)


def snapshot_from_dict(data: dict, model: Any) -> ProjectSnapshot:
    if not isinstance(data, dict):
        raise ValueError("Snapshot must be an object")
    if data.get("model_revision", model.revision) != model.revision:
        raise ValueError("Snapshot model_revision does not match the IFC file")
    zones = {}
    memberships = set()
    for zone, entries in data.get("zones", {}).items():
        require_id(zone, "zone_id")
        pairs = set()
        for entry in entries:
            pair = (entry["room_id"], require_id(entry["load_class_id"], "load_class_id"))
            if pair[0] not in model.rooms or pair in memberships:
                raise ValueError(f"Unknown room or repeated zone assignment: {pair}")
            memberships.add(pair)
            pairs.add(pair)
        zones[zone] = pairs
    status = data.get("plan_status", "draft")
    if status not in {"draft", "approved"}:
        raise ValueError("plan_status must be draft or approved")
    return ProjectSnapshot(
        require_id(data.get("plan_id"), "plan_id"),
        require_id(data.get("plan_revision"), "plan_revision"),
        status,
        data.get("playbook_revision"),
        model,
        zones,
        data.get("placements", []),
        data.get("requirements", []),
        data.get("scenarios", {}),
    )
