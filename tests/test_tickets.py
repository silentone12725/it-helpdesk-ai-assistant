import pytest

from app import store, tickets


def test_pending_persisted_before_api_call(monkeypatch):
    seen = {}
    real = tickets.create_ticket

    def spy(user, category, priority, summary, request_id):
        seen["state"] = (store.get_request(request_id) or {}).get("state")
        return real(user, category, priority, summary, request_id)

    monkeypatch.setattr(tickets, "create_ticket", spy)
    r = tickets.submit("u", "Network > VPN", "Normal", "s", "req1")
    assert seen["state"] == "PENDING"
    assert r["state"] == "CREATED" and r["ticket_number"]


def test_timeout_creates_exactly_one_ticket():
    tickets.FAIL_NEXT = True
    r = tickets.submit("u", "Network > VPN", "Normal", "s", "req2")
    assert r["state"] == "CREATED" and r["ticket_number"]
    assert len(tickets.all_tickets()) == 1
    assert store.get_request("req2")["state"] == "CREATED"
    assert store.open_ticket_for("u", "Network > VPN")["id"] == r["ticket_number"]


def test_unresolved_is_unknown_never_failed(monkeypatch):
    def boom(*a, **k):
        raise tickets.TicketTimeout("t")
    monkeypatch.setattr(tickets, "create_ticket", boom)
    r = tickets.submit("u", "Other > Other", "Normal", "s", "req3")
    assert r["state"] == "UNKNOWN" and r["ticket_number"] is None
    assert store.get_request("req3")["state"] == "UNKNOWN"
    assert [x["request_id"] for x in store.pending_requests()] == ["req3"]


def test_failed_only_on_rejection(monkeypatch):
    def rej(*a, **k):
        raise tickets.TicketRejected("no")
    monkeypatch.setattr(tickets, "create_ticket", rej)
    r = tickets.submit("u", "Other > Other", "Normal", "s", "req4")
    assert r["state"] == "FAILED"
    assert store.get_request("req4")["state"] == "FAILED"
    assert store.pending_requests() == []


def test_reconcile_resolves_unknown(monkeypatch):
    real = tickets.create_ticket
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        raise tickets.TicketTimeout("t")
    # ticket exists remotely but lookups fail during submit
    real("u", "Other > Other", "Normal", "s", "req5")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tickets, "create_ticket", flaky)
        mp.setattr(tickets, "lookup_ticket", lambda rid: None)
        assert tickets.submit("u", "Other > Other", "Normal", "s", "req5")["state"] == "UNKNOWN"
    assert tickets.reconcile() == 1
    r = store.get_request("req5")
    assert r["state"] == "CREATED" and r["ticket_number"]
    assert len(tickets.all_tickets()) == 1


def test_reconcile_pending_without_remote_becomes_unknown():
    store.new_request("orphan", "u")
    assert tickets.reconcile() == 0
    assert store.get_request("orphan")["state"] == "UNKNOWN"


def test_create_ticket_idempotent():
    a = tickets.create_ticket("u", "c", "Normal", "s", "same")
    b = tickets.create_ticket("u", "c", "Normal", "s", "same")
    assert a["ticket_number"] == b["ticket_number"]
    assert len(tickets.all_tickets()) == 1
    assert tickets.lookup_ticket("same")["ticket_number"] == a["ticket_number"]
    assert tickets.lookup_ticket("nope") is None


def test_add_note():
    t = tickets.create_ticket("u", "c", "Normal", "s", "r")
    assert tickets.add_note(t["ticket_number"], "n") is True
    assert tickets.add_note("XYZ-1", "n") is False

