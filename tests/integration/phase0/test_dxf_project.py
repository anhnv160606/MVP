"""M29 — ``POST /projects/from-dxf`` trên Supabase project test (marker cloud)."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest

from database.storage_codec import decode_object
from tests.integration.phase0.test_upload import api  # noqa: F401  (fixture app + dọn project)
from tests.unit.dxf_engine.conftest import files

pytestmark = pytest.mark.cloud

COMBINED = "00_mat_bang_tong_hop.dxf"


def test_dxf_becomes_a_project_once_and_keeps_its_sources(api, cloud_client, cloud_run_id):  # noqa: F811
    client, created = api
    [(name, data)] = files(COMBINED)
    parts = [("files", (name, data, "application/octet-stream"))]
    analysis = client.post("/dxf/analyze", files=parts).json()
    # dòng trần để trống (null) là tùy chọn, không gửi
    values = {v["key"]: v["value_m"] for v in analysis["values"] if v["value_m"] is not None}
    answer = {"values": values}
    form = {
        "name": f"pytest-{cloud_run_id}-dxf",
        "request_id": str(uuid.uuid4()),
        "confirmation": json.dumps(answer),
    }
    first = client.post("/projects/from-dxf", files=parts, data=form)
    assert first.status_code == 201, first.text
    project_id = first.json()["project_id"]
    created.append(project_id)
    second = client.post("/projects/from-dxf", files=parts, data=form)
    assert second.status_code == 201, second.text
    assert second.json()["project_id"] == project_id

    rows = (
        cloud_client.table("project_files")
        .select("file_kind,status,sha256,bucket,object_path")
        .eq("project_id", project_id)
        .execute()
        .data
    )
    by_kind = {r["file_kind"]: r for r in rows}
    assert len(rows) == 3 and {r["status"] for r in rows} == {"ready"}
    assert set(by_kind) == {"architecture", "source_dxf", "dxf_confirmation"}
    source = by_kind["source_dxf"]
    assert source["sha256"] == hashlib.sha256(data).hexdigest()
    stored = cloud_client.storage.from_(source["bucket"]).download(source["object_path"])
    assert decode_object(source["bucket"], stored) == data
    rooms = client.get(f"/projects/{project_id}/rooms")
    assert rooms.status_code == 200
    assert first.json()["upload"]["space_count"] == 13
