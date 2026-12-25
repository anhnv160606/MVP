"""M29 — ``POST /dxf/analyze`` và ``POST /projects/from-dxf`` trên fake Supabase."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from ifc_engine.reader import BuildingReader
from tests.support.mcp_harness import make_backend
from tests.unit.dxf_engine.conftest import files
from tests.unit.dxf_engine.test_read import payload
from tests.unit.dxf_engine.test_recognize import house

COMBINED = "00_mat_bang_tong_hop.dxf"


@pytest.fixture
def api(tmp_path):
    settings, client, backend = make_backend(tmp_path)
    with TestClient(create_app(settings, backend=backend)) as test_client:
        test_client.db = client
        test_client.backend = backend
        yield test_client


def parts(items):  # noqa: ANN001, ANN201
    return [("files", (n, d, "application/octet-stream")) for n, d in items]


def analyze(api, items, **confirmation):  # noqa: ANN001, ANN201
    return api.post(
        "/dxf/analyze", files=parts(items), data={"confirmation": json.dumps(confirmation)}
    )


def create(api, items, request_id=None, name="Nhà DXF", **confirmation):  # noqa: ANN001, ANN201
    return api.post(
        "/projects/from-dxf",
        files=parts(items),
        data={
            "name": name,
            "request_id": request_id or str(uuid.uuid4()),
            "confirmation": json.dumps(confirmation),
        },
    )


def rows(api, table: str):  # noqa: ANN001, ANN201
    return api.db.table(table).select("*").execute().data


def accepted(body) -> dict[str, float]:  # noqa: ANN001
    return {v["key"]: v["value_m"] for v in body["values"] if v["source"] == "assumed"}


def test_analyze_writes_nothing_and_marks_assumptions(api):
    before = len(rows(api, "projects")), len(rows(api, "project_files"))
    response = analyze(api, payload(house()))
    assert response.status_code == 200, response.text
    body = response.json()
    assert (len(rows(api, "projects")), len(rows(api, "project_files"))) == before
    sources = {v["label"]: (v["value_m"], v["source"]) for v in body["values"]}
    assert sources["Chiều cao tầng"] == (3.3, "assumed")
    assert sources["Cửa đi không mã: cao"] == (2.2, "assumed")
    assert body["background"]["s1"]


def test_create_needs_every_assumption_confirmed(api):
    items = payload(house())
    refused = create(api, items)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "VALUES_UNCONFIRMED"
    assert "Chiều cao tầng" in refused.json()["error"]["message"]
    assert rows(api, "projects") == []

    values = accepted(analyze(api, items).json())
    door = next(k for k in values if k.startswith("s1-o") and k.endswith(".height"))
    created = create(api, items, values={**values, "s1.height": 3.6, door: 2.1})
    assert created.status_code == 201, created.text
    project_id = created.json()["project_id"]
    state = api.backend.runtime_state(project_id)
    reader = BuildingReader(state["architecture_path"], "m" * 64)
    [opening] = reader.model.by_type("IfcDoor")
    assert opening.OverallHeight == 2.1
    assert {round(w[5] - w[4], 3) for w in reader.walls()} == {3.6}
    assert sorted(s.long_name for s in reader.spaces()) == ["BẾP", "PHÒNG KHÁCH"]


def test_same_request_does_not_duplicate(api):
    items = files(COMBINED)
    values = accepted(analyze(api, items).json())
    request_id = str(uuid.uuid4())
    first = create(api, items, request_id, values=values)
    second = create(api, items, request_id, values=values)
    assert first.status_code == second.status_code == 201, second.text
    assert first.json()["project_id"] == second.json()["project_id"]
    assert len(rows(api, "projects")) == 1
    kinds = sorted(r["file_kind"] for r in rows(api, "project_files"))
    assert kinds == ["architecture", "dxf_confirmation", "source_dxf"]
    assert {r["status"] for r in rows(api, "project_files")} == {"ready"}
    assert first.json()["upload"]["space_count"] == 13

    changed = create(api, items, request_id, values={**values, "s1.low_wall": 1.5})
    assert changed.status_code == 409
    assert len(rows(api, "projects")) == 1


def test_blocking_errors_and_bad_input(api):
    merged = payload(house(separator=False))
    body = analyze(api, merged).json()
    assert "ROOM_MULTIPLE_NAMES" in {i["code"] for i in body["draft"]["issues"]}
    refused = create(api, merged, values=accepted(body))
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "DRAFT_BLOCKED"

    assert analyze(api, [("a.dxf", b"abc")]).json()["error"]["code"] == "DXF_INVALID"
    ok = payload(house())
    values = accepted(analyze(api, ok).json())

    def code(**kwargs) -> str:
        response = create(api, ok, **kwargs)
        assert response.status_code == 422, response.text
        return response.json()["error"]["code"]

    assert code(values={**values, "s1.height": 0}) == "VALUE_INVALID"
    assert code(values={**values, "s1.height": 2.0}) == "OPENING_TOO_TALL"
    assert code(values={**values, "s9.height": 3}) == "VALUE_UNKNOWN"
    assert code(values=values, room_names={"s1-r9": "X"}) == "ROOM_UNKNOWN"
    assert code(layer_roles={"A-TUONG": "tuong"}) == "CONFIRMATION_INVALID"
    assert rows(api, "projects") == []


def test_layer_roles_and_room_names_come_from_the_engineer(api):
    doc = house(names=("PHÒNG KHÁCH", ""))
    for e in doc.modelspace().query('*[layer=="A-TUONG"]'):
        e.dxf.layer = "NET-DAM"
    items = payload(doc)
    assert "WALL_LAYER_MISSING" in {
        i["code"] for i in analyze(api, items).json()["draft"]["issues"]
    }
    roles = {"NET-DAM": "wall"}
    body = analyze(api, items, layer_roles=roles).json()
    [blank] = [r for r in body["draft"]["storeys"][0]["rooms"] if not r["name"]]
    created = create(
        api, items, layer_roles=roles, values=accepted(body), room_names={blank["room_key"]: "BẾP"}
    )
    assert created.status_code == 201, created.text
    assert created.json()["upload"]["space_count"] == 2
