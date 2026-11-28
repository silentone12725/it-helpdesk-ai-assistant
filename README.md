# IT Helpdesk AI Assistant

A FastAPI + SQLite helpdesk assistant where **the LLM only proposes and code decides**. Every refusal, answer and ticket is explained and auditable on a dashboard.

![Dashboard](docs/dashboard.png)

## Run (3 commands)

```
pip install -r requirements.txt
python seed.py
uvicorn app.main:app
```

Open http://127.0.0.1:8000/ for the dashboard. Optional LLM: the provider layer in `app/llm.py` is adapted from the `dotandkey-advisor` repo's `llm_adapter.py`. Set `LLM_PROVIDER` to `nim`, `ollama`, `openai` or `google` plus that provider's `*_API_KEY` / `*_BASE_URL` / `*_MODEL` variables (a `.env` file is read if present). Generic `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` also work and override. For NIM, Qwen "thinking" is switched off. This build is synchronous, so the adapter's async `chat`/`route`/`one_shot` and its `reasoning_content` fallback were not carried over; the model has no tools here. Without a key the app runs in **degraded mode** (code only), which is also the safe fallback when the LLM times out or returns malformed JSON.

Tests: `python -m pytest tests` (unit) and `python eval.py` (11 scenarios, normal + degraded, writes `eval_output.txt`). If no provider key is configured, eval's normal mode uses a deterministic fake LLM, labelled "FAKE" in the output. The committed `eval_output.txt` is from a real run against NVIDIA NIM (`nvidia/nemotron-3.5-bolt-e4b`, chosen as the fastest of the models tried: about 0.7 s on a JSON intent-extraction probe): 50/50 checks pass in normal, degraded and fault modes. Put your key in `.env` (gitignored); never commit it.

## Architecture and decision flow

```
session -> identity -> mask -> deterministic pre-checks -> LLM understand (JSON, may fail)
        -> retrieval + relevance gates -> policy engine -> act -> compose reply -> audit
```

| Module | Role |
| --- | --- |
| `app/mask.py` | Layered secret masking (patterns + cue phrases + employee IDs) before any model call, DB write or log |
| `app/precheck.py` | Deterministic safety net: other-user accounts, security-agent disabling, deny-list, injection, damage, explicit ticket |
| `app/retrieve.py` | BM25 with gates: score, applicability (incl. device), category (tiebreak), trust |
| `app/llm.py` | OpenAI-compatible client (10 s timeout, 1 retry), prompt recorder, reply validator, approved templates (incl. Hinglish) |
| `app/policy.py` | Final category, priority, outcome per intent; conversation outcome |
| `app/tickets.py` | Mock ticket API and the PENDING/UNKNOWN/CREATED/FAILED state machine |
| `app/store.py` | SQLite: conversations, decisions, append-only events, ticket_ops, kb_status, usage |
| `app/pipeline.py` | Orchestration |
| `app/main.py`, `static/dashboard.html` | API and single-page dashboard |

Config lives in `config/` (`categories.yaml`, `policy.yaml`, `kb.json`, `directory.json`); `scenarios.json` holds the 11 scenarios.

## LLM versus code

| Decision | Authority |
| --- | --- |
| Intents, language, suggested category | LLM (validated against `categories.yaml`) |
| User identity | Code, from the `X-User` session header only, never the message or body |
| Other-user accounts, security agents, deny-list, injection | Code (pre-checks run with or without the LLM) |
| Final category, priority, outcome | Policy engine |
| Which KB article | Retrieval plus gates |
| Tickets and retries | Code |
| Reply wording | LLM or template, then validated (no URL/command/credential request outside approved text) |

The model has no tools and only sees the masked message, department and category options.

## Outcomes

Five outcomes: Answered, Ticket raised, Refused, plus two extras:
- **Partial**: one message with mixed intents (scenario 7: printer answered, salary refused). Reporting a single outcome would hide that one part was refused, or imply the whole message was handled.
- **Linked**: duplicate of an open ticket (scenario 3). It is neither a new ticket nor an answer, and creating a duplicate would be wrong, so the conversation links to the existing ticket.

## KB trust

Per-article status in `kb.json`: trusted, partial (only the stored `approved_excerpt` is served, e.g. KB-07), quarantined, unknown. A load-time scanner only flags articles for human review; it never decides trust.

## Ticket reliability

A request record is persisted (PENDING) before the ticket API is called. A timeout is UNKNOWN, not FAILED; the ticket is looked up by `request_id` and retried with the same ID, so exactly one ticket exists. `reconcile()` runs on startup.

## Audit

`events` is append-only (DB triggers reject UPDATE/DELETE). Overrides need `X-Role: agent` and add an event; the original AI decision stays visible.

## Limitations

- Regex masking can miss unusual secret formats.
- The BM25 threshold (3.2) was tuned on only the 11 scenarios plus a handful of probe queries, with thin margins (e.g. "Teams is slow" scores 3.05).
- Only English and Hinglish are handled; other languages are untested.
- The mock session has no real authentication.
- Duplicate detection is category-based and can miss rephrased issues.
- A repeat damage report raises a second High ticket rather than linking, because damage is checked before duplicates.
- The mock ticket API is in memory, so after a restart PENDING/UNKNOWN records cannot be resolved against it. Production would use client idempotency keys and an outbox.
- The real-model eval ran once with a small, fast model at temperature 0; other models and runs may vary, so "uncertain -> ticket" results are acceptable where a scenario allows.
- The per-user cap limits messages per day; no cost accounting.
- A user's messages are processed one at a time with an in-process lock, so concurrent requests cannot create duplicate tickets. This holds for a single uvicorn worker; several workers would need a database-level lock or a unique constraint on open tickets.
