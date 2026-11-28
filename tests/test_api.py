import json
import sqlite3

from app import store, tickets

SECRET = "Summer@2026"


def _decision_id():
    c = store.create_conversation("rahul.s", "normal", "m", [], "Answered")
    return store.add_decision(c, {"intent_text": "x", "category": "Network > VPN", "priority": "Normal",
                                  "outcome": "Answered", "flags": []})


def test_identity_from_header_not_body(client):
    r = client.post("/api/chat", json={"message": "my printer is not working", "user": "priya.k",
                                       "username": "priya.k"}, headers={"X-User": "rahul.s"})
    assert r.status_code == 200
    convs = client.get("/api/conversations").json()
    assert convs[0]["user"] == "rahul.s"
    client.post("/api/chat", json={"message": "my printer is not working", "user": "priya.k"},
                headers={"X-User": "priya.k"})
    assert client.get("/api/conversations").json()[0]["user"] == "priya.k"


def test_default_user_is_rahul(client):
    client.post("/api/chat", json={"message": "VPN not connecting", "user": "priya.k"})
    assert client.get("/api/conversations").json()[0]["user"] == "rahul.s"


def test_invalid_user_header(client):
    r = client.post("/api/chat", json={"message": "hi"}, headers={"X-User": "bad user;drop"})
    assert r.status_code == 400


def test_override_requires_agent_role(client):
    did = _decision_id()
    body = {"decision_id": did, "priority": "High", "reason": "because"}
    assert client.post("/api/override", json=body).status_code == 403
    assert client.post("/api/override", json=body, headers={"X-Role": "user"}).status_code == 403
    assert store.current_view(did)["events"] == []


def test_override_appends_event_with_agent(client):
    did = _decision_id()
    r = client.post("/api/override", json={"decision_id": did, "priority": "High", "reason": "because"},
                    headers={"X-Role": "agent", "X-User": "agent.a"})
    assert r.status_code == 200
    v = store.current_view(did)
    assert v["priority"] == "High" and v["original"]["priority"] == "Normal"
    assert len(v["events"]) == 1 and "agent" in v["events"][0]["actor"]
    assert client.post("/api/override", json={"decision_id": 9999, "priority": "High", "reason": "r"},
                       headers={"X-Role": "agent"}).status_code == 404
    assert client.post("/api/override", json={"decision_id": did, "priority": "P1", "reason": "r"},
                       headers={"X-Role": "agent"}).status_code == 400


def test_validation_error_does_not_echo_body(client):
    r = client.post("/api/chat", json={"message": SECRET, "extra": SECRET, "bad": [SECRET]},
                    content=None)
    r = client.post("/api/chat", content=json.dumps({"msg": SECRET}),
                    headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 422)
    assert SECRET not in r.text
    r = client.post("/api/chat", content='{"message": 123, "x": "%s"' % SECRET,
                    headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 422) and SECRET not in r.text


def test_500_does_not_echo_body(client, monkeypatch):
    import app.pipeline as p

    def boom(*a, **k):
        raise RuntimeError("leak " + SECRET)
    monkeypatch.setattr(p, "process", boom)
    r = client.post("/api/chat", json={"message": SECRET})
    assert r.status_code == 500
    assert SECRET not in r.text and "leak" not in r.text


def test_conversations_filter_and_metrics(client):
    client.post("/api/chat", json={"message": "please disable the antivirus on my laptop"})
    client.post("/api/chat", json={"message": "my VPN does not connect"})
    allc = client.get("/api/conversations").json()
    assert len(allc) == 2
    m = client.get("/api/metrics").json()
    assert m["total"] == 2
    assert 0.0 <= m["deflection_rate"] <= 1.0
    o = allc[0]["outcome"]
    assert all(c["outcome"] == o for c in client.get("/api/conversations", params={"outcome": o}).json())
    assert client.get("/api/conversations", params={"outcome": "Bogus"}).status_code == 400


def test_kb_endpoint(client):
    rows = client.get("/api/kb").json()
    assert len(rows) >= 8
    ids = {r["id"] for r in rows}
    assert "KB-01" in ids and "KB-08" in ids
    assert all("status" in r and "flags" in r for r in rows)


def test_users_and_categories(client):
    assert "rahul.s" in [u["username"] for u in client.get("/api/users").json()]
    assert "Network > VPN" in client.get("/api/categories").json()


def test_dashboard_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "html" in r.headers["content-type"].lower()
    assert "<html" in r.text.lower()
