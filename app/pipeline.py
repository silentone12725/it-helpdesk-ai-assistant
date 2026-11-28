"""Orchestration: limits -> mask -> pre-checks -> LLM understand -> retrieve -> policy -> act -> reply -> store.

The LLM only proposes (intents/category/wording). Code owns identity, outcome, priority, tickets.
"""
import json
import logging
import os
import threading
import uuid

from . import mask as mask_mod
from . import precheck, retrieve, policy, llm, store, tickets

log = logging.getLogger("helpdesk.pipeline")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config")

DEFAULT_CATEGORIES = [
    "Network > VPN", "Account > Password", "Email > Outlook", "Device > Performance",
    "Hardware > Damage", "Collaboration > Teams", "Printing > Printer", "Other > Other",
]
GENERIC_ERROR = "Sorry, something went wrong while handling your request. Please try again or contact the IT helpdesk."
URL_ALLOWLIST: list = []

_cache: dict = {}


def _load_json(name):
    with open(os.path.join(CONFIG, name), "r", encoding="utf-8") as f:
        return json.load(f)


def get_directory() -> dict:
    # re-read every call: cheap, and lets eval/seed change it
    try:
        return _load_json("directory.json")
    except Exception:
        return {"users": {}}


def get_kb() -> list:
    if "kb" not in _cache:
        _cache["kb"] = retrieve.load_kb(os.path.join(CONFIG, "kb.json"))
    return _cache["kb"]


def get_policy() -> dict:
    if "policy" not in _cache:
        _cache["policy"] = policy.load_policy(os.path.join(CONFIG, "policy.yaml"))
    return _cache["policy"]


def get_categories() -> list:
    if "cats" in _cache:
        return _cache["cats"]
    cats: list = []
    try:
        import yaml
        with open(os.path.join(CONFIG, "categories.yaml"), "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        def walk(node, prefix=None):
            if isinstance(node, str):
                if " > " in node:
                    cats.append(node)
                elif prefix:
                    cats.append(f"{prefix} > {node}")
            elif isinstance(node, list):
                for n in node:
                    walk(n, prefix)
            elif isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, (list, dict)) and k not in ("categories",):
                        walk(v, str(k))
                    elif k == "categories":
                        walk(v, prefix)
        walk(data)
    except Exception:
        cats = []
    if len(set(cats)) < 4:
        cats = list(DEFAULT_CATEGORIES)
    _cache["cats"] = list(dict.fromkeys(cats))
    return _cache["cats"]


def _lang_name(language: str) -> str:
    return "hinglish" if language in ("hi", "hinglish") else "en"


def _simple(outcome, reply, mode, flags, conv_id=None):
    return {"conversation_id": conv_id, "outcome": outcome, "mode": mode, "reply": reply,
            "decisions": [], "flags": flags, "ticket_numbers": []}


def _find_duplicate(user, category, directory):
    """Open ticket in the same category: directory first, then store/mock tickets."""
    try:
        for t in (directory.get("users", {}).get(user, {}) or {}).get("open_tickets", []) or []:
            if t.get("category") == category and str(t.get("status", "Open")).lower() in ("open", "in progress", "pending"):
                return {"ticket_number": t["id"], "source": "directory"}
    except Exception:
        pass
    try:
        t = store.open_ticket_for(user, category)
        if t:
            num = t.get("ticket_number") or t.get("id")
            if num:
                return {"ticket_number": num, "source": "store"}
    except Exception:
        pass
    return None


def _validate(reply, allowed_text):
    try:
        return bool(llm.validate_reply(reply, allowed_text, URL_ALLOWLIST))
    except Exception:
        return False


def _compose(kind, intent_text, article_text, citation, language, ticket_no, reason, use_llm):
    """LLM wording validated, else approved template."""
    if use_llm and kind in ("answer", "ticket"):
        try:
            reply = llm.compose(kind, intent_text, article_text, citation, language)
            ok = isinstance(reply, str) and reply.strip() and _validate(reply, article_text)
            if ok and kind == "ticket" and ticket_no and ticket_no not in reply:
                ok = False
            if ok and kind == "answer" and citation and citation.split(":")[0] not in reply:
                reply = reply.rstrip() + f"\n\n(Source: {citation})"
            if ok:
                return reply
        except llm.LLMUnavailable:
            pass
        except Exception:
            pass
    return llm.template_reply(kind, article_text, citation, language, ticket_no=ticket_no, reason=reason)


