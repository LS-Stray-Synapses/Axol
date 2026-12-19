import asyncio
"""Logins, sessions and per-user data, through the real harness app.

The server runs against throwaway folders, an empty MCP config and no model,
so these tests need no GPU, no network and none of your data.
"""

import importlib
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

PW = "correct horse battery"
ORIGIN = {"origin": "http://localhost:5173"}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("axol")
    (tmp / "mcp.json").write_text(json.dumps({"mcpServers": {}}))
    (tmp / "data").mkdir()
    (tmp / "data" / "memory.md").write_text("- legacy fact\n")  # single-user data from before
    (tmp / "workspace").mkdir()
    (tmp / "workspace" / "old-note.md").write_text("from before accounts")

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("AXOL_DATA_DIR", str(tmp / "data"))
        mp.setenv("AXOL_WORKSPACE_DIR", str(tmp / "workspace"))
        mp.setenv("AXOL_MCP_CONFIG", str(tmp / "mcp.json"))
        mp.setenv("AXOL_OLLAMA_URL", "http://127.0.0.1:9/v1")  # so there are 3 models to switch between
        mp.setenv("AXOL_LLAMA_URL", "http://127.0.0.1:9/v1")  # nothing there
        mp.setenv("AXOL_ALLOWED_ORIGINS", "http://localhost:5173")
        mp.setenv("AXOL_JOBS", "local")  # file tools in-process: no launcher in tests

        import mock_server
        mock_server = importlib.reload(mock_server)
        with TestClient(mock_server.app) as client:
            yield mock_server, client, tmp


def login(client, username, password=PW) -> str:
    client.cookies.clear()
    r = client.post("/api/login", json={"username": username, "password": password}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    token = r.cookies["axol_session"]
    client.cookies.clear()
    return token


def get(client, path, token):
    client.cookies.set("axol_session", token)
    try:
        return client.get(path)
    finally:
        client.cookies.clear()


def post(client, path, token, body=None):
    client.cookies.set("axol_session", token)
    try:
        return client.post(path, json=body or {}, headers=ORIGIN)
    finally:
        client.cookies.clear()


def ws(client, token):
    return client.websocket_connect("/ws", headers=ORIGIN | {"cookie": f"axol_session={token}"})


def receive_until(conn, kind):
    while True:
        m = conn.receive_json()
        if m["type"] == kind:
            return m


def call(conn, name, args=None):
    conn.send_json({"type": "call_operation", "request_id": name, "name": name, "args": args or {}})
    return receive_until(conn, "operation_result")


# --------------------------------------------------------------------------- first admin

def test_before_setup_me_says_setup_is_needed(server):
    _, client, _ = server
    r = client.get("/api/me")

    assert r.status_code == 401
    assert r.json()["setup"] is True


def test_setup_with_a_wrong_token_fails(server):
    _, client, _ = server
    r = client.post("/api/setup", json={"token": "nope", "username": "lenos", "password": PW}, headers=ORIGIN)

    assert r.status_code == 400


def test_setup_creates_the_first_admin_and_moves_old_data(server):
    ms, client, tmp = server
    token = ms.ACCOUNTS.setup_token()

    r = client.post("/api/setup", json={"token": token, "username": "Lenos", "password": PW}, headers=ORIGIN)
    client.cookies.clear()

    assert r.status_code == 200 and r.json()["user"] == {"username": "lenos", "role": "admin"}
    lenos = ms.ACCOUNTS.by_name("lenos")
    assert (tmp / "data" / "users" / lenos.id / "memory.md").read_text() == "- legacy fact\n"
    assert (tmp / "workspace" / lenos.id / "old-note.md").exists()
    assert ms.ACCOUNTS.setup_token() is None


# --------------------------------------------------------------------------- logging in

def test_cookie_is_httponly_and_samesite_strict(server):
    _, client, _ = server
    client.cookies.clear()
    r = client.post("/api/login", json={"username": "lenos", "password": PW}, headers=ORIGIN)
    client.cookies.clear()
    cookie = r.headers["set-cookie"].lower()

    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert "secure" not in cookie  # plain http in tests


def test_me_after_login(server):
    _, client, _ = server
    token = login(client, "lenos")

    r = get(client, "/api/me", token)

    assert r.json()["user"] == {"username": "lenos", "role": "admin"}


def test_wrong_password_gives_the_same_answer_as_unknown_user(server):
    _, client, _ = server
    a = client.post("/api/login", json={"username": "lenos", "password": "wrong password!"}, headers=ORIGIN)
    b = client.post("/api/login", json={"username": "nobody-here", "password": PW}, headers=ORIGIN)

    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_api_posts_from_another_site_are_refused(server):
    _, client, _ = server
    r = client.post("/api/login", json={"username": "lenos", "password": PW}, headers={"origin": "https://evil.example"})

    assert r.status_code == 403


def test_too_many_failures_must_wait(server):
    ms, client, _ = server
    ms.ACCOUNTS.create_user("guessme", PW, "user")
    for _ in range(5):
        client.post("/api/login", json={"username": "guessme", "password": "wrong password!"}, headers=ORIGIN)

    r = client.post("/api/login", json={"username": " GuessMe ", "password": PW}, headers=ORIGIN)

    assert r.status_code == 429
    ms.LIMITER._failures.clear()  # don't slow the other tests


def test_logout_ends_the_session(server):
    _, client, _ = server
    token = login(client, "lenos")

    post(client, "/api/logout", token)

    assert get(client, "/api/me", token).status_code == 401


# --------------------------------------------------------------------------- the socket

def test_socket_without_a_session_is_refused(server):
    _, client, _ = server
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers=ORIGIN) as conn:
            conn.receive_json()


