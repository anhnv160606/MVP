"""One validated JSON-schema contract shared by all LLM providers.

``ToolRegistry.execute()`` luôn trả ``ToolResult`` dạng dict (docs/architecture.md §8.1, §8.5):
tham số sai / ``ValueError``/``TypeError``/``KeyError`` → ``INVALID_TOOL_CALL``; lỗi có ``code``
chuẩn (ví dụ ``VERSION_CONFLICT`` của store) giữ mã đó; exception khác → ``TOOL_FAILED`` (log
``ERROR`` kèm ``exc_info``; không đưa stack trace vào kết quả trả LLM).
"""

import inspect
import logging
import time
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import Any, Literal, get_type_hints

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from contracts.common import ErrorCode, Issue, Severity, ToolResult

log = logging.getLogger(__name__)

ToolKind = Literal["agent", "system"]
TOOL_RESULT_FIELDS = frozenset(ToolResult.model_fields)
TOOL_RESULT_STATUSES = frozenset({"ok", "partial", "blocked", "error"})
KNOWN_CODES = frozenset(code.value for code in ErrorCode)


def is_forbidden_agent_tool(name: str) -> bool:
    """Tên khớp ``*_approve``, ``*_apply``, ``*_finalize``, ``export_*``, ``stage_reopen`` (§7.2).

    So khớp theo từ (tách bằng ``_``) để bắt cả biến thể như ``ifc_apply_placements_batch``.
    """
    words = name.lower().split("_")
    return (
        bool({"approve", "apply", "finalize"} & set(words))
        or words[0] == "export"
        or name.lower() == "stage_reopen"
    )


def error_result(code: str, message: str) -> dict:
    return ToolResult[Any](
        status="error",
        issues=[Issue(code=code, severity=Severity.ERROR, message=message)],
    ).model_dump(mode="json")


def to_tool_result(value: Any) -> dict:
    """Chuẩn hóa giá trị trả về của tool thành ``ToolResult`` dạng dict.

    Tool mới trả ``ToolResult``; tool cũ (Phase 1, trước F010) trả dict thô → bọc thành
    ``ToolResult(status="ok", data=...)``.
    """
    if isinstance(value, ToolResult):
        return value.model_dump(mode="json")
    if (
        isinstance(value, dict)
        and value.get("status") in TOOL_RESULT_STATUSES
        and set(value) <= TOOL_RESULT_FIELDS
    ):
        return ToolResult[Any].model_validate(value).model_dump(mode="json")
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return ToolResult[Any](status="ok", data=value).model_dump(mode="json")


def _invalid_message(error: Exception) -> str:
    if isinstance(error, ValidationError):
        parts = [
            f"{'.'.join(map(str, item['loc'])) or '<root>'}: {item['msg']}"
            for item in error.errors()[:10]
        ]
        return "Tham số không hợp lệ: " + "; ".join(parts)
    return str(error)[:1000] or type(error).__name__


PARAMETER_DESCRIPTIONS = {
    "space_id": "IfcSpace.GlobalId in the current project snapshot; not a room name or STEP ID.",
    "storey_id": "IfcBuildingStorey.GlobalId; omit to query the whole current model.",
    "ifc_class": "IFC entity class name, for example IfcWall, IfcOutlet or IfcSpace.",
    "device_id": "Stable UUID from the placement draft; distinct from the IFC GlobalId.",
    "proposals": "Complete list of devices in the desired plan. Keep proposed_id stable; omitted existing entries request removal. All positions are model-world metres.",
    "device_type": "Semantic device category; writer aliases include outlet, light, switch, junction_box and appliance.",
    "device_category": "Device/load category such as lighting, outlet, air conditioner or water heater.",
    "space_type": "Room usage label such as Phòng ngủ/bedroom; not an IFC identifier.",
    "project_standard": "Project's requested standard for provenance; source rules may not assert applicability.",
    "connection_requirements": "Electrical constraints such as phases, voltage and connection_type; missing/ambiguous catalog data remains explicit.",
    "rules": "Supported validation rules. min_separation_m is a nonnegative distance in metres; other rules generate unchecked warnings.",
    "reason": "Engineer/agent explanation recorded in the removal revision for audit.",
    "offset": "Zero-based result offset. Continue paging until all items are read.",
    "limit": "Maximum records in this page; use small pages to avoid provider output truncation.",
    "element_id": "IFC numeric STEP ID from this exact loaded model, not an IFC GlobalId.",
}


@dataclass(frozen=True)
class RegisteredTool:
    function: Any
    arguments: Any
    bound: dict
    schema: dict
    kind: ToolKind = "agent"