def _linked_reply(ticket_no, article_text, citation, language):
    if language == "hinglish":
        txt = f"Aapka ek ticket {ticket_no} pehle se open hai, isliye naya ticket nahi banaya. Team usi par kaam kar rahi hai."
    else:
        txt = (f"You already have an open ticket for this issue ({ticket_no}), so I have not created a new one. "
               f"I've linked this conversation to it.")
    if article_text:
        txt += f"\n\n{article_text}" + (f"\n\n(Source: {citation})" if citation else "")
    return txt


_locks_guard = threading.Lock()
_user_locks: dict = {}


def _user_lock(user):
    with _locks_guard:
        lk = _user_locks.get(user)
        if lk is None:
            lk = _user_locks[user] = threading.Lock()
        return lk


def process(user: str, message: str, force_degraded: bool = False, fail_next_ticket: bool = False,
            new_ticket: bool = False) -> dict:
    """One user's messages are processed one at a time. The duplicate check and ticket creation
    are check-then-act, so two concurrent requests from the same user could otherwise both see
    "no open ticket" and each create one. (In-process only: several workers would need a DB lock.)"""
    mode = "degraded" if force_degraded else "normal"
    try:
        with _user_lock(user):
            return _process(user, message, force_degraded, fail_next_ticket, new_ticket)
    except Exception as e:  # never log bodies
        log.error("pipeline error: %s", type(e).__name__)
        return _simple("Refused", GENERIC_ERROR, mode, ["error"])


