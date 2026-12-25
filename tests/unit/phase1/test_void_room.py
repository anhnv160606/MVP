"""M19 — engine chiếu sáng và form kỹ sư trên ``ctr_tran_gia_hop_ky_thuat.ifc`` (PHÒNG KHÁCH có thông tầng)."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts.common import ErrorCode
from database.playbook_store import build_snapshot
from ifc_engine.reader import BuildingReader
from tests.support.playbook_fixture import one_run_tables
from tests.unit.phase1.test_placement_validate import MODEL, make_service
from tools.phase1.device_form import DeviceForms
from tools.phase1.engine_run import EngineRun
from tools.phase1.room_tools import RoomTools

CTR = Path(__file__).resolve().parents[2] / "fixtures" / "ctr_tran_gia_hop_ky_thuat.ifc"


@pytest.fixture(scope="module")
def tools():
    reader = BuildingReader(CTR, MODEL)
    return RoomTools(make_service(reader, snapshot=build_snapshot(one_run_tables())))


@pytest.fixture(scope="module")
def living(tools):
    return next(s.space_id for s in tools.service.spaces() if s.long_name == "PHÒNG KHÁCH")


def test_no_ceiling_device_floats_in_the_void(tools, living):
    run = EngineRun(tools)
    run._each_room("chieu_sang", run._lights)  # cả lượt chạy mất hơn 2 phút vì đọc hình mọi cửa
    result = run.result
    geometry = tools.service.geometry(living)
    lights = [p for p in result.proposals if p.device_type == "light" and p.space_id == living]
    assert lights
    for lamp in lights:
        zone = geometry.ceiling_at(lamp.position.x, lamp.position.y)
        assert zone.kind == "tran" and lamp.host_id == zone.host_id
        assert lamp.position.z == pytest.approx(zone.bottom_z_m, abs=1e-3)
    notes = [n for n in result.notes if n.code == ErrorCode.LIGHTING_VOID_UNLIT]
    # HỘP KỸ THUẬT tầng 1 cũng thông lên tầng 2 qua lỗ sàn
    shaft = next(
        s.space_id
        for s in tools.service.spaces()
        if s.long_name == "HỘP KỸ THUẬT" and s.bbox.min.z < 1
    )
    assert {n.space_id for n in notes} == {living, shaft}
    assert "16.9 m² thông tầng" in next(n.message for n in notes if n.space_id == living)
    report = tools.service.placement_validate(result.proposals).data
    assert "ceiling" not in {i.data.get("check") for i in report.issues}


def test_engineer_light_in_the_void_snaps_to_the_real_roof(tools, living):
    form = DeviceForms(tools)
    void = next(z for z in tools.service.geometry(living).ceiling_zones if z.kind == "thong_tang")
    host, position, _yaw = form.locate(living, "light", None, -7.0, -2.5, None)
    assert (host, position.z) == (void.host_id, pytest.approx(void.bottom_z_m))
    _host, low, _yaw = form.locate(living, "light", None, -7.0, -2.5, 3.13)
    lamp = {
        "proposed_id": "x1",
        "device_type": "light",
        "space_id": living,
        "host_id": void.host_id,
        "position": low.model_dump(),
    }
    report = tools.service.placement_validate([lamp]).data
    assert not report.valid
    assert [i.data["check"] for i in report.issues if i.code == ErrorCode.PLACEMENT_INVALID] == [
        "ceiling"
    ]
