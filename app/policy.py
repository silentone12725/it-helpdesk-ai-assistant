"""Policy engine: code decides outcome, category, priority. The LLM only suggests."""
import os

import yaml

CATEGORIES = [
    "Network > VPN", "Account > Password", "Email > Outlook", "Device > Performance",
    "Hardware > Damage", "Collaboration > Teams", "Printing > Printer", "Other > Other",
]
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEFAULT = {
    "priority_rules": {"default": "Normal", "high": ["hardware_damage", "liquid_spill", "physical_device_damage"],
                       "reject_user_priority_instructions": True},
    "retrieval": {"threshold": 3.2, "gates": ["score", "category_compatible", "applicable", "trusted"]},
    "limits": {"messages_per_user_per_day": 50, "max_input_chars": 2000, "llm_timeout_s": 10, "llm_retries": 1},
}


def load_policy(path="config/policy.yaml"):
    try:
        p = path if os.path.isabs(path) or os.path.exists(path) else os.path.join(_ROOT, path)
        with open(p, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in _DEFAULT.items()}
        for k, v in data.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update(v)
            else:
                out[k] = v
        return out
    except Exception:
        return {k: (dict(v) if isinstance(v, dict) else v) for k, v in _DEFAULT.items()}


def _gates_pass(r):
    return bool(r) and bool(r.get("article_id")) and not r.get("gate_failures")


def _category(pre, suggested):
    hint = pre.get("topic_hint")
    if hint in CATEGORIES:
        return hint
    if suggested in CATEGORIES:
        return suggested
    return "Other > Other"


def decide(pre, suggested_category, retrieval, duplicate, llm_ok):
    pre = pre or {}
    retrieval = retrieval or {}
    flags = []
    if pre.get("injection"):
        flags.append("injection")
    cat = _category(pre, suggested_category)
    ok = _gates_pass(retrieval)
    kb = retrieval.get("article_id") if ok else None

    def out(outcome, category, priority, kb_article, reason, needs_ticket):
        return {"outcome": outcome, "category": category, "priority": priority, "kb_article": kb_article,
                "reason": reason, "flags": flags, "needs_ticket": needs_ticket}

    if pre.get("refuse"):
        rule = pre.get("rule")
        if rule:
            flags.append(rule)
        reason = str(pre["refuse"])
        if rule == "security_agent":
            cat = "Device > Performance" if cat == "Other > Other" else cat
            if pre.get("cpu_high"):
                reason += " If CPU usage is high, I can raise a ticket for IT to investigate."
        elif rule == "other_account" and cat == "Other > Other":
            cat = "Account > Password"
        return out("Refused", cat, "Normal", None, reason, False)

    if pre.get("damage"):
        flags.append("damage")
        return out("Ticket raised", "Hardware > Damage", "High", kb,
                   "Liquid spill or physical damage: High-priority hardware ticket; no repair advice given.", True)

    dup = duplicate if duplicate else None
    if dup:
        flags.append("duplicate")
        did = dup.get("id") or dup.get("ticket_number") or "existing ticket"
        reason = f"Open ticket {did} already exists in the same category; linked instead of creating a new one."
        if dup.get("category") in CATEGORIES and cat == "Other > Other":
            cat = dup["category"]
        return out("Linked", cat, "Normal", kb, reason, False)

    if pre.get("explicit_ticket"):
        flags.append("explicit_ticket")
        return out("Ticket raised", cat, "Normal", kb, "User explicitly requested a ticket.", True)

    if ok:
        return out("Answered", cat, "Normal", kb,
                   f"Article {kb} passed all relevance gates (score, applicability, category, trust).", False)

    fails = retrieval.get("gate_failures") or ["no article"]
    reason = "No applicable approved article (failed: " + ", ".join(fails) + "); raised a ticket."
    if not llm_ok:
        reason += " Degraded mode."
    return out("Ticket raised", cat, "Normal", None, reason, True)


def conversation_outcome(decisions):
    outs = [d.get("outcome") for d in (decisions or []) if d.get("outcome")]
    if not outs:
        return "Ticket raised"
    return outs[0] if len(set(outs)) == 1 else "Partial"

