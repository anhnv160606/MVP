"""Ranh giới của hướng MCP (AGENTS.md mục 3): cấm SDK LLM, cấm tool đặc quyền, tách tầng."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checker(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "check_architecture_under_test", ROOT / "scripts" / "check_architecture.py"
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    return module


def rules(checker, package: str, source: str) -> set[tuple[str, str]]:
    path = checker.ROOT / package / "probe.py"
    path.parent.mkdir(exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return {(v.rule, v.target) for v in checker.check_file(path)}


@pytest.mark.parametrize("sdk", ["openai", "groq", "google", "anthropic"])
def test_llm_sdk_is_forbidden_everywhere(checker, sdk):
    assert rules(checker, "tools", f"import {sdk}\n") == {(f"forbidden-lib:{sdk}", sdk)}


@pytest.mark.parametrize(
    ("package", "target"),
    [
        ("workflow", "api"),
        ("tools", "workflow"),
        ("api", "mcp_server"),
        ("mcp_server", "database"),
        ("dxf_engine", "ifc_engine"),
        ("database", "dxf_engine"),
    ],
)
def test_layer_boundaries(checker, package, target):
    assert rules(checker, package, f"import {target}.x\n") == {
        (f"layer:{package}->{target}", f"{target}.x")
    }


def test_privileged_tools_are_rejected_in_mcp_server(checker):
    # Ghép chuỗi để script không bắt nhầm chính file test này.
    named = f'@server.tool(name="{"stage_" + "reopen"}")\ndef f(): ...\n'
    assert ("agent-tool-forbidden", "stage_reopen") in rules(checker, "mcp_server", named)
    bare = "@server.tool()\nasync def stage_approve(): ...\n"
    assert ("agent-tool-forbidden", "stage_approve") in rules(checker, "mcp_server", bare)


def test_allowed_mcp_server_code_passes(checker):
    source = "import mcp\nimport mcp_types\nimport workflow.pipeline\n\ndef stage_submit(): ...\n"
    assert rules(checker, "mcp_server", source) == set()


@pytest.mark.parametrize("package", ["api", "workflow", "tools", "database", "contracts", "config"])
@pytest.mark.parametrize("sdk", ["mcp", "mcp_types"])
def test_mcp_sdk_only_in_mcp_server(checker, package, sdk):
    found = rules(checker, package, f"import {sdk}\n")
    assert (f"forbidden-lib:{sdk}", sdk) in found
