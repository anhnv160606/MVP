"""F007 — PlaybookRepository trên Supabase project test (marker cloud).

Đọc playbook thật sau migration F006/F007, snapshot lưu ở bucket ``playbook-snapshots``.
Snapshot dùng chung (không thuộc project) được giữ lại vì nội dung xác định theo revision;
snapshot riêng của project test (có thiết bị tùy chỉnh) bị xóa trong ``finally``.
"""

from __future__ import annotations

import uuid

import pytest

from contracts.common import ErrorCode
from database.playbook_store import SNAPSHOT_BUCKET, SNAPSHOT_TABLES, PlaybookRepository
from tools.common.playbook_tools import playbook_get_parameters, playbook_query_catalog

pytestmark = pytest.mark.cloud


def test_backend_can_read_all_playbook_tables(cloud_client):
    for table in SNAPSHOT_TABLES:
        cloud_client.table(table).select("*").limit(1).execute()  # không 42501


def test_snapshot_twice_same_revision_cloud(cloud_client, cloud_project):
    first = PlaybookRepository(cloud_client).snapshot(cloud_project["id"])
    second = PlaybookRepository(cloud_client).snapshot(cloud_project["id"])
    assert first.playbook_revision == second.playbook_revision
    assert second.created_at == first.created_at  # lần hai dùng object đã có (upsert=false)
    names = {entry["name"] for entry in cloud_client.storage.from_(SNAPSHOT_BUCKET).list("") or []}
    assert f"{first.playbook_revision}.json" in names
    loaded = PlaybookRepository(cloud_client).load(first.playbook_revision)
    assert loaded == first


def test_snapshot_reads_migrated_playbook(cloud_client, cloud_project):
    snap = PlaybookRepository(cloud_client).snapshot(cloud_project["id"])
    assert len(snap.supply_profiles) == 4
    # 38 (F006) + 3 hệ số đồng thời + DIEN_TRO_NOI_DAT_RA_OHM (20261203000001) = 42
    # + 32 từ migration sau: 20261210000002 (3, F038–F040), 20261212000000 (5, F044),
    # 20261213000000 (7, F045), 20261215000000 (1, F046), 20261216000000 (1, F051),
    # 20261217000000 (9, M12–M15), 20261219000000 (1, M19), 20261220000000 (3, M20),
    # 20261221000000 (2, M21)
    assert len(snap.parameters) == 79  # M42 thêm 5 tham số DE_XUAT_*
    # 21 + TẢI-022..TẢI-029 của phiếu khảo sát F036 (20261208000000)
    assert len(snap.load_classes) == 29
    counts = {}
    for item in snap.catalog:
        counts[item.specs["source_table"]] = counts.get(item.specs["source_table"], 0) + 1
    assert counts == {
        "thiet_bi_dong_cat": 86,
        "tu_phan_phoi": 96,
        "danh_muc_day_cap": 40,
        "dau_noi_dien": 24,
        "ong_luon_day": 6,
        "mang_cap": 6,
        "phu_kien_tuyen": 36,
    }
    assert {r.rule_id for r in snap.object_rules} >= {"NHẬN-016", "NHẬN-017"}

    params = playbook_get_parameters(snap, codes=["SUT_AP_MAX_CHIEU_SANG_PCT"])
    assert params.status == "ok"
    assert params.issues[0].code == ErrorCode.PLAYBOOK_UNVERIFIED  # giả định MVP, 'Cần xác minh'
    simultaneity = playbook_get_parameters(snap, codes=["HE_SO_DONG_THOI_TU_TANG"])
    assert simultaneity.status == "ok"
    assert simultaneity.issues[0].code == ErrorCode.PLAYBOOK_UNVERIFIED
    missing = playbook_get_parameters(snap, codes=["PYTEST_THAM_SO_KHONG_CO"])
    assert missing.status == "partial"
    assert missing.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA

    rcbo = playbook_query_catalog(snap, "protective_device", {"kind": "rcbo", "poles": 2})
    assert rcbo.page.total == 6


def test_custom_device_changes_revision_cloud(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    base = PlaybookRepository(cloud_client).snapshot(project_id)
    key = f"CUSTOM-{uuid.uuid4()}"
    item = {
        "load_class_id": key,
        "label": "Thiết bị thử",
        "group": "Thiết bị người dùng bổ sung",
        "reference_power_W": {"min": 100, "max": 100},
        "demand_factor": None,
        "power_factor": None,
        "verification_status": "Người dùng khai báo",
    }
    cloud_client.table("project_custom_devices").insert(
        {
            "project_id": project_id,
            "request_id": f"pytest-{uuid.uuid4().hex}",
            "load_class_id": key,
            "payload": {"name": "Thiết bị thử", "input_W": 100},
            "item": item,
        }
    ).execute()
    custom = PlaybookRepository(cloud_client).snapshot(project_id)
    try:
        assert custom.playbook_revision != base.playbook_revision
        assert any(c.load_class_id == key for c in custom.load_classes)
    finally:
        cloud_client.storage.from_(SNAPSHOT_BUCKET).remove([f"{custom.playbook_revision}.json"])
