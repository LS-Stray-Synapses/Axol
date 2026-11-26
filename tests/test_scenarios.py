"""AXOL_SCENARIOS=1 (end-to-end UI tests only): "/scenario <name>" runs a scripted
turn instead of the model, so the browser tests need no GPU."""

import importlib
import json

import pytest
from fastapi.testclient import TestClient

PW = "correct horse battery"
ORIGIN = {"origin": "http://localhost:5173"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("axol")
    (tmp / "mcp.json").write_text(json.dumps({"mcpServers": {}}))
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("AXOL_DATA_DIR", str(tmp / "data"))
        mp.setenv("AXOL_WORKSPACE_DIR", str(tmp / "ws"))
        mp.setenv("AXOL_MCP_CONFIG", str(tmp / "mcp.json"))
        mp.setenv("AXOL_OLLAMA_URL", "")
        mp.setenv("AXOL_LLAMA_URL", "http://127.0.0.1:9/v1")  # no model at all
        mp.setenv("AXOL_SCENARIOS", "1")
        import mock_server
        ms = importlib.reload(mock_server)
        with TestClient(ms.app) as c:
            ms.ACCOUNTS.create_user("e2e", PW, "admin")
            r = c.post("/api/login", json={"username": "e2e", "password": PW}, headers=ORIGIN)
            c.headers.update(ORIGIN | {"cookie": f"axol_session={r.cookies['axol_session']}"})
            c.cookies.clear()
            yield c


def test_the_model_counts_as_ready(client):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()  # model_list
        assert ws.receive_json() == {"type": "model_status", "model": "bonsai-2:27b", "state": "ready"}


def test_a_scenario_runs_without_a_model(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user_message", "text": "/scenario basic", "conversation_id": "c1"})
        kinds = []
        while (m := ws.receive_json())["type"] != "status" or m["state"] != "idle":
            kinds.append(m["type"])

    assert "text" in kinds and "done" in kinds and "error" not in kinds
