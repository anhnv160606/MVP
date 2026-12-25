"""Fixture chỉ đọc dùng chung cho package phase3 trên ``ctr_tran_gia_hop_ky_thuat.ifc`` (quyết định người dùng 2026-12-22).

Trước đây mỗi test đọc lại ``ctr_tran_gia_hop_ky_thuat.ifc`` (56 MB) và dựng lại đồ thị dò của cảnh thử. Nay đọc playbook,
``BuildingReader`` và hai cảnh thử **một lần cho cả package** (``scope="package"``: giải phóng khi rời
phase3, máy ít RAM). Test không sửa các đối tượng này (``RoutingTools`` sao chép list đầu vào; thay
tham số bằng ``model_copy``). Test ghi (``test_routing_stage``) vẫn có ``cloud_project`` riêng.
"""

from __future__ import annotations

import pytest

from tests.integration.phase3.test_route_circuits import circuit_scene_of
from tests.integration.phase3.test_route_feeders import (
    ctr_reader_of,
    feeder_scene_of,
    routing_snapshot_of,
)
from tests.support.cloud_cleanup import TEST_PROJECT_PREFIX, delete_projects


@pytest.fixture(scope="package")
def playbook_project(cloud_config, cloud_client, cloud_run_id):  # noqa: ANN001, ANN201
    """Project trống chỉ để đọc snapshot playbook (không có thiết bị tùy chỉnh)."""
    name = f"{TEST_PROJECT_PREFIX}{cloud_run_id}-phase3-playbook"
    row = cloud_client.table("projects").insert({"name": name}).execute().data[0]
    try:
        yield row
    finally:
        delete_projects(cloud_config, cloud_client, [row["id"]])


@pytest.fixture(scope="package")
def routing_snapshot(cloud_client, playbook_project):  # noqa: ANN001, ANN201
    return routing_snapshot_of(cloud_client, playbook_project["id"])


@pytest.fixture(scope="package")
def ctr_reader(routing_snapshot):  # noqa: ANN001, ANN201
    return ctr_reader_of(routing_snapshot)


@pytest.fixture(scope="package")
def feeder_scene(ctr_reader, routing_snapshot):  # noqa: ANN001, ANN201
    return feeder_scene_of(ctr_reader, routing_snapshot)


@pytest.fixture(scope="package")
def circuit_scene(ctr_reader, routing_snapshot, feeder_scene):  # noqa: ANN001, ANN201
    return circuit_scene_of(ctr_reader, routing_snapshot, feeder_scene)
