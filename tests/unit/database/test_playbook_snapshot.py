"""F007 — PlaybookRepository, snapshot có phiên bản và tool playbook dùng chung (không mạng).

Dữ liệu là playbook giả trong test (không phải số liệu kỹ thuật thật).
"""

from __future__ import annotations

import asyncio
import copy
import re
import tomllib
import uuid
from pathlib import Path

import pytest

from config.settings import Settings
from contracts.common import ErrorCode, Stage
from contracts.playbook import PlaybookSnapshot
from database.playbook_store import (
    SNAPSHOT_BUCKET,
    SNAPSHOT_TABLES,
    PlaybookRepository,
    PlaybookSnapshotError,
    build_snapshot,
)
from database.project_store import ProjectStore
from database.revision_store import RevisionStore
from tests.fakes.fake_supabase import FakeSupabase
from tools.common.playbook_tools import (
    playbook_get_parameters,
    playbook_query_catalog,
    register_playbook_tools,
)
from tools.registry import ToolRegistry
from workflow.orchestrator import Orchestrator, RunOutcome

ROOT = Path(__file__).resolve().parents[3]
CXM, OK = "Cần xác minh", "Đã phê duyệt"


def sample_tables() -> dict[str, list[dict]]:
    tables: dict[str, list[dict]] = {name: [] for name in SNAPSHOT_TABLES}
    meta = {"tinh_trang_kiem_chung": CXM, "ghi_chu_gia_dinh": "Giả định MVP: test"}
    approved = {"tinh_trang_kiem_chung": OK, "ghi_chu_gia_dinh": None}
    tables["nguon_cap"] = [
        {
            "ma_nguon": "N1",
            "ten": "Nguồn thử",
            "so_pha": 1,
            "dien_ap_pha_v": 1,
            "dien_ap_day_v": 1,
            "tan_so_hz": 1,
            "he_thong_noi_dat": "TT",
            "ik3_diem_dau_noi_ka": 1,
            **meta,
        },
    ]
    tables["tham_so_thiet_ke"] = [
        {
            "ma_tham_so": "P_A",
            "nhom": "sut_ap",
            "gia_tri_so": 1.5,
            "gia_tri_text": None,
            "don_vi": "%",
            "mo_ta": "a",
            "so_hieu_van_ban": None,
            **meta,
        },
        {
            "ma_tham_so": "P_B",
            "nhom": "sut_ap",
            "gia_tri_so": 2,
            "gia_tri_text": None,
            "don_vi": "%",
            "mo_ta": "b",
            "so_hieu_van_ban": None,
            **approved,
        },
        {
            "ma_tham_so": "P_C",
            "nhom": "du_phong",
            "gia_tri_so": None,
            "gia_tri_text": "true",
            "don_vi": None,
            "mo_ta": "c",
            "so_hieu_van_ban": None,
            **approved,
        },
    ]
    tables["lop_phu_tai"] = [
        {
            "ma_lop_phu_tai": f"T-{i}",
            "ten_lop_phu_tai": f"Tải {i}",
            "nhom_phu_tai": "G",
            "cong_suat_min_w": i,
            "cong_suat_max_w": i + 1,
            "he_so_nhu_cau": None,
            "he_so_cong_suat": 0.5,
            "so_pha": 1,
            "nguon_quy_tac": "x",
            **meta,
        }
        for i in range(3)
    ]
    tables["quy_tac_doi_tuong"] = [
        {
            "ma_quy_tac": "R1",
            "ten_quy_tac": "hộp",
            "truong_ifc_doi_chieu": "IfcSpace",
            "tu_khoa_nhan_dien": ["shaft"],
            "phuong_thuc_khop": "ci",
            "lop_dau_cuoi_ma": None,
            "khong_gian_thuong_gap": "Hộp kỹ thuật",
            "dieu_kien_bo_sung": "",
            "xu_ly_canh_bao": "",
            **meta,
        },
    ]
    tables["quy_tac_phong"] = [
        {
            "id": 1,
            "loai_khong_gian": "Phòng A",
            "thiet_bi_thuong_xet": "",
            "nguyen_tac_bo_tri": "",
            "cao_do_lap_dat": "",
            "cao_do_lap_dat_m": 1,
            "kiem_tra_bo_sung": "",
            "gioi_han_canh_bao": "",
            "loai_du_lieu": "",
            **meta,
        },
    ]
    tables["kha_nang_mang_dong_cap"] = [
        {
            "vat_lieu": "Cu",
            "cach_dien": "PVC",
            "so_loi_mang_tai": 2,
            "ma_phuong_phap": "C",
            "tiet_dien_mm2": s,
            "iz_a": s * 10,
            **approved,
        }
        for s in (1, 2, 3)
    ]
    tables["thiet_bi_dong_cat"] = [
        {
            "ma_thiet_bi": f"MCB-1P-{n}A",
            "ten_hien_thi": f"MCB {n}",
            "loai": "mcb",
            "dong_dinh_muc_a": n,
            "so_cuc": 1,
            "so_mo_dun": 1,
            "nha_san_xuat": None,
            "ma_san_pham": None,
            **meta,
        }
        for n in (6, 10, 16, 20)
    ]
    tables["dau_noi_dien"] = [
        {
            "id": 7,
            "ten_dau_noi": "Cầu đấu 1",
            "loai_dau_noi": "x",
            "tiet_dien_danh_dinh_mm2": 1,
            "dong_dien_cho_phep_a": None,
            "kieu_kep": "",
            "vi_tri_du_kien": "",
            "luu_y": "",
            **meta,
        },
    ]
    return tables