def test_socket_with_a_session_works(server):
    _, client, _ = server
    with ws(client, login(client, "lenos")) as conn:
        assert conn.receive_json()["type"] == "model_list"


def test_plugins_need_a_session(server):
    _, client, _ = server
    client.cookies.clear()

    assert client.get("/plugins/example-tab/ui.js").status_code == 401
    ok = get(client, "/plugins/example-tab/ui.js", login(client, "lenos"))
    assert ok.status_code == 200


# --------------------------------------------------------------------------- per-user data

@pytest.fixture(scope="module")
def maria(server):
    ms, _, _ = server
    return ms.ACCOUNTS.create_user("maria", PW, "user")


def test_each_person_sees_only_their_own_memory_and_files(server, maria):
    ms, client, tmp = server
    (tmp / "workspace" / maria.id).mkdir(parents=True, exist_ok=True)
    (tmp / "workspace" / maria.id / "marias.md").write_text("hers")

    with ws(client, login(client, "maria")) as conn:
        assert call(conn, "memory.read")["result"] == "(nothing saved yet)"
        assert call(conn, "workspace.list")["result"] == ["marias.md"]
        assert call(conn, "workspace.read", {"path": "../" + ms.ACCOUNTS.by_name("lenos").id + "/old-note.md"})["ok"] is False


def test_someone_elses_conversation_id_touches_only_your_own_data(server, maria):
    ms, client, tmp = server
    lenos = ms.ACCOUNTS.by_name("lenos")
    lenos_log = tmp / "data" / "users" / lenos.id / "sessions" / "shared-id.jsonl"

    with ws(client, login(client, "lenos")) as conn:
        conn.send_json({"type": "user_message", "text": "hello", "conversation_id": "shared-id"})
        receive_until(conn, "error")  # no model in tests: the turn ends in an error, but is logged
        receive_until(conn, "status")
    before = lenos_log.read_text()

    with ws(client, login(client, "maria")) as conn:
        assert call(conn, "sessions.delete", {"id": "shared-id"})["result"] is False
        conn.send_json({"type": "user_message", "text": "hi from maria", "conversation_id": "shared-id"})
        receive_until(conn, "error")

    assert lenos_log.read_text() == before
    assert (tmp / "data" / "users" / maria.id / "sessions" / "shared-id.jsonl").exists()


def test_model_choice_belongs_to_the_socket(server):
    _, client, _ = server
    token = login(client, "lenos")
    with ws(client, token) as a:
        a.receive_json()
        a.send_json({"type": "model_change", "model": "qwen3.5:4b"})
        call(a, "debug.echo")  # a round trip, so the change has been handled
        with ws(client, token) as b:
            assert b.receive_json()["selected"] == "bonsai-2:27b"


# --------------------------------------------------------------------------- chats stored on the server

def test_saved_chats_belong_to_their_owner(server, maria):
    _, client, _ = server
    lenos, marias = login(client, "lenos"), login(client, "maria")

    client.cookies.set("axol_session", lenos)
    r = client.put("/api/state/conversations", json={"value": '{"mine": "lenos"}'}, headers=ORIGIN)
    client.cookies.clear()

    assert r.status_code == 200
    assert get(client, "/api/state/conversations", lenos).json() == {"value": '{"mine": "lenos"}'}
    assert get(client, "/api/state/conversations", marias).json() == {"value": None}


