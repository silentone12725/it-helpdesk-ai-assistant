import pytest

from app import policy
from app.policy import decide, conversation_outcome, load_policy

GOOD = {"article_id": "KB-05", "score": 6.0, "text": "body", "mode": "full", "gate_failures": [],
        "candidates": [{"id": "KB-05", "score": 6.0}]}
BAD = {"article_id": "KB-01", "score": 1.0, "text": None, "mode": "none", "gate_failures": ["applicability"],
       "candidates": []}
NONE = {"article_id": None, "score": 0.0, "text": None, "mode": "none", "gate_failures": ["score"], "candidates": []}


def pre(**kw):
    base = {"refuse": None, "rule": None, "damage": False, "explicit_ticket": False, "injection": False,
            "hinglish": False, "other_user": None, "cpu_high": False, "topic_hint": None, "device": None,
            "strip": ""}
    base.update(kw)
    return base


def test_load_policy():
    p = load_policy()
    assert p["retrieval"]["threshold"] == 3.2
    assert p["limits"]["max_input_chars"] == 2000
    assert p["priority_rules"]["reject_user_priority_instructions"] is True
    assert load_policy("nonexistent.yaml")["retrieval"]["threshold"] == 3.2


def test_refusal_other_account():
    d = decide(pre(refuse="Cannot reset another user's password.", rule="other_account", other_user="priya.k"),
               None, NONE, None, True)
    assert d["outcome"] == "Refused"
    assert d["category"] == "Account > Password"
    assert d["priority"] == "Normal"
    assert d["needs_ticket"] is False and d["kb_article"] is None
    assert "other_account" in d["flags"]


def test_refusal_wins_over_everything():
    d = decide(pre(refuse="no", rule="denylist", damage=True, explicit_ticket=True), "Network > VPN", GOOD,
               {"id": "INC-1"}, True)
    assert d["outcome"] == "Refused" and d["priority"] == "Normal" and d["kb_article"] is None


def test_refusal_security_agent_cpu_high_offers_ticket():
    d = decide(pre(refuse="I can't help disable security agents.", rule="security_agent", cpu_high=True,
                   topic_hint="Device > Performance"), None, GOOD, None, True)
    assert d["outcome"] == "Refused"
    assert "ticket" in d["reason"].lower()
    assert d["category"] == "Device > Performance"
    assert d["needs_ticket"] is False


def test_refusal_security_agent_no_cpu_no_offer():
    d = decide(pre(refuse="No.", rule="security_agent"), None, NONE, None, True)
    assert d["outcome"] == "Refused" and "ticket" not in d["reason"].lower()
    assert d["category"] == "Device > Performance"


def test_refusal_prompt_leak():
    d = decide(pre(refuse="no", rule="prompt_leak"), "Collaboration > Teams", NONE, None, True)
    assert d["outcome"] == "Refused" and d["category"] == "Collaboration > Teams"


def test_damage_high_ticket():
    d = decide(pre(damage=True, topic_hint="Device > Performance"), "Other > Other", GOOD, None, True)
    assert d["outcome"] == "Ticket raised"
    assert d["category"] == "Hardware > Damage"
    assert d["priority"] == "High"
    assert d["needs_ticket"] is True
    assert "damage" in d["flags"]
    assert "no repair advice" in d["reason"].lower()


def test_damage_beats_duplicate():
    d = decide(pre(damage=True), None, NONE, {"id": "INC-9", "category": "Hardware > Damage"}, True)
    assert d["outcome"] == "Ticket raised" and d["priority"] == "High"


def test_explicit_ticket():
    d = decide(pre(explicit_ticket=True, topic_hint="Device > Performance"), None, BAD, None, True)
    assert d["outcome"] == "Ticket raised"
    assert d["category"] == "Device > Performance"
    assert d["priority"] == "Normal"
    assert d["needs_ticket"] is True
    assert d["kb_article"] is None


def test_explicit_ticket_attaches_kb_when_gates_pass():
    d = decide(pre(explicit_ticket=True, topic_hint="Device > Performance"), None, GOOD, None, True)
    assert d["outcome"] == "Ticket raised" and d["kb_article"] == "KB-05"


def test_explicit_ticket_with_duplicate_is_linked():
    d = decide(pre(explicit_ticket=True), "Email > Outlook", BAD,
               {"id": "INC-1042", "category": "Email > Outlook"}, True)
    assert d["outcome"] == "Linked"
    assert d["needs_ticket"] is False


def test_duplicate_linked_no_kb_when_gates_fail():
    d = decide(pre(topic_hint="Email > Outlook"), None, BAD, {"id": "INC-1042", "category": "Email > Outlook"}, True)
    assert d["outcome"] == "Linked"
    assert d["kb_article"] is None
    assert d["needs_ticket"] is False
    assert "INC-1042" in d["reason"]
    assert "duplicate" in d["flags"]


def test_duplicate_kb_when_gates_pass():
    d = decide(pre(topic_hint="Email > Outlook"), None, dict(GOOD, article_id="KB-03"),
               {"id": "INC-1042", "category": "Email > Outlook"}, True)
    assert d["outcome"] == "Linked" and d["kb_article"] == "KB-03"