class ToolRegistry:
    """Expose explicit capabilities; backend-bound parameters never appear in schemas."""

    def __init__(self, context_factory=None):
        self.tools: dict[str, RegisteredTool] = {}
        self.context_factory = context_factory or nullcontext

    def add(self, function, *, name=None, description=None, bound=None, kind: ToolKind = "agent"):
        """Đăng ký tool. ``kind="agent"``: có trong schema gửi LLM; ``"system"``: chỉ
        orchestrator/API gọi qua ``execute_system()``. Tool agent không được mang tên đặc quyền."""
        name = name or function.__name__
        if name in self.tools:
            raise ValueError(f"Duplicate tool: {name}")
        if kind not in ("agent", "system"):
            raise ValueError(f"Unknown tool kind: {kind}")
        if kind == "agent" and is_forbidden_agent_tool(name):
            raise ValueError(f"Privileged tool cannot be exposed to the agent: {name}")
        bound = bound or {}
        hints = get_type_hints(function)
        fields = {}
        for key, parameter in inspect.signature(function).parameters.items():
            if key in bound:
                continue
            if parameter.kind in (parameter.VAR_KEYWORD, parameter.VAR_POSITIONAL):
                raise ValueError("Tools require explicit parameters")
            default = ... if parameter.default is inspect.Parameter.empty else parameter.default
            field_options = (
                {"description": PARAMETER_DESCRIPTIONS[key]}
                if key in PARAMETER_DESCRIPTIONS
                else {}
            )
            if key == "proposals":
                field_options["max_length"] = 2000
            fields[key] = (hints.get(key, Any), Field(default=default, **field_options))
        arguments = create_model(
            name + "Arguments", __config__=ConfigDict(extra="forbid", strict=True), **fields
        )
        description = description or inspect.getdoc(function)
        if not description or len(description) < 40:
            raise ValueError(f"Tool needs a detailed description: {name}")
        schema = {
            "name": name,
            "description": description,
            "parameters": arguments.model_json_schema(),
        }
        proposal_items = (
            schema["parameters"]["properties"].get("proposals", {}).get("items", {})
            if "proposals" in fields
            else {"$ref": ""}
        )
        if "$ref" not in proposal_items:  # tool cũ khai báo proposals: list[dict]
            schema["parameters"]["properties"]["proposals"]["items"] = {
                "type": "object",
                "additionalProperties": True,
                "required": ["proposed_id", "device_type", "space_id", "host_id", "position"],
                "properties": {
                    "proposed_id": {
                        "type": "string",
                        "description": "Stable agent-defined identifier within this plan.",
                    },
                    "device_type": {"type": "string"},
                    "space_id": {
                        "type": "string",
                        "description": PARAMETER_DESCRIPTIONS["space_id"],
                    },
                    "host_id": {
                        "type": "string",
                        "description": "GlobalId of the wall/slab/building element used as mount.",
                    },
                    "position": {
                        "type": "object",
                        "required": ["x", "y", "z"],
                        "properties": {
                            axis: {"type": "number", "description": "Absolute model-world metres."}
                            for axis in "xyz"
                        },
                    },
                    "orientation": {
                        "type": "object",
                        "properties": {
                            "yaw": {
                                "type": "number",
                                "description": "Rotation around model Z in degrees.",
                            }
                        },
                        "required": ["yaw"],
                    },
                    "rule_ids": {"type": "array", "items": {"type": "string"}},
                    "properties": {"type": "object", "additionalProperties": True},
                },
            }
        self.tools[name] = RegisteredTool(function, arguments, bound, schema, kind)

    def schemas(self, toolset: Iterable[str] | None = None) -> list[dict]:
        """Schema các tool ``agent`` (lọc theo ``toolset`` nếu có). Tool ``system`` không lộ ra."""
        allowed = None if toolset is None else set(toolset)
        return [
            tool.schema
            for name, tool in self.tools.items()
            if tool.kind == "agent" and (allowed is None or name in allowed)
        ]

    def subset(self, names: Iterable[str]) -> "ToolRegistry":
        """Registry mới chỉ gồm tool ``agent`` có tên trong ``names``.

        Tên trong toolset chưa được đăng ký (tool của feature sau) bị bỏ qua.
        """
        allowed = set(names)
        child = ToolRegistry(self.context_factory)
        child.tools = {
            name: replace(tool)
            for name, tool in self.tools.items()
            if tool.kind == "agent" and name in allowed
        }
        return child

    def execute(self, name: str, arguments: dict) -> dict:
        """Đường gọi của Agent: chỉ tool ``agent``. Luôn trả ``ToolResult`` dạng dict."""
        tool = self.tools.get(name)
        if tool is None or tool.kind != "agent":
            return error_result(
                ErrorCode.INVALID_TOOL_CALL, f"Tool không tồn tại hoặc không được phép: {name}"
            )
        return self._run(name, tool, arguments)

    def execute_system(self, name: str, arguments: dict) -> dict:
        """Đường gọi của orchestrator/API: mọi tool đã đăng ký."""
        tool = self.tools.get(name)
        if tool is None:
            return error_result(ErrorCode.INVALID_TOOL_CALL, f"Tool không tồn tại: {name}")
        return self._run(name, tool, arguments)

    def _run(self, name: str, tool: RegisteredTool, arguments: dict) -> dict:
        started = time.perf_counter()
        if not isinstance(arguments, dict):
            return error_result(ErrorCode.INVALID_TOOL_CALL, "Tham số tool phải là object JSON")
        try:
            validated = tool.arguments.model_validate(arguments)
            with self.context_factory():
                value = tool.function(**tool.bound, **validated.model_dump())
            result = to_tool_result(value)
        except (ValueError, TypeError, KeyError) as error:
            code = getattr(error, "code", None)
            code = code if code in KNOWN_CODES else ErrorCode.INVALID_TOOL_CALL
            log.warning(
                "tool rejected call",
                extra={"tool": name, "error_code": str(code), "error_type": type(error).__name__},
            )
            return error_result(code, _invalid_message(error))
        except Exception:
            log.error(
                "tool failed",
                exc_info=True,
                extra={"tool": name, "error_code": ErrorCode.TOOL_FAILED.value},
            )
            return error_result(
                ErrorCode.TOOL_FAILED, "Lỗi backend khi chạy tool; xem log máy chủ."
            )
        log.debug(
            "tool ok",
            extra={"tool": name, "duration_ms": round((time.perf_counter() - started) * 1000)},
        )
        return result
