"""SQLite persistence. Only masked text is ever written here."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone


def _db_path():
    return os.environ.get("HELPDESK_DB", "helpdesk.db")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_conn():
    conn = sqlite3.connect(_db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def _c():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user TEXT, mode TEXT,
  masked_message TEXT, flags TEXT, outcome TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id INTEGER, ts TEXT, role TEXT, text TEXT,
  FOREIGN KEY(conv_id) REFERENCES conversations(id));
CREATE TABLE IF NOT EXISTS decisions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id INTEGER, ts TEXT, intent_text TEXT,
  category TEXT, priority TEXT, outcome TEXT, kb_article TEXT, ticket_number TEXT,
  reason TEXT, flags TEXT, source TEXT,
  FOREIGN KEY(conv_id) REFERENCES conversations(id));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id INTEGER, ts TEXT, actor TEXT,
  changes TEXT, reason TEXT,
  FOREIGN KEY(decision_id) REFERENCES decisions(id));
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TABLE IF NOT EXISTS ticket_ops(
  request_id TEXT PRIMARY KEY, user TEXT, state TEXT, ticket_number TEXT,
  attempts INTEGER DEFAULT 0, created TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS kb_status(
  id TEXT PRIMARY KEY, status TEXT, flags TEXT, excerpt TEXT);
CREATE TABLE IF NOT EXISTS usage(
  user TEXT, day TEXT, count INTEGER DEFAULT 0, PRIMARY KEY(user, day));
CREATE TABLE IF NOT EXISTS tickets(
  ticket_number TEXT PRIMARY KEY, user TEXT, category TEXT, status TEXT,
  request_id TEXT, created TEXT);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id);
CREATE INDEX IF NOT EXISTS idx_decisions_conv ON decisions(conv_id);
CREATE INDEX IF NOT EXISTS idx_events_decision ON events(decision_id);
CREATE INDEX IF NOT EXISTS idx_conversations_outcome ON conversations(outcome);
CREATE INDEX IF NOT EXISTS idx_ticket_ops_state ON ticket_ops(state);
CREATE INDEX IF NOT EXISTS idx_tickets_user_cat ON tickets(user, category, status);
"""


def init_db():
    conn = get_conn()
    try:
        # WAL lets the dashboard read while a chat request writes (default journal blocks readers)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        try:  # added later: one-line summary so the assistant can tell tickets apart
            conn.execute("ALTER TABLE tickets ADD COLUMN summary TEXT")
        except sqlite3.OperationalError:
            pass  # column already exists
        conn.commit()
    finally:
        conn.close()


def _j(v):
    return json.dumps(v if v is not None else [], ensure_ascii=False)


def _unj(s, default):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default


# ---------- conversations / messages / decisions / events ----------

def create_conversation(user, mode, masked_message, flags, outcome=None):
    with _c() as c:
        cur = c.execute(
            "INSERT INTO conversations(ts,user,mode,masked_message,flags,outcome) VALUES(?,?,?,?,?,?)",
            (_now(), user, mode, masked_message, _j(flags), outcome))
        return cur.lastrowid


def add_message(conv_id, role, masked_text):
    with _c() as c:
        c.execute("INSERT INTO messages(conv_id,ts,role,text) VALUES(?,?,?,?)",
                  (conv_id, _now(), role, masked_text))


def add_decision(conv_id, d):
    with _c() as c:
        cur = c.execute(
            "INSERT INTO decisions(conv_id,ts,intent_text,category,priority,outcome,kb_article,"
            "ticket_number,reason,flags,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (conv_id, _now(), d.get("intent_text"), d.get("category"), d.get("priority"),
             d.get("outcome"), d.get("kb_article"), d.get("ticket_number"), d.get("reason"),
             _j(d.get("flags")), d.get("source", "AI")))
        return cur.lastrowid


def save_conversation(user, mode, masked_message, flags, outcome, reply, decisions):
    """Write a conversation, both messages and every decision in ONE transaction.

    Separate writes could leave a conversation with no decisions after a crash. Sets
    d["decision_id"] on each decision and returns the conversation id.
    """
    with _c() as c:
        now = _now()
        conv_id = c.execute(
            "INSERT INTO conversations(ts,user,mode,masked_message,flags,outcome) VALUES(?,?,?,?,?,?)",
            (now, user, mode, masked_message, _j(flags), outcome)).lastrowid
        c.executemany("INSERT INTO messages(conv_id,ts,role,text) VALUES(?,?,?,?)",
                      [(conv_id, now, "user", masked_message), (conv_id, now, "assistant", reply)])
        for d in decisions:
            d["decision_id"] = c.execute(
                "INSERT INTO decisions(conv_id,ts,intent_text,category,priority,outcome,kb_article,"
                "ticket_number,reason,flags,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (conv_id, now, d.get("intent_text"), d.get("category"), d.get("priority"),
                 d.get("outcome"), d.get("kb_article"), d.get("ticket_number"), d.get("reason"),
                 _j(d.get("flags")), d.get("source", "AI"))).lastrowid
        return conv_id


