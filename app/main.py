"""FastAPI app. Request bodies are never logged; errors are generic."""
import json
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import store, tickets

ROOT = Path(__file__).resolve().parent.parent
USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
OUTCOMES = ("Answered", "Ticket raised", "Refused", "Partial", "Linked", "Needs info", "Resolved", "Escalated")
PRIORITIES = ("Normal", "High")


def _load_json(rel):
    try:
        with open(ROOT / rel, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _categories():
    try:
        import yaml
        with open(ROOT / "config" / "categories.yaml", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict):
            data = data.get("categories", list(data.keys()))
        return [c if isinstance(c, str) else str(c.get("name", c)) for c in data]
    except Exception:
        return None


@asynccontextmanager
async def lifespan(app):
    store.init_db()
    kb = _load_json("config/kb.json") or []
    try:
        from app.kbscan import scan_all
        flags = scan_all(kb)
    except Exception:
        flags = {}
    for a in kb:
        try:
            store.upsert_kb_status(a["id"], a.get("status", "unknown"), flags.get(a["id"], []),
                                   a.get("approved_excerpt"))
        except Exception:
            pass
    try:
        tickets.reconcile()
    except Exception:
        pass
    yield


app = FastAPI(lifespan=lifespan)


class ChatBody(BaseModel):
    # hard cap well above the policy limit (2000): the pipeline still gives the polite
    # "too long" reply, but a multi-megabyte body is rejected before any processing
    message: str = Field(max_length=20000)
    new_ticket: bool = False  # "not the same issue": skip the duplicate link and raise a new ticket


class OverrideBody(BaseModel):
    decision_id: int
    category: Optional[str] = Field(default=None, max_length=100)
    priority: Optional[str] = Field(default=None, max_length=20)
    outcome: Optional[str] = Field(default=None, max_length=20)
    reason: str = Field(max_length=2000)


_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",  # responses carry (masked) user conversations
    "Content-Security-Policy": ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
}


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    for k, v in _SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


def _err(status, msg):
    return JSONResponse({"error": msg}, status_code=status)


@app.exception_handler(RequestValidationError)
async def _validation(request: Request, exc):  # default handler echoes the input body; do not
    return _err(400, "Invalid request.")


@app.exception_handler(StarletteHTTPException)
async def _http(request: Request, exc):
    return _err(exc.status_code, "Request failed.")


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc):
    return _err(500, "Something went wrong. Please try again or contact IT.")


def _user(x_user):
    u = (x_user or "rahul.s").strip()
    return u if USER_RE.match(u) else None


@app.post("/api/chat")
def chat(body: ChatBody, x_user: Optional[str] = Header(default=None)):
    user = _user(x_user)  # identity comes from the session header only, never the body
    if not user:
        return _err(400, "Invalid user.")
    try:
        from app.pipeline import process
        return process(user, body.message, new_ticket=body.new_ticket)
    except Exception:
        return _err(500, "Something went wrong. Please try again or contact IT.")


@app.get("/api/conversations")
def conversations(outcome: Optional[str] = None):
    if outcome and outcome not in OUTCOMES:
        return _err(400, "Invalid outcome.")
    return store.list_conversations(outcome or None)


@app.get("/api/metrics")
def metrics():
    return store.metrics()


@app.get("/api/kb")
def kb():
    titles = {a["id"]: a.get("title") for a in (_load_json("config/kb.json") or [])}
    rows = store.list_kb_status()
    for r in rows:
        r["title"] = titles.get(r["id"])
    return rows


@app.get("/api/users")
def users():
    d = (_load_json("config/directory.json") or {}).get("users", {})
    return [{"username": k, "name": v.get("name"), "department": v.get("department"),
             "role": "agent" if (k.startswith("agent.") or v.get("department") == "IT Service Desk")
             else "user"} for k, v in d.items()]


@app.get("/api/categories")
def categories():
    return _categories() or []


@app.post("/api/override")
def override(body: OverrideBody, x_role: Optional[str] = Header(default=None),
             x_user: Optional[str] = Header(default=None)):
    if (x_role or "").lower() != "agent":
        return _err(403, "Agent role required.")
    actor = _user(x_user)
    if not actor:
        return _err(400, "Invalid user.")
    if not body.reason.strip():
        return _err(400, "A reason is required.")
    changes = {}
    if body.category:
        cats = _categories()
        if cats and body.category not in cats:
            return _err(400, "Unknown category.")
        changes["category"] = body.category
    if body.priority:
        if body.priority not in PRIORITIES:
            return _err(400, "Invalid priority.")
        changes["priority"] = body.priority
    if body.outcome:
        if body.outcome not in OUTCOMES:
            return _err(400, "Invalid outcome.")
        changes["outcome"] = body.outcome
    if not changes:
        return _err(400, "No changes supplied.")
    if store.current_view(body.decision_id) is None:
        return _err(404, "Decision not found.")
    eid = store.add_event(body.decision_id, "agent:" + actor, changes, body.reason.strip()[:500])
    return {"event_id": eid, "decision": store.current_view(body.decision_id)}


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "dashboard.html")