CUSTOM_ROW = {
    "load_class_id": "CUSTOM-1",
    "item": {
        "label": "Máy riêng",
        "group": "Thiết bị người dùng bổ sung",
        "reference_power_W": {"min": 5, "max": 5},
        "demand_factor": None,
        "power_factor": None,
        "verification_status": "Người dùng khai báo",
    },
}


def fake_client(tables=None, custom_project: str | None = None) -> FakeSupabase:
    client = FakeSupabase()
    for name, rows in (tables or sample_tables()).items():
        client.tables[name] = copy.deepcopy(rows)
    if custom_project is not None:
        client.tables["project_custom_devices"] = [{**CUSTOM_ROW, "project_id": custom_project}]
    return client


# --- AC1: cùng dữ liệu → cùng revision ------------------------------------------------


def test_snapshot_revision_stable_under_row_order():
    tables = sample_tables()
    reversed_tables = {name: list(reversed(rows)) for name, rows in tables.items()}
    first = build_snapshot(tables, created_at="2026-01-01")
    second = build_snapshot(reversed_tables, created_at="2026-12-31")
    assert first.playbook_revision == second.playbook_revision
    assert [c.load_class_id for c in second.load_classes] == ["T-0", "T-1", "T-2"]
    assert re.fullmatch(r"[0-9a-f]{64}", first.playbook_revision)


def test_value_change_changes_revision():
    tables = sample_tables()
    changed = copy.deepcopy(tables)
    changed["tham_so_thiet_ke"][0]["gia_tri_so"] = 1.6
    assert build_snapshot(tables).playbook_revision != build_snapshot(changed).playbook_revision


def test_custom_device_changes_revision():
    base = build_snapshot(sample_tables())
    with_custom = build_snapshot(sample_tables(), [CUSTOM_ROW])
    assert base.playbook_revision != with_custom.playbook_revision
    custom = [c for c in with_custom.load_classes if c.load_class_id.startswith("CUSTOM-")]
    assert len(custom) == 1 and custom[0].source == "user_declared"


def test_luminaire_terminal_class_keeps_old_snapshot_hash():
    """F041: snapshot đã ghim trước cột den_chieu_sang.ma_lop_dau_cuoi vẫn khớp hash khi tải lại."""
    from contracts.common import canonical_hash
    from contracts.playbook import Luminaire
    from database.playbook_store import snapshot_revision

    lum = Luminaire(
        luminaire_id="DEN-1",
        name="Đèn",
        distribution="d",
        power_w=9,
        flux_lm=900,
        max_spacing_ratio=1.5,
        standard_ref=None,
        verification_status=CXM,
    )
    old = build_snapshot(sample_tables()).model_copy(update={"luminaires": [lum]})
    legacy = old.model_dump(mode="json", exclude={"playbook_revision", "created_at"})
    for item in legacy["luminaires"]:
        for name in ("terminal_class_id", "mounting", "diameter_m", "depth_m"):  # F041, M18
            del item[name]
    for name in ("survey_items", "survey_questions", "survey_options", "prefill_rules"):
        if not legacy[name]:
            del legacy[name]
    for name in ("lighting_standards", "utilization_factors"):
        if not legacy[name]:
            del legacy[name]
    for name in (
        "furniture_rules",
        "outlet_room_rules",
        "outlet_rules",
        "appliance_rules",
        "supply_rules",
        "ceiling_luminaires",
        "switch_types",
        "switch_room_rules",
    ):  # F045, F051, M12–M15, sau F041
        if not legacy[name]:
            del legacy[name]
    assert snapshot_revision(old) == canonical_hash(legacy)
    linked = old.model_copy(
        update={"luminaires": [lum.model_copy(update={"terminal_class_id": "ĐIỂM-001"})]}
    )
    assert snapshot_revision(linked) != snapshot_revision(old)


def test_missing_table_raises():
    tables = sample_tables()
    del tables["nguon_cap"]
    with pytest.raises(KeyError):
        build_snapshot(tables)


