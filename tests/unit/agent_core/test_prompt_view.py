"""M60 — tab Dev: đúng thứ lõi gửi cho provider, cần xác thực, không lộ gì riêng."""

from __future__ import annotations

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from agent_core.context import NUDGE, REVIEW_TEXT
from agent_core.providers.scripted import Step
from agent_core.tools import STAGES, Toolbox
from api.app import create_app
from tests.evals.world import EvalHouse
from tests.support.agent import FAKE_KEY, said
from tests.support.mcp_harness import make_backend
from tests.unit.api.test_flow_ui import NODE, STATIC
from workflow.host_tools import HostTools

TOKEN = "tok-m60-bi-mat"


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    settings, _client, backend = make_backend(
        tmp_path_factory.mktemp("dev"), api_token=TOKEN, supabase_key="sb_secret_m60"
    )
    with TestClient(create_app(settings, backend=backend)) as client:  # chưa có khóa model
        assert client.app.state.agent is None
        yield client


def read(api, stage):
    found = api.get(f"/dev/prompt?stage={stage}", headers={"Authorization": f"Bearer {TOKEN}"})
    assert found.status_code == 200, found.text
    return found.json()


def shape(tools):
    return [{k: t[k] for k in ("name", "description", "parameters")} for t in tools]


def test_it_is_what_the_loop_sends_to_the_model(api, tmp_path):
    world = EvalHouse(tmp_path).world("devices")
    _o, _h, provider = world.run([Step(text="Chào.")], world.turn(said("Chào")))
    [request] = provider.requests
    found = read(api, "devices")
    assert "\n\n---\n\n".join(p["text"] for p in found["system"]) == request.system
    assert shape(found["tools"]) == shape(request.tools)


@pytest.mark.parametrize("stage", STAGES)
def test_every_stage_can_be_read_without_a_model_key(api, stage):
    found = read(api, stage)
    toolbox = Toolbox(_host(api), "", stage)
    assert [t["name"] for t in found["tools"]] == [s["name"] for s in toolbox.schemas()]
    titles = [p["title"] for p in found["system"]]
    assert titles[:2] == ["RULES", "electrical-design"] and len(titles) == 2 + (
        stage != "questionnaire"
    )
    for part in (*found["system"], *found["reminders"], *found["guides"]):
        assert part["chars"] == len(part["text"]) and part["tokens"] > 0
    each = sum(p["tokens"] for p in (*found["system"], *found["tools"]))
    assert found["tokens_each_call"] == pytest.approx(each, rel=0.02)


def _host(api):
    state = api.app.state
    return HostTools(state.backend, state.settings, runtime=state.runtime)


def test_reminders_and_error_guides_are_the_real_ones(api):
    found = read(api, "panels")
    texts = [p["text"] for p in found["reminders"]]
    assert REVIEW_TEXT in texts and REVIEW_TEXT.startswith(NUDGE)
    assert any("basis=own_initiative" in t and "MA_LOI" in t for t in texts)
    guides = {p["title"]: p["text"] for p in found["guides"]}
    assert guides == _host(api).issue_guides(guides) and len(guides) > 5


def test_it_needs_the_token(api):
    assert api.get("/dev/prompt").status_code == 401
    assert api.get("/dev/prompt", headers={"X-API-Key": "sai"}).status_code == 401


def test_unknown_stage_is_refused(api):
    found = api.get("/dev/prompt?stage=../x", headers={"X-API-Key": TOKEN})
    assert found.status_code == 400


def test_nothing_private_is_in_it(tmp_path):
    settings, _client, backend = make_backend(
        tmp_path,
        api_token=TOKEN,
        supabase_key="sb_secret_m60",
        llm_base_url="http://127.0.0.1:9/v1",
        llm_api_key=FAKE_KEY,
        llm_model="model-gia-m60",
    )
    with TestClient(create_app(settings, backend=backend)) as client:
        body = "".join(json.dumps(read(client, s), ensure_ascii=False) for s in STAGES)
    for secret in (TOKEN, "sb_secret_m60", FAKE_KEY, "model-gia-m60", str(tmp_path)):
        assert secret not in body


RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const p = (title, text) => ({ title, text, chars: text.length, tokens: 2 });
const view = { system: [p("RULES", "Trả lời <b>ngắn</b>")], reminders: [], guides: [p("NO_ROUTE", "Đổi trục")],
  tools: [{ name: "design_review", description: "List", parameters: { stage: 1 }, chars: 1200, tokens: 480 }] };
console.log(JSON.stringify({ all: ui.devGroups(view), some: ui.devGroups(view, " TRỤC "), param: ui.devGroups(view, "stage") }));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_quick_search_looks_everywhere(tmp_path):
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(STATIC / "ui.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=True,
    )  # fmt: skip
    out = json.loads(done.stdout)
    assert [len(g["items"]) for g in out["all"]] == [1, 1, 0, 1]
    assert "1 mục · ~480 token" in out["all"][1]["note"]
    assert out["all"][1]["items"][0]["size"] == "1,200 ký tự · ~480 token"
    assert [len(g["items"]) for g in out["some"]] == [0, 0, 0, 1]
    assert [len(g["items"]) for g in out["param"]] == [0, 1, 0, 0]


def test_the_page_shows_it_as_plain_text():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "dev.js").read_text(encoding="utf-8")
    assert 'data-view="dev-view"' in page and 'id="dev-search"' in page
    assert "innerHTML" not in script and "insertAdjacent" not in script and "textContent" in script
