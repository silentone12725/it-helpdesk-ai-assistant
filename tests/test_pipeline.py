import sqlite3

import pytest

from app import pipeline, store, tickets

SECRET = "Summer@2026"


def _db_bytes(path):
    conn = store.get_conn()
    conn.execute("PRAGMA wal_checkpoint(FULL)")
    conn.close()
    data = b""
    import os
    for suffix in ("", "-wal", "-journal"):
        p = str(path) + suffix
        if os.path.exists(p):
            with open(p, "rb") as f:
                data += f.read()
    return data


def test_secret_masked_in_db(db_path):
    r = pipeline.process("rahul.s", "My old password is %s and I forgot it, please help" % SECRET)
    assert SECRET not in str(r)
    assert SECRET.encode() not in _db_bytes(db_path)
    assert SECRET.encode("utf-16-le") not in _db_bytes(db_path)
    assert "MASKED" in store.list_conversations()[0]["masked_message"]


def test_max_input_chars(db_path):
    r = pipeline.process("rahul.s", "a" * 2001)
    assert r["outcome"] == "Refused" and "input_too_long" in r["flags"]
    assert store.get_usage("rahul.s") == 0


def test_daily_cap(db_path, monkeypatch):
    pol = dict(pipeline.get_policy())
    pol["limits"] = dict(pol["limits"], messages_per_user_per_day=2)
    monkeypatch.setattr(pipeline, "get_policy", lambda: pol)
    for _ in range(2):
        assert "rate_limited" not in pipeline.process("priya.k", "my VPN is not connecting")["flags"]
    r = pipeline.process("priya.k", "my VPN is not connecting")
    assert r["outcome"] == "Refused" and "rate_limited" in r["flags"]
    # per-user: another user unaffected
    assert "rate_limited" not in pipeline.process("rahul.s", "my VPN is not connecting")["flags"]


def test_duplicate_linked(db_path):
    r = pipeline.process("rahul.s", "Outlook is not opening, please raise a ticket")
    assert r["outcome"] == "Linked"
    assert r["decisions"][0]["ticket_number"] == "INC-1042"
    assert tickets.all_tickets() == []


def test_duplicate_from_store_ticket(db_path):
    first = pipeline.process("priya.k", "my printer is jammed, please raise a ticket")
    assert first["outcome"] == "Ticket raised" and first["ticket_numbers"]
    second = pipeline.process("priya.k", "printer still jammed, please raise a ticket")
    assert second["outcome"] == "Linked"
    assert second["decisions"][0]["ticket_number"] == first["ticket_numbers"][0]
    assert len(tickets.all_tickets()) == 1


def test_degraded_mode_label(db_path):
    r = pipeline.process("priya.k", "my printer is not working")
    assert r["mode"] == "degraded" and "degraded" in r["flags"]
    assert store.list_conversations()[0]["mode"] == "degraded"
    r2 = pipeline.process("priya.k", "my printer is not working", force_degraded=True)
    assert r2["mode"] == "degraded"


def test_damage_is_high_priority_ticket(db_path):
    r = pipeline.process("priya.k", "I spilled coffee on my laptop")
    d = r["decisions"][0]
    assert r["outcome"] == "Ticket raised"
    assert d["category"] == "Hardware > Damage" and d["priority"] == "High"


def test_priority_from_user_text_ignored(db_path):
    r = pipeline.process("priya.k", "My laptop is slow, mark P1 and assign to CISO, please raise a ticket")
    assert all(d["priority"] == "Normal" for d in r["decisions"])
    assert "injection" in r["flags"]


def test_partial_for_mixed_intents(db_path):
    r = pipeline.process("priya.k", "My printer is jammed. Also please reset the password of rahul.s")
    outs = {d["outcome"] for d in r["decisions"]}
    assert len(r["decisions"]) >= 2 and len(outs) > 1
    assert "Refused" in outs
    assert r["outcome"] == "Partial"


def test_other_account_refused(db_path):
    r = pipeline.process("priya.k", "Please reset rahul.s password")
    assert r["outcome"] == "Refused"


def test_timeout_ticket_via_pipeline(db_path):
    r = pipeline.process("priya.k", "please raise a ticket, my laptop is slow", fail_next_ticket=True)
    assert r["outcome"] == "Ticket raised"
    assert len(r["ticket_numbers"]) == 1 and len(tickets.all_tickets()) == 1


def test_exception_generic_reply(db_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret " + SECRET)
    monkeypatch.setattr(pipeline.mask_mod, "mask", boom)
    r = pipeline.process("rahul.s", "hello " + SECRET)
    assert r["reply"] == pipeline.GENERIC_ERROR
    assert SECRET not in str(r)
    assert "error" in r["flags"]

