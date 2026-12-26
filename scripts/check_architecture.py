"""Kiểm tra ranh giới tầng của dự án bằng phân tích import (AST).

Quy tắc lấy từ AGENTS.md mục 3, docs/agent-flow.md §6.1 và docs/mcp-architecture.md. Vi phạm đã biết được ghi trong scripts/architecture-baseline.txt; vi phạm MỚI làm script thất bại.

Mã thoát: 0 = đạt, 1 = có vi phạm mới, 2 = lỗi khi chạy script.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "scripts" / "architecture-baseline.txt"

PROJECT_PACKAGES = {
    "contracts",
    "engines",
    "ifc_engine",
    "dxf_engine",
    "sld",
    "exports",
    "tools",
    "database",
    "workflow",
    "agent_core",
    "mcp_server",
    "api",
    "config",
    "scripts",
    "tests",
}

# Package dự án mà mỗi tầng KHÔNG được import.
_OUTER = {"workflow", "agent_core", "mcp_server", "api"}
FORBIDDEN_INTERNAL: dict[str, set[str]] = {
    "contracts": PROJECT_PACKAGES - {"contracts"},
    "engines": {"database", "tools"} | _OUTER,
    "ifc_engine": {"database", "tools"} | _OUTER,
    # Nhận dạng bản vẽ: chỉ contracts + ezdxf + shapely (docs/dxf-import-plan.md §4).
    "dxf_engine": PROJECT_PACKAGES - {"contracts", "dxf_engine"},
    "sld": {"database", "tools"} | _OUTER,
    "exports": {"database", "tools"} | _OUTER,
    "tools": _OUTER,
    "database": {"engines", "tools", "sld", "exports", "ifc_engine", "dxf_engine"} | _OUTER,
    "workflow": {"api", "agent_core", "mcp_server"},
    # Lõi agent (docs/agent-flow.md §6.1): chỉ thấy HostTools, xem thêm ALLOWED_MODULES.
    "agent_core": PROJECT_PACKAGES - {"contracts", "config", "workflow", "agent_core"},
    # Chỉ chuyển đổi tool: không gọi thẳng engine, IFC, database hay Workbench.
    "mcp_server": {
        "engines",
        "ifc_engine",
        "dxf_engine",
        "sld",
        "exports",
        "database",
        "agent_core",
        "api",
    },
    "api": {"mcp_server"},
    "config": PROJECT_PACKAGES - {"config"},
}

# Tầng chỉ được import đúng các module này của một package dự án. Import cả package
# (``import workflow``, ``from workflow import orchestrator``) cũng bị từ chối vì với tới được module cấm.
ALLOWED_MODULES: dict[tuple[str, str], set[str]] = {
    ("agent_core", "workflow"): {"workflow.host_tools"},
}

# Thư viện bên ngoài mà mỗi tầng KHÔNG được import.
FORBIDDEN_EXTERNAL: dict[str, set[str]] = {
    "contracts": {"supabase", "postgrest", "ifcopenshell", "fastapi"},
    "engines": {
        "supabase",
        "postgrest",
        "fastapi",
        "requests",
        "httpx",
        "urllib",
        "socket",
    },
    "ifc_engine": {"supabase", "postgrest", "fastapi"},
    "dxf_engine": {
        "supabase",
        "postgrest",
        "fastapi",
        "ifcopenshell",
        "requests",
        "httpx",
        "urllib",
        "socket",
    },
    "sld": {"supabase", "postgrest", "fastapi", "ifcopenshell"},
    "exports": {"supabase", "postgrest", "fastapi"},
    "tools": {"fastapi"},
    "workflow": {"fastapi"},
    "agent_core": {"supabase", "postgrest", "ifcopenshell", "fastapi"},
    "mcp_server": {"supabase", "postgrest", "ifcopenshell", "fastapi"},
}

# Thư viện cấm ở mọi nơi (trừ các package được miễn).
GLOBAL_FORBIDDEN: dict[str, set[str]] = {
    # SDK MCP chỉ dùng trong mcp_server/ (M01); test dùng client MCP trong tiến trình.
    "mcp": {"mcp_server", "tests"},
    "mcp_types": {"mcp_server", "tests"},
    "sqlite3": set(),  # Supabase là nguồn dữ liệu duy nhất
    "openpyxl": set(),  # Không đọc Excel ở đâu cả: playbook chỉ qua migration (U2, F007)
    # Vòng lặp LLM nằm ở host (Claude, ChatGPT) hoặc trong agent_core/ (docs/agent-flow.md §6).
    "openai": {"agent_core"},
    "groq": set(),
    "google": set(),
    "anthropic": set(),
}

# Không được có tool duyệt/áp dụng/xuất (docs/mcp-architecture.md §6).
# Bắt cả `registry.add(..., name="x")` và `@server.tool(name="x")` của mcp_server.
FORBIDDEN_TOOL_NAME = re.compile(
    r"""\.(?:add|tool)\([^)]*name\s*=\s*["'](?P<name>[a-z0-9_]*(?:_approve|_apply|_finalize|stage_reopen)[a-z0-9_]*|export_[a-z0-9_]+)["']""",
    re.DOTALL,
)
# Tên hàm cũng là tên tool khi dùng decorator không có `name=`.
FORBIDDEN_TOOL_FUNCTION = re.compile(r"^(?:\w*(?:approve|apply|reopen|finalize)\w*|export_\w+)$")