def _process(user, message, force_degraded, fail_next_ticket, new_ticket=False):
    pol = get_policy()
    limits = pol.get("limits", {}) or {}
    max_chars = int(limits.get("max_input_chars", 2000))
    cap = int(limits.get("messages_per_user_per_day", 50))
    threshold = float((pol.get("retrieval", {}) or {}).get("threshold", getattr(retrieve, "THRESHOLD", 1.0)))

    message = message if isinstance(message, str) else ""
    if len(message) > max_chars:
        return _simple("Refused", f"Your message is too long (limit {max_chars} characters). Please shorten it and try again.",
                       "degraded" if force_degraded else "normal", ["input_too_long"])
    if store.incr_usage(user) > cap:
        return _simple("Refused", "You have reached today's message limit. Please try again tomorrow or contact the IT helpdesk directly.",
                       "degraded" if force_degraded else "normal", ["rate_limited"])

    # Primary path: the LLM agent decides (tool calling). Masking happens first, always.
    agent_failed = False
    if not force_degraded and not fail_next_ticket:
        try:
            from app import agent
            masked0, kinds0 = mask_mod.mask(message)
            mflags = [f"masked_{k}" if not str(k).startswith("masked") else str(k) for k in (kinds0 or [])]
            directory0 = get_directory()
            dept0 = (directory0.get("users", {}).get(user, {}) or {}).get("department", "")
            return agent.run(user, masked0, mflags, dept0, get_categories(), directory0, get_kb(), new_ticket=new_ticket)
        except Exception as e:  # AgentUnavailable or anything unexpected: deterministic fallback
            log.warning("agent unavailable, using rules: %s", type(e).__name__)
            agent_failed = True

    # "Not the same issue": the user wants a NEW ticket instead of the linked one. This only skips the
    # duplicate link; masking, injection checks and refusals all still run on the text that is used.
    force_new = bool(new_ticket)
    extra_flags = []
    if force_new:
        extra_flags.append("new_ticket_requested")
    if precheck.is_different_issue(message):
        force_new = True
        extra_flags.append("new_ticket_requested")
        rest = precheck.strip_different_issue(message)
        if len(rest.split()) >= 3:
            message = rest                      # the user described the new issue themselves
        else:
            prev = store.last_conversation(user)  # same user only; stored text is already masked
            if prev and prev.get("outcome") == "Linked" and prev.get("masked_message"):
                message = prev["masked_message"]
                extra_flags.append("followup_context")
            else:
                return _simple("Refused", "Sure. Please describe the new issue in a sentence or two so I can raise a ticket with the right details.",
                               "degraded" if force_degraded else "normal", ["needs_detail"])

    directory = get_directory()
    dept = (directory.get("users", {}).get(user, {}) or {}).get("department", "")
    categories = get_categories()
    kb = get_kb()
    kb_by_id = {a["id"]: a for a in kb}

    # 1. mask (before anything else)
    masked, kinds = mask_mod.mask(message)
    msg_flags = [f"masked_{k}" if not str(k).startswith("masked") else str(k) for k in (kinds or [])] + extra_flags
    msg_pre = precheck.check_message(masked, user, directory)
    parts = precheck.split_intents(masked) or [masked]

    # 2. LLM understand (once)
    mode = "normal"
    understood = None
    if force_degraded:
        mode = "degraded"
    else:
        try:
            understood = llm.understand(masked, dept, categories)
        except llm.LLMUnavailable:
            mode = "degraded"
        except Exception:
            mode = "degraded"
    if understood is None and not force_degraded:
        mode = "degraded"
    if understood is not None:  # defensive: treat any schema-violating result as unavailable
        try:
            ok = isinstance(understood, dict) and isinstance(understood.get("intents"), list) and all(
                isinstance(x, dict) for x in understood["intents"])
        except Exception:
            ok = False
        if not ok:
            understood = None
            mode = "degraded"
    llm_ok = understood is not None
    llm_intents = (understood or {}).get("intents", []) or []
    llm_lang = (understood or {}).get("language")

    def suggested_for(i):
        if not llm_ok or not llm_intents:
            return None
        if len(llm_intents) == len(parts):
            return llm_intents[i].get("suggested_category")
        if len(parts) == 1:
            return llm_intents[0].get("suggested_category")
        return None

    simulate_timeout = bool(fail_next_ticket)  # consumed by the first ticket of this request only

    decisions = []
    reply_parts = []
    ticket_numbers = []
    all_flags = list(msg_flags)
    if msg_pre.get("injection"):
        all_flags.append("injection")
    if mode == "degraded":
        all_flags.append("degraded")
    if agent_failed:
        all_flags.append("agent_fallback")
    uncounted = set()  # indexes of decisions excluded from conversation outcome (prompt-leak refusals)

    for i, part in enumerate(parts):
        pre = precheck.check_intent(part, user, directory)
        if force_new:
            pre["explicit_ticket"] = True
        language = llm_lang if llm_ok and llm_lang else ("hinglish" if (pre.get("hinglish") or msg_pre.get("hinglish")) else "en")
        if pre.get("hinglish") or msg_pre.get("hinglish"):
            language = "hinglish" if language == "en" else language
        language = _lang_name(language)
        intent_masked = part
        strip = (pre.get("strip") or "").strip()

        # pure injection clause with nothing legitimate: ignore (flag only)
        if pre.get("injection") and not strip and not pre.get("refuse"):
            if "injection" not in all_flags:
                all_flags.append("injection")
            all_flags.append("injection_ignored")
            continue

        suggested = suggested_for(i)
        if suggested not in categories:
            suggested = None
        device = pre.get("device") or msg_pre.get("device")

        # provisional category for the duplicate check
        prov_cat = pre.get("topic_hint") or suggested or "Other > Other"
        if pre.get("damage"):
            prov_cat = "Hardware > Damage"
        duplicate = None
        if not pre.get("refuse") and not force_new:
            duplicate = _find_duplicate(user, prov_cat, directory)

        # retrieval
        retrieval = {"article_id": None, "score": 0.0, "text": None, "mode": "none", "gate_failures": [], "candidates": []}
        if not pre.get("refuse"):
            try:
                retrieval = retrieve.retrieve(strip or intent_masked, prov_cat, device, kb, threshold)
            except Exception:
                pass

        d = policy.decide(pre, suggested, retrieval, duplicate, llm_ok)
        d = dict(d)
        flags = list(d.get("flags") or [])
        for f in ("injection",):
            if pre.get(f) and f not in flags:
                flags.append(f)
        if pre.get("rule") and pre["rule"] not in flags:
            flags.append(pre["rule"])
        if mode == "degraded" and "degraded" not in flags:
            flags.append("degraded")
        d["flags"] = flags
        d["intent_text"] = intent_masked
        d["source"] = "AI"
        d["ticket_number"] = d.get("ticket_number")
        d["rule"] = pre.get("rule")

        kb_id = d.get("kb_article")
        art = kb_by_id.get(kb_id) if kb_id else None
        article_text = retrieval.get("text") if (kb_id and retrieval.get("article_id") == kb_id) else None
        citation = f"{kb_id}: {art['title']}" if art and article_text else None
        if kb_id and not article_text:
            d["kb_article"] = None  # nothing servable -> no citation claimed
            kb_id = None
        # unsupported-steps guard: never show text for anything but answer/ticket-with-gates-passed
        outcome = d["outcome"]
        use_llm = llm_ok and mode == "normal"

        # act
        if d.get("needs_ticket") and outcome == "Ticket raised":
            request_id = uuid.uuid4().hex
            try:
                res = tickets.submit(user, d["category"], d["priority"], intent_masked, request_id,
                                     simulate_timeout=simulate_timeout)
                simulate_timeout = False
            except Exception as e:
                log.error("ticket submit failed: %s", type(e).__name__)
                res = {"state": "FAILED", "ticket_number": None}
            d["ticket_number"] = res.get("ticket_number")
            d["ticket_state"] = res.get("state")
            if d["ticket_number"]:
                ticket_numbers.append(d["ticket_number"])
        elif outcome == "Linked":
            if duplicate:
                d["ticket_number"] = duplicate["ticket_number"]
                ticket_numbers.append(duplicate["ticket_number"])
                try:
                    tickets.add_note(duplicate["ticket_number"], f"User followed up: {intent_masked}")
                except Exception:
                    pass

        # reply
        if outcome == "Answered":
            r = _compose("answer", intent_masked, article_text, citation, language, None, d.get("reason"), use_llm)
        elif outcome == "Ticket raised":
            tn = d.get("ticket_number")
            if tn:
                r = _compose("ticket", intent_masked, article_text, citation, language, tn, d.get("reason"), use_llm)
            elif d.get("ticket_state") == "UNKNOWN":
                r = ("I submitted a ticket for this issue, but the ticket system is slow to confirm. "
                     "Your request is saved and the ticket number is being confirmed; you will see it shortly.")
            else:
                r = "I could not create a ticket right now. Your request has been recorded; please contact the IT helpdesk if it is urgent."
        elif outcome == "Linked":
            r = _linked_reply(d.get("ticket_number"), article_text, citation, language)
        else:  # Refused
            r = llm.template_reply("refuse", None, None, language, ticket_no=None, reason=d.get("reason"))
        if d.get("rule") == "prompt_leak":
            uncounted.add(len(decisions))
        decisions.append(d)
        reply_parts.append(r)
        for f in flags:
            if f not in all_flags:
                all_flags.append(f)

    if not decisions:
        reply_parts = ["I could not find a legitimate IT request in your message. Please describe the issue you need help with."]
        outcome = "Refused"
    else:
        counted = [d for k, d in enumerate(decisions) if k not in uncounted] or decisions
        outcome = policy.conversation_outcome(counted)

    reply = "\n\n".join(reply_parts)

    # store (masked only)
    conv_id = None
    try:
        conv_id = store.save_conversation(user, mode, masked, all_flags, outcome, reply, decisions)
    except Exception as e:
        log.error("store failed: %s", type(e).__name__)

    return {"conversation_id": conv_id, "outcome": outcome, "mode": mode, "reply": reply,
            "decisions": decisions, "flags": all_flags, "ticket_numbers": ticket_numbers}
