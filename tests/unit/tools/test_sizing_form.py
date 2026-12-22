"""M11 — form chọn cáp, CB, vỏ tủ từ catalog (``tools/phase3/sizing_form.py``)."""

from __future__ import annotations

import pytest

from tests.unit.tools.test_sizing_drafts import make_service
from tools.phase3.sizing_form import SizingForms
from workflow.draft_history import draft_history


def save(service, entity_type, entity_id, value):
    op = {
        "op": "set",
        "entity_type": entity_type,
        "entity_id": entity_id,
        "path": "form",
        "value": value,
        "reason": "kỹ sư",
    }
    ops = SizingForms(service).operations([op])
    return service.modify(int(service.latest()["version"]), ops, "engineer")[0]


@pytest.fixture
def service():
    svc, _client, _revisions = make_service()
    svc.sizing_run()
    return svc


def line(service, owner):
    return next(x for x in service.payload_of(service.latest()).lines if x.owner_id == owner)


def test_line_form_lists_only_usable_catalog_items(service):
    form = SizingForms(service).form("line", "C2", {})
    fields = {f.key: f for f in form.fields}
    cables = [o.value for o in fields["cable_catalog_id"].options]
    assert form.values["cable_catalog_id"] in cables
    assert not any("XLPE" in c for c in cables)  # khác cách điện của tuyến
    breakers = [o.value for o in fields["protection_catalog_id"].options]
    assert breakers and all(b.startswith("RCBO") for b in breakers)  # nhóm RCBO từng mạch
    assert "Ib" in form.notes[0]


def test_every_listed_option_can_be_saved_and_is_locked(service):
    form = SizingForms(service).form("line", "C1", {})
    for field in form.fields:
        for option in field.options:
            save(service, "line", form.entity_id, {field.key: option.value})
    after = line(service, "C1")
    assert after.cable.catalog_id == form.fields[0].options[-1].value
    assert after.protection.catalog_id == form.fields[1].options[-1].value
    assert after.meta.locked_fields == ["cable.catalog_id", "protection.catalog_id"]


def test_cabinet_form_and_rejections(service):
    form = SizingForms(service).form("panel", "P1", {})
    other = next(
        o.value for o in form.fields[0].options if o.value != form.values["cabinet_catalog_id"]
    )
    save(service, "panel", "P1", {"cabinet_catalog_id": other})
    chosen = service.payload_of(service.latest()).panel_selections[0]
    assert chosen.cabinet_catalog_id == other
    assert chosen.meta.locked_fields == ["cabinet_catalog_id"]
    assert draft_history(service.revisions.rows["sizing"]).undo_count == 1
    with pytest.raises(ValueError, match="không hợp lệ"):
        save(service, "line", "C1", {"cable_catalog_id": "MCB-1P-32A"})
    with pytest.raises(ValueError):
        SizingForms(service).form("line", None, {})
