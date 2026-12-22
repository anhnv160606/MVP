"""M03 — mọi tên tool và tham số trong ``plugin/skills/**/SKILL.md`` khớp tool MCP thật (AGENTS.md §2).

Danh sách tool lấy từ ``list_tools`` của server MCP chạy trong tiến trình. Tên có dạng tool
(``<nhóm>_<động từ>...``) phải là tool MCP đang lộ, hoặc tool đã lên kế hoạch cho stage chưa lộ qua
MCP (``TOOLSETS`` của panels/routing/sizing, bảng hỏi M04 theo docs/mcp-architecture.md §5) và chỉ
được nhắc trong skill của stage đó hoặc skill chung. Tham số viết trong ``tool(a, b=...)`` phải có
trong ``inputSchema``. Skill của stage đã lộ phải nhắc đủ tool riêng của stage.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from contracts.common import Stage
from tests.support.mcp_harness import in_process, make_backend
from tools.registry import is_forbidden_agent_tool
from workflow.pipeline import COMMON_TOOLS, TOOLSETS

SKILLS = Path(__file__).resolve().parents[2] / "plugin" / "skills"
CALL = re.compile(r"`(?P<name>[a-z][a-z0-9_]*)(?:\((?P<args>[^)`]*)\))?`")
GROUPS = (
    "project|workbench|pipeline|ifc|stage|placement|panel|routing|sizing|questionnaire|playbook"
    "|calc|devices|export|lighting"
)
VERBS = (
    "get|list|modify|save|start|submit|cancel|open|propose|route|validate|rerun|explain|query"
    "|upsert|approve|apply|reopen|build|suggest|run|search"
)
TOOL_LIKE = re.compile(rf"^(?:{GROUPS})_(?:{VERBS})(?:_[a-z0-9_]+)?$|^(?:project|stage)_[a-z]+$")
STAGE_SKILLS = {
    "design-devices": Stage.DEVICES,
    "design-panels": Stage.PANELS,
    "design-routing": Stage.ROUTING,
    "design-sizing": Stage.SIZING,
}
COMMON_SKILL = "electrical-design"
QUESTIONNAIRE_TOOLS = frozenset({"questionnaire_get_template", "questionnaire_save_draft"})  # M04


def skill_calls() -> list[tuple[str, str, list[str]]]:
    calls = []
    for path in sorted(SKILLS.glob("**/SKILL.md")):
        for match in CALL.finditer(path.read_text(encoding="utf-8")):
            args = [a.split("=")[0].strip() for a in (match["args"] or "").split(",") if a.strip()]
            calls.append((path.parent.name, match["name"], args))
    return calls


@pytest.fixture(scope="module")
def mcp_tools(tmp_path_factory):
    settings, _client, backend = make_backend(tmp_path_factory.mktemp("skills"))

    async def scenario(client):
        return (await client.list_tools()).tools

    return {
        tool.name: set(tool.input_schema.get("properties", {}))
        for tool in in_process(settings, backend, scenario)
    }


def planned_for(skill: str, exposed: set[str]) -> set[str]:
    """Tool chưa lộ qua MCP mà ``skill`` được nhắc (stage của nó, hoặc mọi stage với skill chung)."""
    if skill == COMMON_SKILL:
        stages = list(STAGE_SKILLS.values())
        extra = QUESTIONNAIRE_TOOLS
    else:
        stages, extra = [STAGE_SKILLS[skill]], frozenset()
    names = set(extra).union(*(TOOLSETS[s] for s in stages))
    return names - exposed


def test_skill_files_are_known():
    names = {p.parent.name for p in SKILLS.glob("**/SKILL.md")}
    assert names == {COMMON_SKILL, *STAGE_SKILLS}


def test_tool_names_in_skills_are_real_mcp_tools(mcp_tools):
    exposed = set(mcp_tools)
    wrong = []
    for skill, name, _args in skill_calls():
        if name in exposed:
            continue
        if not TOOL_LIKE.match(name):
            continue  # tên trường, trạng thái… (review_url, locked_fields, in_review)
        if is_forbidden_agent_tool(name) or name not in planned_for(skill, exposed):
            wrong.append((skill, name))
    assert wrong == []


def test_parameters_in_skills_exist_in_input_schema(mcp_tools):
    wrong = [
        (skill, name, args)
        for skill, name, args in skill_calls()
        if name in mcp_tools and not set(args) <= mcp_tools[name]
    ]
    assert wrong == []


def test_exposed_stage_skill_names_every_tool_of_its_stage(mcp_tools):
    exposed = set(mcp_tools)
    for skill, stage in STAGE_SKILLS.items():
        own = TOOLSETS[stage] - COMMON_TOOLS
        if not own <= exposed:
            continue  # stage chưa lộ qua MCP (M05, M06)
        named = {name for s, name, _ in skill_calls() if s == skill}
        assert own <= named, (skill, sorted(own - named))
        assert not {n for n in named if TOOL_LIKE.match(n)} - exposed, skill


def test_checker_catches_removed_and_misspelled_tools(mcp_tools):
    """Tool đã gỡ ở M12 (``devices_get_room_brief``, ``placement_upsert_room``) và tên viết sai bị bắt."""
    exposed = set(mcp_tools)
    for name in ("devices_get_room_brief", "placement_upsert_room", "placement_get_drafts"):
        assert TOOL_LIKE.match(name) and name not in exposed
        assert name not in planned_for("design-devices", exposed)
    assert "placement_approve" not in planned_for(COMMON_SKILL, exposed)