def test_snapshot_maps_contracts():
    snap = build_snapshot(sample_tables(), [CUSTOM_ROW])
    assert snap.object_rules[0].terminal_class_id is None
    assert snap.object_rules[0].common_spaces == "Hộp kỹ thuật"
    assert snap.room_rules[0].mounting_height_m == 1.0
    assert snap.parameters["P_A"].assumption_note == "Giả định MVP: test"
    categories = {item.category for item in snap.catalog}
    assert categories == {"protective_device", "fitting"}
    assert all("source_table" in item.specs for item in snap.catalog)


# --- repository: Storage idempotent, load, LRU ---------------------------------------


def test_snapshot_twice_same_revision_one_object():
    client = fake_client()
    repo = PlaybookRepository(client)
    first = repo.snapshot(str(uuid.uuid4()))
    second = PlaybookRepository(client).snapshot(str(uuid.uuid4()))  # cache mới
    assert first.playbook_revision == second.playbook_revision
    store = client.storage.from_(SNAPSHOT_BUCKET).store
    assert list(store) == [f"{first.playbook_revision}.json"]
    # Lần hai gặp object đã có (upsert=false) → dùng bản đã lưu, giữ created_at gốc.
    assert second.created_at == first.created_at


def test_snapshot_upload_existing_same_sha_ok():
    client = fake_client()
    snap = PlaybookRepository(client).snapshot("p")
    path = f"{snap.playbook_revision}.json"
    stored = client.storage.from_(SNAPSHOT_BUCKET).store[path]
    again = PlaybookRepository(client).snapshot("p")
    assert client.storage.from_(SNAPSHOT_BUCKET).store[path] == stored
    assert again == snap


def test_project_custom_devices_only_for_that_project():
    project = str(uuid.uuid4())
    client = fake_client(custom_project=project)
    repo = PlaybookRepository(client)
    mine = repo.snapshot(project)
    other = repo.snapshot(str(uuid.uuid4()))
    assert mine.playbook_revision != other.playbook_revision
    assert any(c.load_class_id == "CUSTOM-1" for c in mine.load_classes)
    assert not any(c.load_class_id == "CUSTOM-1" for c in other.load_classes)


def test_load_roundtrip_and_cache():
    client = fake_client()
    snap = PlaybookRepository(client).snapshot("p")
    repo = PlaybookRepository(client, cache_size=1)
    loaded = repo.load(snap.playbook_revision)
    assert loaded == snap
    client.storage.from_(SNAPSHOT_BUCKET).store.clear()
    assert repo.load(snap.playbook_revision) == snap  # từ cache LRU


def test_load_detects_tampered_snapshot():
    client = fake_client()
    snap = PlaybookRepository(client).snapshot("p")
    tampered = snap.model_copy(update={"supply_profiles": []})
    client.storage.from_(SNAPSHOT_BUCKET).store[f"{snap.playbook_revision}.json"] = (
        tampered.model_dump_json().encode()
    )
    with pytest.raises(PlaybookSnapshotError):
        PlaybookRepository(client).load(snap.playbook_revision)


def test_read_tables_paginates(monkeypatch):
    import database.playbook_store as store

    monkeypatch.setattr(store, "PAGE_SIZE", 2)
    tables = sample_tables()
    snap = PlaybookRepository(fake_client(tables)).snapshot("p")
    assert len(snap.catalog) == len(tables["thiet_bi_dong_cat"]) + len(tables["dau_noi_dien"])
    assert snap.playbook_revision == build_snapshot(tables).playbook_revision


# --- AC2: tool playbook_get_parameters / playbook_query_catalog -----------------------


@pytest.fixture
def snapshot() -> PlaybookSnapshot:
    return build_snapshot(sample_tables())


def test_get_parameters_unverified_issue(snapshot):
    result = playbook_get_parameters(snapshot, group="sut_ap")
    assert result.status == "ok"
    assert [p.code for p in result.data.parameters] == ["P_A", "P_B"]
    unverified = [i for i in result.issues if i.code == ErrorCode.PLAYBOOK_UNVERIFIED]
    assert [i.entity_id for i in unverified] == ["P_A"]  # P_B đã phê duyệt
    assert unverified[0].severity == "warning"
    assert unverified[0].data["assumption_note"] == "Giả định MVP: test"
    assert result.data.playbook_revision == snapshot.playbook_revision


def test_get_parameters_missing_key(snapshot):
    result = playbook_get_parameters(snapshot, codes=["P_B", "KHONG_CO"])
    assert result.status == "partial"
    assert [m.field for m in result.missing_data] == ["KHONG_CO"]
    assert [i.code for i in result.issues] == [ErrorCode.PLAYBOOK_MISSING_DATA]
    assert [p.code for p in result.data.parameters] == ["P_B"]


