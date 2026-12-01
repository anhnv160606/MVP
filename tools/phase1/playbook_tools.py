"""Tool tra playbook Phase 1 (docs/architecture.md §10.3), đọc snapshot đã ghim của lượt chạy.

Thay ``tools/ifc_read.py`` (đọc Supabase trực tiếp). Giá trị chưa phê duyệt mang
``PLAYBOOK_UNVERIFIED``; không có dữ liệu → ``PLAYBOOK_MISSING_DATA`` (không đoán).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, MissingData, Severity, ToolResult
from contracts.playbook import (
    DeviceSuggestion,
    LoadClass,
    MountingHeightRule,
    ObjectRule,
    PlaybookSnapshot,
    TerminalClass,
)
from engines.validation.placements import select_mounting_rule
from tools.common.playbook_tools import unverified_issues


def _missing(field: str, reason: str) -> tuple[list[MissingData], list[Issue]]:
    return (
        [MissingData(field=field, source="playbook", reason=reason)],
        [
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity=Severity.ERROR,
                message=f"Playbook thiếu dữ liệu: {reason}",
            )
        ],
    )


class PlaybookPhase1Tools:
    def __init__(self, snapshot: PlaybookSnapshot):
        self.snapshot = snapshot

    def playbook_query_devices(
        self, space_type: str, query: str | None = None
    ) -> ToolResult[list[DeviceSuggestion]]:
        """List load classes that can be placed (have a terminal class) with their terminal class ids; optional case-insensitive query on name/group. space_type is informational (room label). Use playbook_get_mounting_rule for heights."""
        needle = query.casefold() if query else None
        terminals: dict[str, list[str]] = {}
        for terminal in self.snapshot.terminal_classes:
            terminals.setdefault(terminal.load_class_id, []).append(terminal.terminal_class_id)
        suggestions = [
            DeviceSuggestion(
                load_class_id=load.load_class_id,
                name=load.name,
                terminal_class_ids=sorted(terminals.get(load.load_class_id, [])),
                device_type=None,
                typical_count_rule=None,
                placement_rule=None,
                mounting_height_m=None,
                verification_status=load.verification_status,
            )
            for load in self.snapshot.load_classes
            if (load.load_class_id in terminals or load.source == "user_declared")
            and (needle is None or needle in f"{load.name} {load.load_group}".casefold())
        ]
        return ToolResult[list[DeviceSuggestion]](
            status="ok",
            data=suggestions,
            issues=unverified_issues(
                ("load_class", s.load_class_id, s.verification_status, None) for s in suggestions
            ),
        )

    def playbook_get_load_class(
        self, space_type: str, device_category: str
    ) -> ToolResult[LoadClass]:
        """Find the load class (lop_phu_tai) whose name or group contains device_category (e.g. "điều hòa", "chiếu sáng"); returns power range, power factor, phases and verification status."""
        needle = device_category.casefold()
        matches = [
            c
            for c in self.snapshot.load_classes
            if needle in c.name.casefold()
            or needle in c.load_group.casefold()
            or needle == c.load_class_id.casefold()
        ]
        if not matches:
            missing, issues = _missing(
                f"load_class:{device_category}", f"không có lớp phụ tải khớp '{device_category}'"
            )
            return ToolResult[LoadClass](status="partial", missing_data=missing, issues=issues)
        chosen = matches[0]
        return ToolResult[LoadClass](
            status="ok",
            data=chosen,
            issues=unverified_issues(
                [
                    (
                        "load_class",
                        chosen.load_class_id,
                        chosen.verification_status,
                        chosen.assumption_note,
                    )
                ]
            ),
            assumptions=[f"{len(matches)} lớp khớp; chọn {chosen.load_class_id}"]
            if len(matches) > 1
            else [],
        )

    def playbook_get_terminal_class(
        self, load_class_id: str, connection_requirements: dict[str, JsonValue] | None = None
    ) -> ToolResult[TerminalClass]:
        """Terminal class (lop_dau_cuoi) for a load class; optional connection_requirements {"connection_point": "Công tắc"} filters by connection point text. Returns circuit group and supply type."""
        wanted = str((connection_requirements or {}).get("connection_point") or "").casefold()
        matches = [
            t
            for t in self.snapshot.terminal_classes
            if t.load_class_id == load_class_id and wanted in t.connection_point.casefold()
        ]
        if not matches:
            missing, issues = _missing(
                f"terminal_class:{load_class_id}", f"không có lớp đầu cuối cho {load_class_id}"
            )
            return ToolResult[TerminalClass](status="partial", missing_data=missing, issues=issues)
        chosen = sorted(matches, key=lambda t: t.terminal_class_id)[0]
        return ToolResult[TerminalClass](
            status="ok",
            data=chosen,
            issues=unverified_issues(
                [
                    (
                        "terminal_class",
                        chosen.terminal_class_id,
                        chosen.verification_status,
                        chosen.assumption_note,
                    )
                ]
            ),
        )

    def playbook_get_object_rules(
        self, space_type: str | None = None, ifc_class: str | None = None
    ) -> ToolResult[list[ObjectRule]]:
        """IFC object recognition rules (quy_tac_doi_tuong): keywords mapping names to terminal classes, and space recognition rules (shafts, stairs). Optional substring filters on common spaces and IFC field."""
        rules = [
            r
            for r in self.snapshot.object_rules
            if (space_type is None or space_type.casefold() in (r.common_spaces or "").casefold())
            and (ifc_class is None or ifc_class.casefold() in r.ifc_field.casefold())
        ]
        return ToolResult[list[ObjectRule]](status="ok", data=rules)

    def playbook_get_mounting_rule(
        self,
        device_type: Literal["outlet", "light", "switch", "junction_box", "appliance", "isolator"],
        terminal_class_id: str | None = None,
        space_type: str | None = None,
    ) -> ToolResult[MountingHeightRule]:
        """Mounting rule for a device type (quy_tac_cao_do_lap_dat): mounting tuong/tran/san, centre height above finished floor (None = at ceiling), tolerance, IFC block size. The most specific rule (terminal class, room type) wins."""
        rule = select_mounting_rule(
            self.snapshot.mounting_rules, device_type, terminal_class_id, space_type
        )
        if rule is None:
            missing, issues = _missing(
                f"mounting_rule:{device_type}", f"không có quy tắc cao độ cho {device_type}"
            )
            return ToolResult[MountingHeightRule](
                status="partial", missing_data=missing, issues=issues
            )
        return ToolResult[MountingHeightRule](
            status="ok",
            data=rule,
            issues=unverified_issues(
                [("playbook_rule", rule.rule_id, rule.verification_status, rule.assumption_note)]
            ),
        )

    def tools(self) -> list[Any]:
        return [
            self.playbook_query_devices,
            self.playbook_get_load_class,
            self.playbook_get_terminal_class,
            self.playbook_get_object_rules,
            self.playbook_get_mounting_rule,
        ]