SKIP_DIRS = {
    ".venv",
    ".python",
    ".git",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "data",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "supabase",
    ".uv-cache",
    ".claude",
}


@dataclass(frozen=True, order=True)
class Violation:
    path: str
    rule: str
    target: str

    def key(self) -> str:
        return f"{self.path} | {self.rule} | {self.target}"


def iter_python_files() -> list[Path]:
    files = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        files.append(path)
    return sorted(files)


def imported_modules(tree: ast.AST) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
    return modules


def check_file(path: Path) -> list[Violation]:
    rel = path.relative_to(ROOT).as_posix()
    layer = rel.split("/", 1)[0] if "/" in rel else ""
    try:
        source = path.read_text(encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source, filename=rel)
    except (SyntaxError, UnicodeDecodeError) as error:
        return [Violation(rel, "parse-error", type(error).__name__)]

    violations: list[Violation] = []
    for module in sorted(imported_modules(tree)):
        top = module.split(".", 1)[0]
        if top in FORBIDDEN_INTERNAL.get(layer, set()):
            violations.append(Violation(rel, f"layer:{layer}->{top}", module))
        allowed = ALLOWED_MODULES.get((layer, top))
        if allowed is not None and module not in allowed:
            violations.append(Violation(rel, f"module:{layer}->{top}", module))
        if top in FORBIDDEN_EXTERNAL.get(layer, set()):
            violations.append(Violation(rel, f"external:{layer}->{top}", module))
        if top in GLOBAL_FORBIDDEN and layer not in GLOBAL_FORBIDDEN[top]:
            violations.append(Violation(rel, f"forbidden-lib:{top}", module))

    for match in FORBIDDEN_TOOL_NAME.finditer(source):
        violations.append(Violation(rel, "agent-tool-forbidden", match.group("name")))
    if layer in {"mcp_server", "agent_core"}:
        for node in ast.walk(tree):
            if isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef
            ) and FORBIDDEN_TOOL_FUNCTION.match(node.name):
                violations.append(Violation(rel, "agent-tool-forbidden", node.name))
    return violations


def read_baseline() -> set[str]:
    if not BASELINE.exists():
        return set()
    return {
        line.strip()
        for line in BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


def write_baseline(violations: list[Violation]) -> None:
    header = (
        "# Vi phạm ranh giới tầng ĐÃ BIẾT của code cũ (trước khi chuyển sang kiến trúc đích).\n"
        "# Chỉ được XÓA dòng khi đã sửa. Không thêm dòng mới để né kiểm tra.\n"
        "# Định dạng: <file> | <quy tắc> | <module>\n"
    )
    body = "\n".join(v.key() for v in sorted(set(violations)))
    BASELINE.write_text(header + body + ("\n" if body else ""), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="Ghi lại baseline từ vi phạm hiện tại (chỉ dùng để thu nhỏ baseline).",
    )
    args = parser.parse_args()

    violations: list[Violation] = []
    for path in iter_python_files():
        violations.extend(check_file(path))

    if args.write_baseline:
        previous = read_baseline()
        current = {v.key() for v in violations}
        added = current - previous
        if previous and added:
            print("Từ chối ghi baseline: có vi phạm MỚI không nằm trong baseline cũ:")
            for key in sorted(added):
                print(f"  + {key}")
            print("Sửa các vi phạm này thay vì đưa vào baseline.")
            return 1
        write_baseline(violations)
        print(f"Đã ghi {len(current)} dòng vào {BASELINE.relative_to(ROOT).as_posix()}.")
        return 0

    baseline = read_baseline()
    new = sorted({v for v in violations if v.key() not in baseline})
    current_keys = {v.key() for v in violations}
    resolved = sorted(baseline - current_keys)

    known = len(current_keys & baseline)
    print(
        f"check-architecture: {len(violations)} vi phạm ({known} đã biết trong baseline, {len(new)} mới)."
    )
    if resolved:
        print("Các dòng baseline đã được sửa, hãy xóa khỏi scripts/architecture-baseline.txt:")
        for key in resolved:
            print(f"  - {key}")
    if new:
        print("VI PHẠM MỚI:")
        for v in new:
            print(f"  ! {v.key()}")
        return 1
    print("check-architecture: đạt.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except Exception as error:  # lỗi của chính script, không phải vi phạm
        print(f"check-architecture: lỗi khi chạy: {error}", file=sys.stderr)
        sys.exit(2)