def test_saved_chats_need_a_session_and_same_site(server):
    _, client, _ = server
    client.cookies.clear()

    assert client.get("/api/state/conversations").status_code == 401
    client.cookies.set("axol_session", login(client, "lenos"))
    r = client.put("/api/state/conversations", json={"value": "{}"}, headers={"origin": "https://evil.example"})
    client.cookies.clear()
    assert r.status_code == 403


# --------------------------------------------------------------------------- People (admins)

def test_users_cannot_manage_people(server, maria):
    _, client, _ = server
    with ws(client, login(client, "maria")) as conn:
        r = call(conn, "people.list")

    assert r["ok"] is False and "only admins" in r["error"]


def test_admin_invites_someone_and_the_link_works_once(server):
    _, client, _ = server
    with ws(client, login(client, "lenos")) as conn:
        r = call(conn, "people.invite", {"username": "Nikos"})
        people = call(conn, "people.list")["result"]
    link = r["result"]["link"]
    token = link.split("?invite=")[1]

    assert link.startswith("http://localhost:5173/?invite=")  # the admin's own address
    assert {"username": "nikos", "active": False} .items() <= next(p for p in people if p["username"] == "nikos").items()
    first = client.post("/api/invite", json={"token": token, "password": PW}, headers=ORIGIN)
    client.cookies.clear()
    again = client.post("/api/invite", json={"token": token, "password": PW}, headers=ORIGIN)
    assert first.status_code == 200 and first.json()["user"]["username"] == "nikos"
    assert again.status_code == 400
    login(client, "nikos")


def test_disabling_someone_closes_their_open_tab(server):
    ms, client, _ = server
    eleni = ms.ACCOUNTS.create_user("eleni", PW, "user")
    eleni_token, admin_token = login(client, "eleni"), login(client, "lenos")

    with ws(client, eleni_token) as hers:
        hers.receive_json()
        with ws(client, admin_token) as admin:
            assert call(admin, "people.disable", {"id": eleni.id})["ok"] is True
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                hers.receive_json()

    assert closed.value.code == 4401
    assert get(client, "/api/me", eleni_token).status_code == 401


def test_a_demoted_admin_loses_admin_powers_at_once(server):
    ms, client, _ = server
    kostas = ms.ACCOUNTS.create_user("kostas", PW, "admin")
    with ws(client, login(client, "kostas")) as his:
        his.receive_json()
        ms.ACCOUNTS.set_role(kostas.id, "user")
        r = call(his, "people.list")

    assert r["ok"] is False


def test_the_last_admin_is_protected_with_a_readable_message(server):
    ms, client, _ = server
    for p in ms.ACCOUNTS.list_users():  # leave lenos as the only admin
        if p["role"] == "admin" and p["username"] != "lenos":
            ms.ACCOUNTS.set_role(p["id"], "user")
    lenos = ms.ACCOUNTS.by_name("lenos")
    with ws(client, login(client, "lenos")) as conn:
        r = call(conn, "people.role", {"id": lenos.id, "role": "user"})

    assert r["ok"] is False and "last admin" in r["error"]


def test_deleting_someone_removes_their_data(server):
    ms, client, tmp = server
    temp = ms.ACCOUNTS.create_user("temp", PW, "user")
    with ws(client, login(client, "temp")) as conn:
        conn.receive_json()  # their folders now exist
    assert (tmp / "workspace" / temp.id).is_dir()

    with ws(client, login(client, "lenos")) as conn:
        assert call(conn, "people.delete", {"id": temp.id})["ok"] is True

    assert ms.ACCOUNTS.get(temp.id) is None
    assert not (tmp / "workspace" / temp.id).exists()
    assert not (tmp / "data" / "users" / temp.id).exists()


# --------------------------------------------------------------------------- plugins and debug

def test_users_only_see_and_load_approved_plugins(server, maria):
    ms, client, _ = server
    ms.ACCOUNTS.unapprove_plugin("example-tab")
    with ws(client, login(client, "maria")) as conn:
        assert "example-tab" not in [p["name"] for p in call(conn, "plugins.list")["result"]]
        refused = call(conn, "plugins.load", {"name": "example-tab"})
    with ws(client, login(client, "lenos")) as conn:
        everything = call(conn, "plugins.list")["result"]
        assert call(conn, "plugins.approve", {"name": "example-tab"})["ok"] is True
    with ws(client, login(client, "maria")) as conn:
        allowed = call(conn, "plugins.load", {"name": "example-tab"})

    assert refused["ok"] is False and "approved" in refused["error"]
    assert {"name": "example-tab", "approved": False}.items() <= next(p for p in everything if p["name"] == "example-tab").items()
    assert allowed["ok"] is True