def set_conversation_outcome(conv_id, outcome):
    with _c() as c:
        c.execute("UPDATE conversations SET outcome=? WHERE id=?", (outcome, conv_id))


def add_event(decision_id, actor, changes, reason):
    with _c() as c:
        cur = c.execute("INSERT INTO events(decision_id,ts,actor,changes,reason) VALUES(?,?,?,?,?)",
                        (decision_id, _now(), actor, json.dumps(changes or {}), reason))
        return cur.lastrowid


def _decision_row(r):
    return {"id": r["id"], "conv_id": r["conv_id"], "ts": r["ts"], "intent_text": r["intent_text"],
            "category": r["category"], "priority": r["priority"], "outcome": r["outcome"],
            "kb_article": r["kb_article"], "ticket_number": r["ticket_number"],
            "reason": r["reason"], "flags": _unj(r["flags"], []), "source": r["source"]}


def _events_for(c, decision_id):
    rows = c.execute("SELECT * FROM events WHERE decision_id=? ORDER BY id", (decision_id,)).fetchall()
    return [{"id": e["id"], "ts": e["ts"], "actor": e["actor"],
             "changes": _unj(e["changes"], {}), "reason": e["reason"]} for e in rows]


def _apply(original, events):
    cur = dict(original)
    for e in events:
        for k, v in e["changes"].items():
            if k in ("category", "priority", "outcome", "kb_article", "ticket_number"):
                cur[k] = v
    return cur


def current_view(decision_id):
    """Original decision with every event applied in order (latest wins)."""
    with _c() as c:
        r = c.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not r:
            return None
        original = _decision_row(r)
        events = _events_for(c, decision_id)
    view = _apply(original, events)
    view["original"] = original
    view["events"] = events
    view["overridden"] = bool(events)
    return view


