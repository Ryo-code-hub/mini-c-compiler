"""本地 Web 演示界面测试（成员 D）：真实起一个随机端口的 HTTP 服务。"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any

import pytest

from src import pipeline, web_app
from tests.conftest import FakeCompileError, install_fake_compiler


@pytest.fixture
def base_url():
    server = web_app.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def request_json(url: str, payload: Any = None) -> tuple[int, dict]:
    data = None
    headers = {}
    if payload is not None:
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        else:
            data = payload
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_index_page(base_url) -> None:
    with urllib.request.urlopen(base_url + "/", timeout=10) as response:
        html = response.read().decode("utf-8")
    assert response.status == 200
    assert "mini-C" in html
    assert "Token" in html


def test_health_endpoint(base_url) -> None:
    status, data = request_json(base_url + "/api/health")
    assert status == 200
    assert data["ok"] is True
    assert data["total"] == len(data["checks"])
    assert any(check["name"] == "Python" for check in data["checks"])


def test_rules_endpoint(base_url) -> None:
    status, data = request_json(base_url + "/api/rules")
    assert status == 200
    assert data["ok"] is True
    assert set(data) >= {"lexer", "parser"}
    assert "exists" in data["lexer"]


def test_examples_endpoint(base_url) -> None:
    status, data = request_json(base_url + "/api/examples")
    assert status == 200
    names = [item["name"] for item in data["examples"]]
    assert "demo.minic" in names


def test_compile_endpoint(fake_compiler, base_url) -> None:
    status, data = request_json(
        base_url + "/api/compile",
        {"source": "int n;\nn = 3;", "do_opt": False, "do_build": False},
    )
    assert status == 200
    assert data["ok"] is True
    assert data["tokens"][-1]["type"] == "EOF"
    assert data["ast"]["node_type"] == "Program"
    assert "define i32 @main" in data["ir"]
    assert data["report"]["stages"]["lex"]["ok"] is True
    assert data["images"] or data["dot_sources"]


def test_compile_auto_degrades_without_llvm(fake_compiler, monkeypatch, base_url) -> None:
    monkeypatch.setattr(pipeline, "toolchain_available", lambda name: False)
    state, data = request_json(base_url + "/api/compile", {"source": "int n;\nn = 3;"})
    assert state == 200
    assert data["ok"] is True
    assert "define i32 @main" in data["ir"]
    assert any("opt" in warning or "clang" in warning for warning in data["warnings"])


def test_compile_semantic_error_payload(monkeypatch, base_url) -> None:
    def broken_check(ast):
        raise FakeCompileError("变量 x 未声明", 2, 3)

    install_fake_compiler(monkeypatch, semantics=broken_check)
    status, data = request_json(
        base_url + "/api/compile",
        {"source": "x = 1;", "do_opt": False, "do_build": False},
    )
    assert status == 200
    assert data["ok"] is False
    assert data["stage"] == "语义分析"
    assert data["line"] == 2 and data["col"] == 3
    assert "第 2 行" in data["formatted"]


def test_compile_rejects_empty_source(base_url) -> None:
    status, data = request_json(base_url + "/api/compile", {"source": "   "})
    assert status == 400
    assert data["ok"] is False


def test_compile_rejects_bad_json(base_url) -> None:
    status, data = request_json(base_url + "/api/compile", b"not json")
    assert status == 400
    assert "JSON" in data["error"]


def test_unknown_path_returns_404(base_url) -> None:
    status, data = request_json(base_url + "/api/unknown")
    assert status == 404
    assert data["ok"] is False
