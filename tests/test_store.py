import sqlite3

import pytest

from app import store


def _decision(conv, outcome="Answered", **kw):
    d = {"intent_text": "x", "category": "Network > VPN", "priority": "Normal", "outcome": outcome,
         "kb_article": "KB-01", "ticket_number": None, "reason": "r", "flags": ["a"]}
    d.update(kw)
    return store.add_decision(conv, d)


def test_events_update_rejected(db_path):
    c = store.create_conversation("u", "normal", "m", [], "Answered")
    did = _decision(c)
    store.add_event(did, "agent:a", {"priority": "High"}, "why")
    conn = store.get_conn()
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE events SET actor='x'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM events")
    conn.close()
    assert len(store.current_view(did)["events"]) == 1


def test_current_view_keeps_original(db_path):
    c = store.create_conversation("u", "normal", "m", [], "Answered")
    did = _decision(c)
    store.add_event(did, "agent:a", {"priority": "High", "category": "Other > Other"}, "r1")
    store.add_event(did, "agent:a", {"priority": "Normal"}, "r2")
    v = store.current_view(did)
    assert v["priority"] == "Normal" and v["category"] == "Other > Other"
    assert v["original"]["priority"] == "Normal"
    assert v["original"]["category"] == "Network > VPN"
    assert v["overridden"] and len(v["events"]) == 2
    assert store.current_view(99999) is None


def test_list_conversations_includes_decisions_events(db_path):
    c = store.create_conversation("u", "degraded", "msg", ["f"], "Answered")
    did = _decision(c)
    store.add_event(did, "agent:a", {"outcome": "Refused"}, "r")
    rows = store.list_conversations()
    assert rows[0]["mode"] == "degraded" and rows[0]["flags"] == ["f"]
    assert rows[0]["decisions"][0]["outcome"] == "Refused"
    assert rows[0]["decisions"][0]["original"]["outcome"] == "Answered"
    assert len(rows[0]["events"]) == 1
    assert store.list_conversations("Answered")[0]["id"] == c


def test_usage_counters(db_path):
    assert store.get_usage("u") == 0
    assert store.incr_usage("u") == 1
    assert store.incr_usage("u") == 2
    assert store.incr_usage("v") == 1
    assert store.get_usage("u") == 2


def test_metrics_deflection(db_path):
    m = store.metrics()
    assert m["total"] == 0 and m["deflection_rate"] == 0.0
    for o in ("Answered", "Answered", "Ticket raised", "Refused"):
        store.create_conversation("u", "normal", "m", [], o)
    m = store.metrics()
    assert m["total"] == 4
    assert m["by_outcome"]["Answered"] == 2 and m["by_outcome"]["Linked"] == 0
    assert m["deflection_rate"] == 0.5


def test_kb_status_and_ticket_ops(db_path):
    store.upsert_kb_status("KB-01", "trusted", ["f"], None)
    store.upsert_kb_status("KB-01", "partial", [], "ex")
    rows = store.list_kb_status()
    assert len(rows) == 1 and rows[0]["status"] == "partial" and rows[0]["excerpt"] == "ex"
    store.new_request("r1", "u")
    assert store.get_request("r1")["state"] == "PENDING"
    assert [r["request_id"] for r in store.pending_requests()] == ["r1"]
    store.set_ticket_state("r1", "CREATED", ticket_number="INC-1", attempts=1)
    assert store.pending_requests() == []
    assert store.get_request("r1")["ticket_number"] == "INC-1"


def test_open_ticket_for(db_path):
    store.record_ticket("u", "Network > VPN", "INC-9", "r")
    assert store.open_ticket_for("u", "Network > VPN")["id"] == "INC-9"
    assert store.open_ticket_for("u", "Other > Other") is None
    assert store.open_ticket_for("v", "Network > VPN") is None
