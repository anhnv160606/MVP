"""Lệnh ``python -m tests.evals run`` qua HTTP thật tới một máy chủ giả trên localhost. Không gọi model nào."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from config.settings import Settings
from tests.evals.__main__ import main

KEY = "khoa-gia-de-thu-987654"


class Model(BaseHTTPRequestHandler):
    status = 200
    asked: list[dict[str, Any]] = []

    def log_message(self, *_arguments: Any) -> None: ...

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).asked.append(body)
        if self.status != 200:
            self.send_response(self.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": f"wrong key {KEY}"}}).encode())
            return
        if body.get("tool_choice") == "required" or len(body["tools"]) == 1:
            call = {
                "name": "ping" if len(body["tools"]) == 1 else "answer_directly",
                "arguments": "{}",
            }
            delta = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": call}]}
            reason = "tool_calls"
        else:
            # model chép lại khóa: báo cáo không được chứa nó
            delta = {"content": f"Tôi giúp bạn phần thiết bị và tủ điện. {KEY}"}
            reason = "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        base = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "gia"}
        usage = {"prompt_tokens": 1000, "completion_tokens": 20, "total_tokens": 1020}
        for more in (
            {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]},
            {"choices": [], "usage": usage},
        ):
            self.wfile.write(f"data: {json.dumps({**base, **more})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def model(monkeypatch, tmp_path) -> Iterator[type[Model]]:
    Model.status, Model.asked = 200, []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = Settings(
        _env_file=None,
        llm_base_url=f"http://127.0.0.1:{server.server_port}/v1",
        llm_api_key=KEY,
        llm_model="model/gia",
    )
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr("tests.evals.__main__.Settings", lambda: settings)
    monkeypatch.setattr("tests.evals.__main__.OUT", tmp_path / "runs")
    yield Model
    server.shutdown()
    server.server_close()


def test_run_saves_a_report_without_the_key_then_show_and_compare_read_it(model, tmp_path, capsys):
    argv = ["run", "--only", "chao-hoi", "--max-tokens", "900000", "--label", "thử"]
    assert main([*argv, "--trials", "2", "--jobs", "2"]) == 0
    folder = next((tmp_path / "runs").iterdir())
    found = json.loads((folder / "run.json").read_text("utf-8"))
    assert found["summary"]["score"] == 100 and found["summary"]["tokens"] == 2 * 2 * 1020
    assert not found["summary"]["tokens_estimated"] and found["label"] == "thử"
    for path in folder.iterdir():
        assert KEY not in path.read_text("utf-8"), path.name
    assert main(["show", "chao-hoi"]) == 0
    assert main(["compare", str(folder), str(folder)]) == 0
    text = capsys.readouterr().out
    assert KEY not in text
    assert "answer_directly" in text and "khác biệt bên dưới chỉ là ngẫu nhiên" in text


def test_a_wrong_key_stops_the_run_and_is_not_the_agents_fault(model, tmp_path, capsys):
    model.status = 401
    assert (
        main(["run", "--only", "bang-hoi-trong-chat", "--trials", "3", "--max-tokens", "9000000"])
        == 2
    )
    assert len(model.asked) == 1
    out = capsys.readouterr().out
    assert "LLM_AUTH_FAILED" in out and "HỎNG" not in out and KEY not in out


def test_the_token_cap_is_never_passed(model, tmp_path, capsys):
    """Trần nhỏ hơn mức một lượt có thể tiêu thì không gọi lần nào."""
    assert main(["run", "--only", "chao-hoi", "--max-tokens", "5000"]) == 2
    assert model.asked == [] and "token" in capsys.readouterr().out


def test_ping_checks_that_the_model_can_call_tools(model, capsys):
    assert main(["doctor", "--ping"]) == 0
    assert "gọi tool được" in capsys.readouterr().out


def test_nothing_is_called_without_consent_or_a_key(model, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert main(["run", "--only", "chao-hoi"]) == 2
    monkeypatch.setattr("tests.evals.__main__.Settings", lambda: Settings(_env_file=None))
    assert main(["run", "--only", "chao-hoi", "--max-tokens", "900000"]) == 2
    assert main(["doctor"]) == 1
    assert model.asked == []
    told = capsys.readouterr()
    assert "--max-tokens" in told.err and "LLM_API_KEY" in told.err