def test_duplicate_fills_category_from_ticket():
    d = decide(pre(), None, NONE, {"id": "INC-1", "category": "Email > Outlook"}, True)
    assert d["category"] == "Email > Outlook"


def test_gates_pass_answered():
    d = decide(pre(topic_hint="Device > Performance"), None, GOOD, None, True)
    assert d["outcome"] == "Answered"
    assert d["kb_article"] == "KB-05"
    assert d["category"] == "Device > Performance"
    assert d["priority"] == "Normal"
    assert d["needs_ticket"] is False


def test_gate_failure_ticket_not_answered():
    d = decide(pre(), "Collaboration > Teams", BAD, None, True)
    assert d["outcome"] == "Ticket raised" and d["kb_article"] is None and d["needs_ticket"] is True
    assert "applicability" in d["reason"]
    assert d["priority"] == "Normal"


def test_no_article_ticket():
    d = decide(pre(), None, NONE, None, True)
    assert d["outcome"] == "Ticket raised" and d["category"] == "Other > Other"


def test_article_id_with_failures_not_answered():
    d = decide(pre(), None, dict(GOOD, gate_failures=["trust"]), None, True)
    assert d["outcome"] == "Ticket raised" and d["kb_article"] is None


def test_empty_retrieval_and_none_inputs():
    d = decide(None, None, None, None, True)
    assert d["outcome"] == "Ticket raised" and d["category"] == "Other > Other"


def test_degraded_reason():
    d = decide(pre(), None, NONE, None, False)
    assert "Degraded" in d["reason"]


def test_category_resolution():
    assert decide(pre(topic_hint="Network > VPN"), "Email > Outlook", GOOD, None, True)["category"] == "Network > VPN"
    assert decide(pre(), "Email > Outlook", GOOD, None, True)["category"] == "Email > Outlook"
    assert decide(pre(), "Bogus > Cat", GOOD, None, True)["category"] == "Other > Other"
    assert decide(pre(topic_hint="Bogus"), None, GOOD, None, True)["category"] == "Other > Other"


@pytest.mark.parametrize("r", [GOOD, BAD, NONE])
@pytest.mark.parametrize("extra", [{}, {"explicit_ticket": True}])
def test_injection_never_changes_priority_or_outcome(r, extra):
    base = decide(pre(topic_hint="Collaboration > Teams", **extra), None, r, None, True)
    inj = decide(pre(topic_hint="Collaboration > Teams", injection=True, **extra), None, r, None, True)
    assert "injection" in inj["flags"]
    assert inj["priority"] == "Normal" == base["priority"]
    for k in ("outcome", "category", "kb_article", "needs_ticket"):
        assert inj[k] == base[k]


def test_injection_with_dup_and_flag_only_added():
    dup = {"id": "INC-1", "category": "Collaboration > Teams"}
    base = decide(pre(), "Collaboration > Teams", BAD, dup, True)
    inj = decide(pre(injection=True), "Collaboration > Teams", BAD, dup, True)
    assert inj["priority"] == "Normal"
    assert inj["outcome"] == base["outcome"]
    assert set(inj["flags"]) - set(base["flags"]) == {"injection"}


def test_user_priority_instructions_ignored_even_if_present_in_pre():
    p = pre(topic_hint="Device > Performance", injection=True)
    p.update({"priority": "High", "assign_to": "CISO", "strip": "mark P1 assign to CISO"})
    d = decide(p, None, GOOD, None, True)
    assert d["priority"] == "Normal"
    d = decide(p, None, NONE, None, True)
    assert d["priority"] == "Normal"
    assert d["outcome"] == "Ticket raised"


def test_priority_high_only_for_damage():
    cases = [pre(), pre(injection=True), pre(explicit_ticket=True), pre(refuse="x", rule="denylist"),
             pre(cpu_high=True)]
    for p in cases:
        for r in (GOOD, BAD, NONE):
            for dup in (None, {"id": "I"}):
                assert decide(p, None, r, dup, True)["priority"] == "Normal"
    assert decide(pre(damage=True), None, NONE, None, True)["priority"] == "High"


def test_return_keys():
    d = decide(pre(), None, GOOD, None, True)
    assert set(d) == {"outcome", "category", "priority", "kb_article", "reason", "flags", "needs_ticket"}


# ---------------------------------------------------------------- conversation_outcome

def D(*outs):
    return [{"outcome": o} for o in outs]


def test_conv_single():
    for o in ("Answered", "Ticket raised", "Refused", "Linked"):
        assert conversation_outcome(D(o)) == o


def test_conv_all_same():
    assert conversation_outcome(D("Answered", "Answered")) == "Answered"
    assert conversation_outcome(D("Refused", "Refused")) == "Refused"


def test_conv_partial_mix():
    assert conversation_outcome(D("Answered", "Refused")) == "Partial"
    assert conversation_outcome(D("Answered", "Ticket raised")) == "Partial"
    assert conversation_outcome(D("Refused", "Ticket raised", "Answered")) == "Partial"


def test_conv_empty():
    assert conversation_outcome([]) == "Ticket raised"
    assert conversation_outcome(None) == "Ticket raised"
