"""Mock external ticket API (in-memory) plus the reliable submit() state machine."""
import threading

from app import store

FAIL_NEXT = False  # pipeline sets True to simulate: ticket stored, then timeout raised once


class TicketTimeout(Exception):
    pass


class TicketRejected(Exception):
    """Definite rejection by the ticket API (the only cause of FAILED)."""


_lock = threading.Lock()
_by_request = {}   # request_id -> ticket dict
_notes = {}        # ticket_number -> [notes]
_counter = [2000]


def reset():
    global FAIL_NEXT
    with _lock:
        _by_request.clear()
        _notes.clear()
        _counter[0] = 2000
        FAIL_NEXT = False
    try:
        store.reset_tickets()
    except Exception:
        pass


def create_ticket(user, category, priority, summary, request_id, simulate_timeout=False):
    """simulate_timeout: store the ticket, then raise a timeout (scenario 9). Per call, so a
    concurrent request can never consume another request's simulated failure."""
    global FAIL_NEXT
    with _lock:
        t = _by_request.get(request_id)
        if t is None:
            _counter[0] += 1
            t = {"ticket_number": "INC-%d" % _counter[0], "request_id": request_id, "user": user,
                 "category": category, "priority": priority, "summary": summary, "status": "Open"}
            _by_request[request_id] = t
        if simulate_timeout or FAIL_NEXT:
            FAIL_NEXT = False
            raise TicketTimeout("simulated timeout")
        return {"ticket_number": t["ticket_number"], "request_id": request_id}


def lookup_ticket(request_id):
    with _lock:
        t = _by_request.get(request_id)
        return dict(t) if t else None


def add_note(ticket_number, note):
    with _lock:
        if not any(t["ticket_number"] == ticket_number for t in _by_request.values()):
            # directory tickets (e.g. INC-1042) are accepted by the mock as well
            if not str(ticket_number).startswith("INC-"):
                return False
        _notes.setdefault(ticket_number, []).append(note)
        return True


def notes_for(ticket_number):
    with _lock:
        return list(_notes.get(ticket_number, []))


def all_tickets():
    with _lock:
        return [dict(t) for t in _by_request.values()]


def _retry_limit():
    try:
        from app.policy import load_policy
        return int(load_policy().get("limits", {}).get("ticket_retries", 1))
    except Exception:
        return 1


def _created(request_id, user, category, number, attempts, summary=None):
    store.set_ticket_state(request_id, "CREATED", ticket_number=number, attempts=attempts)
    try:
        store.record_ticket(user, category, number, request_id, summary=summary)
    except Exception:
        pass
    return {"state": "CREATED", "ticket_number": number}


def submit(user, category, priority, summary, request_id, simulate_timeout=False):
    store.new_request(request_id, user)  # PENDING persisted BEFORE the API call
    retries = _retry_limit()
    attempts = 0
    state = "PENDING"
    while attempts <= retries:
        attempts += 1
        try:
            if simulate_timeout and attempts == 1:
                res = create_ticket(user, category, priority, summary, request_id, simulate_timeout=True)
            else:
                res = create_ticket(user, category, priority, summary, request_id)
            return _created(request_id, user, category, res["ticket_number"], attempts, summary)
        except TicketRejected:
            store.set_ticket_state(request_id, "FAILED", attempts=attempts)
            return {"state": "FAILED", "ticket_number": None}
        except Exception:  # timeout or anything unexpected: outcome unknown, never FAILED
            state = "UNKNOWN"
            store.set_ticket_state(request_id, "UNKNOWN", attempts=attempts)
            found = None
            try:
                found = lookup_ticket(request_id)
            except Exception:
                pass
            if found:
                return _created(request_id, user, category, found["ticket_number"], attempts, summary)
            # not found: loop retries with the same request_id (idempotent)
    return {"state": state, "ticket_number": None}


def reconcile():
    """Resolve PENDING/UNKNOWN records by looking up their request_id."""
    n = 0
    for r in store.pending_requests():
        found = lookup_ticket(r["request_id"])
        if found:
            _created(r["request_id"], r["user"], found.get("category"), found["ticket_number"],
                     r.get("attempts") or 0)
            n += 1
        else:
            store.set_ticket_state(r["request_id"], "UNKNOWN")
    return n
