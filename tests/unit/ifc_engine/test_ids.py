"""F011 — GlobalId tất định (``ifc_engine/ids.py``)."""

from __future__ import annotations

import re

import ifcopenshell.guid
import pytest

from ifc_engine.ids import deterministic_global_id


def test_global_id_deterministic():
    first = deterministic_global_id("project", "devices", "device-1", "element")
    assert first == deterministic_global_id("project", "devices", "device-1", "element")
    assert re.fullmatch(r"[0-9A-Za-z_$]{22}", first)
    assert ifcopenshell.guid.compress(ifcopenshell.guid.expand(first)) == first


def test_global_id_unique_across_entities():
    ids = {
        deterministic_global_id(project, stage, entity, role)
        for project in ("p1", "p2")
        for stage in ("devices", "panels")
        for entity in (f"e{i}" for i in range(50))
        for role in ("element", "port")
    }
    assert len(ids) == 2 * 2 * 50 * 2
    # Ghép phần định danh không mơ hồ ("a","bc" khác "ab","c").
    assert deterministic_global_id("a", "bc") != deterministic_global_id("ab", "c")


def test_global_id_rejects_empty_parts():
    with pytest.raises(ValueError):
        deterministic_global_id()
    with pytest.raises(ValueError):
        deterministic_global_id("p", "")
