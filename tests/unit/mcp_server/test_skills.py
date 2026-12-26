"""M01/M02 — skill khớp tên và tham số tool MCP (evaluator-rubric R15, AGENTS.md §2).

Chỉ kiểm tool đã đăng ký (M01 + M02); tool của feature sau (``placement_*``…) chưa có nên bỏ qua.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.support.mcp_harness import HOST_TOOLS, make_backend
from workflow.host_tools import HostTools, host_registry

SKILLS = Path(__file__).resolve().parents[3] / "plugin" / "skills"
CALL = re.compile(r"`(?P<name>[a-z][a-z0-9_]*)(?:\((?P<args>[^)`]*)\))?`")


def skill_calls() -> list[tuple[str, str, list[str]]]:
    calls = []
    for path in sorted(SKILLS.glob("*/**/*.md")):
        for match in CALL.finditer(path.read_text(encoding="utf-8")):
            args = [a.split("=")[0].strip() for a in (match["args"] or "").split(",") if a.strip()]
            calls.append((path.relative_to(SKILLS).as_posix(), match["name"], args))
    return calls


def test_skills_name_host_tools_with_existing_parameters(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    schemas = {s["name"]: s for s in host_registry(HostTools(backend, settings)).schemas()}
    used = [(skill, name, args) for skill, name, args in skill_calls() if name in HOST_TOOLS]
    named = {n for _, n, _ in used}
    assert {"project_list", "workbench_open", "pipeline_get_status"} <= named
    assert {
        "stage_start",
        "stage_submit",
        "stage_cancel",
        "proposal_find",
        "proposal_present",
    } <= named
    assert {"stage_continue", "design_recompute", "design_changes"} <= named  # M40
    assert "design_review" in named  # M47
    for skill, name, args in used:
        properties = schemas[name]["parameters"]["properties"]
        assert set(args) <= set(properties), (skill, name, args)


def test_only_the_host_file_talks_about_links():
    """M40: lõi agent đọc cùng SKILL.md nhưng không có ``review_url``; phần đó nằm ở file của host."""
    with_link = {
        p.relative_to(SKILLS).as_posix()
        for p in SKILLS.glob("*/**/*.md")
        if "review_url" in p.read_text(encoding="utf-8")
    }
    assert with_link == {"electrical-design/references/host-mcp.md"}
