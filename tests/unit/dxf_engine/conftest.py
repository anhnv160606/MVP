"""File DXF mẫu đọc một lần cho cả package; đối chiếu bằng ``expected.json`` rút từ IFC gốc."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dxf_engine.reading import read_plans

DXF = Path(__file__).resolve().parents[2] / "fixtures" / "dxf"
SEPARATE = ("01_mat_bang_tang_1.dxf", "02_mat_bang_tang_2.dxf", "03_mat_bang_mai.dxf")


def files(*names: str) -> list[tuple[str, bytes]]:
    return [(n, (DXF / n).read_bytes()) for n in names]


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((DXF / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def separate():
    return read_plans(files(*SEPARATE))


@pytest.fixture(scope="session")
def combined():
    return read_plans(files("00_mat_bang_tong_hop.dxf"))