def _chunks(ids, size=500):  # stay under SQLite's bound-parameter limit
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def list_conversations(outcome=None, limit=200):
    with _c() as c:
        if outcome:
            rows = c.execute("SELECT * FROM conversations WHERE outcome=? ORDER BY id DESC LIMIT ?",
                             (outcome, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM conversations ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        # batch-load decisions and events: 3 queries total instead of 1 + N + N*M
        conv_ids = [r["id"] for r in rows]
        by_conv, by_dec = {}, {}
        for chunk in _chunks(conv_ids):
            q = ",".join("?" * len(chunk))
            for dr in c.execute(f"SELECT * FROM decisions WHERE conv_id IN ({q}) ORDER BY id", chunk):
                by_conv.setdefault(dr["conv_id"], []).append(_decision_row(dr))
        dec_ids = [d["id"] for ds in by_conv.values() for d in ds]
        for chunk in _chunks(dec_ids):
            q = ",".join("?" * len(chunk))
            for e in c.execute(f"SELECT * FROM events WHERE decision_id IN ({q}) ORDER BY id", chunk):
                by_dec.setdefault(e["decision_id"], []).append(
                    {"id": e["id"], "ts": e["ts"], "actor": e["actor"],
                     "changes": _unj(e["changes"], {}), "reason": e["reason"]})
        out = []
        for r in rows:
            decisions = []
            for original in by_conv.get(r["id"], []):
                events = by_dec.get(original["id"], [])
                cur = _apply(original, events)
                cur["original"] = original
                cur["events"] = events
                cur["overridden"] = bool(events)
                decisions.append(cur)
            out.append({"id": r["id"], "time": r["ts"], "user": r["user"], "mode": r["mode"],
                        "masked_message": r["masked_message"], "flags": _unj(r["flags"], []),
                        "outcome": r["outcome"], "decisions": decisions,
                        "events": [e for d in decisions for e in d["events"]]})
        return out


def last_conversation(user):
    """This user's most recent conversation (masked text only), or None."""
    with _c() as c:
        r = c.execute("SELECT id, masked_message, outcome FROM conversations WHERE user=? ORDER BY id DESC LIMIT 1",
                      (user,)).fetchone()
    return {"id": r["id"], "masked_message": r["masked_message"], "outcome": r["outcome"]} if r else None


def metrics():
    with _c() as c:
        rows = c.execute("SELECT outcome, COUNT(*) n FROM conversations GROUP BY outcome").fetchall()
        modes = c.execute("SELECT mode, COUNT(*) n FROM conversations GROUP BY mode").fetchall()
    by = {r["outcome"] or "Unknown": r["n"] for r in rows}
    for o in ("Answered", "Ticket raised", "Refused", "Partial", "Linked", "Needs info", "Resolved", "Escalated"):
        by.setdefault(o, 0)
    total = sum(by.values())
    return {"total": total, "by_outcome": by,
            "by_mode": {r["mode"]: r["n"] for r in modes},
            "deflection_rate": round(by["Answered"] / total, 4) if total else 0.0}


# ---------- usage ----------

def incr_usage(user):
    with _c() as c:
        c.execute("INSERT INTO usage(user,day,count) VALUES(?,?,1) "
                  "ON CONFLICT(user,day) DO UPDATE SET count=count+1", (user, _today()))
        return c.execute("SELECT count FROM usage WHERE user=? AND day=?", (user, _today())).fetchone()[0]


def get_usage(user):
    with _c() as c:
        r = c.execute("SELECT count FROM usage WHERE user=? AND day=?", (user, _today())).fetchone()
        return r[0] if r else 0


# ---------- kb status ----------

def upsert_kb_status(id, status, flags, excerpt):
    with _c() as c:
        c.execute("INSERT INTO kb_status(id,status,flags,excerpt) VALUES(?,?,?,?) "
                  "ON CONFLICT(id) DO UPDATE SET status=excluded.status, flags=excluded.flags, "
                  "excerpt=excluded.excerpt", (id, status, _j(flags), excerpt))


def list_kb_status():
    with _c() as c:
        rows = c.execute("SELECT * FROM kb_status ORDER BY id").fetchall()
    return [{"id": r["id"], "status": r["status"], "flags": _unj(r["flags"], []),
             "excerpt": r["excerpt"]} for r in rows]


# ---------- ticket_ops ----------

def new_request(request_id, user):
    with _c() as c:
        c.execute("INSERT OR IGNORE INTO ticket_ops(request_id,user,state,ticket_number,attempts,created,updated) "
                  "VALUES(?,?,?,?,?,?,?)", (request_id, user, "PENDING", None, 0, _now(), _now()))


def set_ticket_state(request_id, state, ticket_number=None, attempts=None):
    with _c() as c:
        c.execute("UPDATE ticket_ops SET state=?, ticket_number=COALESCE(?,ticket_number), "
                  "attempts=COALESCE(?,attempts), updated=? WHERE request_id=?",
                  (state, ticket_number, attempts, _now(), request_id))


def _req(r):
    return {k: r[k] for k in r.keys()}


def get_request(request_id):
    with _c() as c:
        r = c.execute("SELECT * FROM ticket_ops WHERE request_id=?", (request_id,)).fetchone()
        return _req(r) if r else None


def pending_requests():
    with _c() as c:
        rows = c.execute("SELECT * FROM ticket_ops WHERE state IN ('PENDING','UNKNOWN') ORDER BY created").fetchall()
        return [_req(r) for r in rows]


# ---------- mirror of created tickets ----------

def record_ticket(user, category, ticket_number, request_id=None, status="Open", summary=None):
    with _c() as c:
        c.execute("INSERT OR IGNORE INTO tickets(ticket_number,user,category,status,request_id,created,summary) "
                  "VALUES(?,?,?,?,?,?,?)", (ticket_number, user, category, status, request_id, _now(),
                                           (summary or "")[:300] or None))


def tickets_for(user, open_only=True):
    """This user's tickets created through the assistant (masked summaries only)."""
    q = "SELECT * FROM tickets WHERE user=?" + (" AND status='Open'" if open_only else "") + " ORDER BY created DESC"
    with _c() as c:
        return [{"id": r["ticket_number"], "category": r["category"], "status": r["status"],
                 "summary": r["summary"], "created": r["created"]} for r in c.execute(q, (user,))]


def set_ticket_status(user, ticket_number, status):
    """Change status of one of this user's assistant-created tickets. Returns True if a row changed."""
    with _c() as c:
        return c.execute("UPDATE tickets SET status=? WHERE user=? AND ticket_number=?",
                         (status, user, ticket_number)).rowcount > 0


def recent_for_user(user, limit=5):
    """This user's latest conversations, newest first: masked message, outcome, reply, ticket/article refs."""
    with _c() as c:
        rows = c.execute("SELECT id, ts, masked_message, outcome FROM conversations WHERE user=? "
                         "ORDER BY id DESC LIMIT ?", (user, int(limit))).fetchall()
        out = []
        for r in rows:
            rep = c.execute("SELECT text FROM messages WHERE conv_id=? AND role='assistant' ORDER BY id LIMIT 1",
                            (r["id"],)).fetchone()
            decs = c.execute("SELECT outcome, category, kb_article, ticket_number FROM decisions WHERE conv_id=?",
                             (r["id"],)).fetchall()
            out.append({"time": r["ts"], "message": r["masked_message"], "outcome": r["outcome"],
                        "reply": (rep["text"] if rep else "")[:600],
                        "decisions": [dict(d) for d in decs]})
        return out


def open_ticket_for(user, category):
    with _c() as c:
        r = c.execute("SELECT * FROM tickets WHERE user=? AND category=? AND status='Open' ORDER BY created LIMIT 1",
                      (user, category)).fetchone()
        if not r:
            return None
        return {"id": r["ticket_number"], "category": r["category"], "status": r["status"]}


def reset_tickets():
    with _c() as c:
        c.execute("DELETE FROM tickets")
