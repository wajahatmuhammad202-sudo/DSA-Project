import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from main import COOKIE, create_app

ORIGIN = "http://testserver"
HEAD = {"origin": ORIGIN}
USER = {"username": "orbit_1", "password": "exam-demo!1234"}


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "app.db"), api_key="", allowed=ORIGIN, limit=3)


@pytest.fixture
def c(app):
    with TestClient(app, headers=HEAD) as client:
        assert client.post("/api/session").is_success
        yield client


def test_isolation_upgrade(c, app):
    assert c.get("/health").json()["status"] == "ok"
    assert c.post("/api/tasks", json={"title": "private"}).is_success
    old = c.cookies.get(COOKIE)
    res = c.post("/api/auth/signup", json=USER)
    assert res.is_success and "HttpOnly" in res.headers["set-cookie"]
    assert not app.state.db.identify(old)
    assert app.state.db.credentials(USER["username"])["password_hash"].startswith("$argon2id$")
    c.post("/api/logout")
    assert c.get("/api/state").status_code == 401
    c.post("/api/session")
    assert not c.get("/api/state").json()["tasks"]
    assert c.patch("/api/tasks/1", json={"done": True}).status_code == 400
    assert (
        c.post("/api/auth/login", json={**USER, "password": "wrong password"}).status_code
        == 401
    )
    assert c.post("/api/auth/login", json=USER).is_success
    assert c.get("/api/state").json()["tasks"][0]["title"] == "private"


def test_origin_and_session(app, c):
    with (
        pytest.raises(WebSocketDisconnect),
        TestClient(app).websocket_connect("/ws", headers=HEAD),
    ):
        pass
    with (
        pytest.raises(WebSocketDisconnect),
        c.websocket_connect("/ws", headers={"origin": "https://other.example"}),
    ):
        pass
    assert c.post("/api/logout", headers={"origin": "null"}).status_code == 403
    with c.websocket_connect("/ws", headers=HEAD) as ws:
        c.post("/api/logout")
        ws.send_json({"text": "hello"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_secure_cookie(tmp_path):
    origin = "https://orbit.example"
    app = create_app(str(tmp_path / "secure.db"), api_key="", allowed=origin)
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        assert "Secure" in client.post("/api/session").headers["set-cookie"]


def test_chat_and_limits(c):
    with c.websocket_connect("/ws", headers=HEAD) as ws:
        ws.send_json({"text": "a" * 4001})
        assert ws.receive_json()["type"] == "error"
        chat = None
        for _ in range(3):
            ws.send_json({"text": "/calc 40+2", "chat": chat})
            assert ws.receive_json() == {"type": "tool", "name": "calculator"}
            assert ws.receive_json()["text"] == "40+2 = 42"
            chat = ws.receive_json()["chat"]
        ws.send_json({"text": "hello", "chat": chat})
        assert "Limit" in ws.receive_json()["text"]
    assert len(c.get(f"/api/chats/{chat}").json()) == 6
    assert c.get("/api/lab").json()["used"] == 3
    assert c.delete(f"/api/chats/{chat}").status_code == 409
    assert c.delete(f"/api/chats/{chat}?confirm={chat}").is_success


def test_tools_and_rest(c):
    assert c.get("/api/commands?q=/ca").json()[0]["cmd"] == "/calc"
    assert c.post("/api/notes", json={"body": "blue tree"}).is_success
    assert c.get("/api/notes?q=tree").json()[0]["body"] == "blue tree"
    assert c.patch("/api/notes/1", json={"body": "yellow"}).is_success
    assert not c.get("/api/notes?q=tree").json()
    assert c.delete("/api/notes/1?confirm=1").is_success
    out = c.post("/api/message", json={"text": "/task high Demo"}).json()
    assert out[-1]["type"] == "done"
    assert c.patch("/api/tasks/1", json={"deps": [1]}).status_code == 400
    res = c.post("/api/undo")
    assert res.status_code == 409
    assert c.post("/api/undo?confirm=" + str(res.json()["action"])).is_success
    assert c.get("/api/state").json()["tasks"] == []
