"""F047 — form, thêm/sửa/xóa và Undo/Redo qua API (fake store; không cần mạng)."""

from __future__ import annotations

from tests.integration.api.test_stage_routes import (  # noqa: F401
    HALL,
    app,
    create_project,
    submit_questionnaire,
)
from tests.support.stage_api import draft, run_stage
from tools.phase1.placement_drafts import device_id_for


def test_form_edit_undo_redo_and_approve(app):  # noqa: F811
    api, client, _settings = app
    project_id = create_project(api)
    submit_questionnaire(api, project_id)
    run_stage(api, project_id)
    base = f"/projects/{project_id}/stages/devices"
    start = api.get(f"{base}/draft").json()
    assert start["history"]["undo_version"] is None
    v0 = start["version"]
    outlet = next(
        d
        for d in draft(api, project_id, "devices")["payload"]["devices"]
        # Cố định một ổ: có ổ khác nằm dưới cửa sổ, nâng lên 1,0 m sẽ bị chặn đúng (trùng cửa sổ).
        if d["proposed_id"] == f"{HALL}:A1"
    )

    form = api.post(f"{base}/draft/form", json={"entity_id": outlet["device_id"]})
    assert form.status_code == 200, form.text
    height = next(f for f in form.json()["fields"] if f["key"] == "mounting_height_m")
    assert height["unit"] == "m" and form.json()["values"]["mounting_height_m"] > 0

    def operate(version, *ops):
        return api.post(
            f"{base}/draft/operations",
            json={
                "expected_version": version,
                "operations": [{"entity_type": "device", "reason": "x", **op} for op in ops],
            },
        )

    edited = operate(
        v0,
        {
            "op": "set",
            "entity_id": outlet["device_id"],
            "path": "form",
            "value": {"mounting_height_m": 1.0},
        },
    )
    assert edited.status_code == 200, edited.text
    removed = operate(v0 + 1, {"op": "remove", "entity_id": outlet["device_id"]})
    assert removed.status_code == 200, removed.text

    def heights():
        rows = draft(api, project_id, "devices")["payload"]["devices"]
        return {d["device_id"]: round(d["mounting_height_m"], 3) for d in rows}

    assert outlet["device_id"] not in heights()
    undo = api.post(f"{base}/draft/undo", json={"expected_version": v0 + 2})
    assert undo.status_code == 200, undo.text
    assert undo.json()["version"] == v0 + 3 and heights()[outlet["device_id"]] == 1.0
    undo = api.post(f"{base}/draft/undo", json={"expected_version": v0 + 3}).json()
    assert heights()[outlet["device_id"]] == round(outlet["mounting_height_m"], 3)
    assert undo["history"] == {
        "undo_version": None,
        "redo_version": v0 + 1,
        "undo_count": 0,
        "redo_count": 2,
    }
    empty = api.post(f"{base}/draft/undo", json={"expected_version": v0 + 4})
    assert empty.status_code == 409 and empty.json()["error"]["code"] == "INVALID_TRANSITION"
    stale = api.post(f"{base}/draft/redo", json={"expected_version": v0})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    redo = api.post(f"{base}/draft/redo", json={"expected_version": v0 + 4})
    assert redo.status_code == 200 and heights()[outlet["device_id"]] == 1.0

    # Lịch sử chỉ thêm, không sửa; bản khôi phục ghi rõ nguồn.
    rows = [r for r in client.tables["design_revisions"] if r["stage"] == "devices"]
    assert [r["version"] for r in rows] == list(range(1, v0 + 6))
    assert rows[-1]["restored_from"]["version"] == v0 + 1

    # Cao độ khác playbook chỉ cảnh báo → vẫn duyệt được; duyệt xong không undo được nữa.
    latest = api.get(f"{base}/draft").json()
    errors = [i for i in latest["validation"]["issues"] if i["severity"] == "error"]
    assert latest["validation"]["valid"], [(i["code"], i["message"], i.get("data")) for i in errors]
    approved = api.post(
        f"{base}/approve", json={"plan_id": latest["plan_id"], "version": latest["version"]}
    )
    assert approved.status_code == 200, approved.text
    late = api.post(f"{base}/draft/undo", json={"expected_version": latest["version"]})
    assert late.status_code == 409


def test_form_errors(app):  # noqa: F811
    api, _client, _settings = app
    project_id = create_project(api)
    base = f"/projects/{project_id}/stages"
    assert api.post(f"{base}/devices/draft/form", json={}).status_code == 404
    # M11: routing đã có form; chưa có draft thì 404 như devices
    assert api.post(f"{base}/routing/draft/form", json={}).status_code == 404
    submit_questionnaire(api, project_id)
    run_stage(api, project_id)
    missing = api.post(
        f"{base}/devices/draft/form", json={"entity_id": device_id_for(project_id, "khong-co")}
    )
    assert missing.status_code == 404
    no_point = api.post(
        f"{base}/devices/draft/form", json={"values": {"device_type": "outlet", "space_id": HALL}}
    )
    assert no_point.status_code == 422