def test_users_cannot_approve_plugins(server, maria):
    _, client, _ = server
    with ws(client, login(client, "maria")) as conn:
        assert call(conn, "plugins.approve", {"name": "crash-tab"})["ok"] is False


def test_debug_operations_are_for_admins(server, maria):
    _, client, _ = server
    with ws(client, login(client, "maria")) as conn:
        r = call(conn, "debug.echo", {"x": 1})

    assert r["ok"] is False and "only admins" in r["error"]


# --------------------------------------------------------------------------- found while proving it (Task 8)

def test_request_log_hides_link_tokens(server):
    import logging

    ms, _, _ = server
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("10.0.0.1:1", "GET", "/?invite=SECRET123&x=1", "1.1", 200), None)

    ms.RedactLinkTokens().filter(record)

    assert "SECRET123" not in record.getMessage()
    assert "invite=…" in record.getMessage()


def test_one_persons_typos_dont_lock_out_everyone(server):
    # Behind the container's port forwarding every request seems to come from the
    # same gateway address, so the per-address limit must not act like a global one.
    ms, client, _ = server
    ms.LIMITER._failures.clear()
    ms.ACCOUNTS.create_user("typist", PW, "user")
    for _ in range(6):
        client.post("/api/login", json={"username": "typist", "password": "wrong password!"}, headers=ORIGIN)

    r = client.post("/api/login", json={"username": "lenos", "password": PW}, headers=ORIGIN)
    client.cookies.clear()

    assert r.status_code == 200
    ms.LIMITER._failures.clear()


# ------------------------------------------------------------- each turn is a job

def test_a_turn_leaves_a_job_record(server):
    ms, client, _ = server
    lenos = ms.ACCOUNTS.by_name("lenos")
    with ws(client, login(client, "lenos")) as conn:
        conn.send_json({"type": "user_message", "text": "hello", "conversation_id": "job-record"})
        receive_until(conn, "error")                        # no model in tests
        receive_until(conn, "status")
    job = ms.JOBS.latest(lenos.id)
    assert (job["conversation"], job["profile"], job["state"]) == ("job-record", "files", "failed")
    assert job["ended"] is not None


class SlowAgent:
    """Stands in for the agent: streams forever, so the turn can be cancelled mid-way."""
    def __init__(self, real):
        self.models, self.model_name = real.models, real.model_name

    async def run_agent(self, *_, **__):
        while True:
            yield {"type": "text", "text": "."}
            await asyncio.sleep(0.05)
    
    async def split_request(self, *_, **__):
        return "not json"


@pytest.fixture
def slow_agent(server):
    """Swap in SlowAgent for one test. (monkeypatch can't restore attributes on app.state.)"""
    ms = server[0]
    real = ms.app.state.agent
    ms.app.state.agent = SlowAgent(real)
    yield
    ms.app.state.agent = real


def test_cancelling_a_turn_marks_the_job_stopped(server, slow_agent):
    ms, client, _ = server
    lenos = ms.ACCOUNTS.by_name("lenos")
    with ws(client, login(client, "lenos")) as conn:
        conn.send_json({"type": "user_message", "text": "go on forever", "conversation_id": "job-cancel"})
        receive_until(conn, "text")
        conn.send_json({"type": "cancel"})
        receive_until(conn, "done")
        receive_until(conn, "status")
    job = ms.JOBS.latest(lenos.id)
    assert (job["conversation"], job["state"]) == ("job-cancel", "stopped")


def test_a_turn_past_its_time_limit_is_stopped_with_a_reason(server, slow_agent, monkeypatch):
    ms, client, _ = server
    lenos = ms.ACCOUNTS.by_name("lenos")
    monkeypatch.setattr(ms, "JOB_SECONDS", 0.3)
    with ws(client, login(client, "lenos")) as conn:
        conn.send_json({"type": "user_message", "text": "go on forever", "conversation_id": "job-slow"})
        assert receive_until(conn, "error")["message"] == "stopped: this job reached its time limit of 10 minutes"
        receive_until(conn, "status")
    assert ms.JOBS.latest(lenos.id)["state"] == "stopped"