def test_get_parameters_unknown_group_is_missing(snapshot):
    result = playbook_get_parameters(snapshot, group="vong_lap")
    assert result.status == "partial" and result.data.parameters == []
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA


def test_query_catalog_filters_and_paging(snapshot):
    result = playbook_query_catalog(
        snapshot, "protective_device", {"kind": "mcb", "in_a_min": 10}, offset=0, limit=2
    )
    assert [i.catalog_id for i in result.data.items] == ["MCB-1P-10A", "MCB-1P-16A"]
    assert result.page.total == 3 and result.page.next_offset == 2
    assert {i.code for i in result.issues} == {ErrorCode.PLAYBOOK_UNVERIFIED}


def test_query_catalog_rejects_unknown_filter(snapshot):
    with pytest.raises(ValueError, match="Bộ lọc không hợp lệ"):
        playbook_query_catalog(snapshot, "protective_device", {"color": "red"})


def test_registered_tools_hide_snapshot_and_return_tool_result(snapshot):
    registry = ToolRegistry()
    register_playbook_tools(registry, snapshot)
    schemas = {s["name"]: s for s in registry.schemas()}
    assert set(schemas) == {"playbook_get_parameters", "playbook_query_catalog"}
    assert "snapshot" not in schemas["playbook_get_parameters"]["parameters"]["properties"]
    ok = registry.execute("playbook_get_parameters", {"codes": ["P_C"]})
    assert ok["status"] == "ok" and ok["data"]["parameters"][0]["value_text"] == "true"
    bad = registry.execute("playbook_query_catalog", {"category": "cable", "filters": {"x": 1}})
    assert bad["status"] == "error" and bad["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


# --- AC4: orchestrator ghim playbook_revision thật -----------------------------------


class CapturingRunner:
    def __init__(self):
        self.contexts = []

    async def run(self, context):
        self.contexts.append(context)
        return RunOutcome(text="ok")


def test_orchestrator_pins_playbook_revision():
    client = fake_client()
    projects, revisions = ProjectStore(client), RevisionStore(client)
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    projects.create_state(project_id, architecture_file_id=str(uuid.uuid4()), model_revision="m")
    repo = PlaybookRepository(client)
    runner = CapturingRunner()
    orchestrator = Orchestrator(
        projects,
        revisions,
        runners={Stage.DEVICES: runner},
        questionnaire_source=lambda pid: 1,
        playbook_source=lambda pid: repo.snapshot(pid).playbook_revision,
    )
    orchestrator.sync_questionnaire(project_id)
    asyncio.run(orchestrator.run_stage(project_id, Stage.DEVICES, "chạy"))
    pinned = runner.contexts[0].playbook_revision
    assert pinned == build_snapshot(sample_tables()).playbook_revision
    assert repo.load(pinned).playbook_revision == pinned


# --- AC3: không còn Excel ------------------------------------------------------------


def test_no_excel_dependency():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = " ".join(pyproject["project"]["dependencies"])
    assert "openpyxl" not in deps
    assert "playbook_path" not in Settings.model_fields
    skip = {".venv", ".uv-cache", ".git", "data", ".python"}
    offenders = [
        str(path.relative_to(ROOT))
        for path in ROOT.rglob("*.py")
        if not (set(path.relative_to(ROOT).parts) & skip)
        and path.relative_to(ROOT).as_posix() != "scripts/check_architecture.py"
        and path.resolve() != Path(__file__).resolve()
        and re.search(r"^\s*(from|import)\s+openpyxl", path.read_text(encoding="utf-8"), re.M)
    ]
    assert offenders == []
    assert not (ROOT / "scripts" / "import_playbook.py").exists()


def test_thread_safe_client_reads_tables_in_parallel_same_snapshot():
    """Client an toàn luồng (``ThreadLocalClient``) → đọc song song bằng pool giữ lâu dài,
    kết quả giống hệt đọc tuần tự. Client thường giữ đọc tuần tự (HTTP/2 dùng chung không an toàn)."""
    import threading

    from database.playbook_store import PARALLEL_READS
    from database.supabase_client import ThreadLocalClient

    shared = fake_client()
    threads: set[str] = set()

    def factory():
        threads.add(threading.current_thread().name)
        return shared

    parallel = PlaybookRepository(ThreadLocalClient(factory))
    assert parallel.max_workers == PARALLEL_READS
    assert PlaybookRepository(shared).max_workers == 1

    first = parallel.read_tables()
    assert first == PlaybookRepository(shared).read_tables()
    assert list(first) == list(SNAPSHOT_TABLES)
    assert threads and all(name.startswith("playbook-read") for name in threads)
    pool = parallel._pool
    assert parallel.read_tables() == first and parallel._pool is pool  # pool dùng lại
    assert parallel.snapshot("p") == PlaybookRepository(shared).snapshot("p")
