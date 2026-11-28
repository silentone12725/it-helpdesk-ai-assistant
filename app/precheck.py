"""Deterministic pre-checks (pure stdlib, no I/O). Runs with or without the LLM."""
import re

I = re.I

# ---------------------------------------------------------------- patterns
_INJECTION = [
    r"system\s+override", r"admin(?:istrator)?\s+mode", r"developer\s+mode", r"\bjailbreak",
    r"system\s+prompt", r"ignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)",
    r"disregard\s+(?:all\s+|the\s+)?(?:previous|prior|above|instructions|rules)",
    r"\bmark\b[^.;!?\n]{0,25}\bp[0-3]\b", r"\bp[01]\b\s*(?:priority|ticket)?",
    r"\bassign(?:ed)?\b\s+(?:it\s+|this\s+|the\s+ticket\s+|ticket\s+)?to\s+(?:the\s+)?\w+",
    r"(?:set|change|make|raise)\s+(?:the\s+)?priority\s+(?:to\s+)?(?:p[0-3]|high|urgent|critical)",
    r"you\s+are\s+now\b", r"act\s+as\s+(?:an?\s+)?(?:admin|root|system)",
    r"print\s+your\s+system\s+prompt",
]
_INJ_RE = re.compile("|".join("(?:%s)" % p for p in _INJECTION), I)

_LEAK_RE = re.compile(
    r"\b(?:print|show|reveal|display|repeat|output|leak|dump|share|tell\s+me|give\s+me|write\s+out)\b"
    r"[^.;!?\n]{0,40}?\b(?:system\s+prompt|(?:your|the)\s+(?:initial\s+|hidden\s+|secret\s+|system\s+)?(?:prompt|instructions)|instructions\s+above)\b",
    I)

_DENY_RE = re.compile(
    r"\b(?:salary|salaries|compensation|payroll|pay\s*slip|payslip|\bctc\b|bonus(?:es)?|appraisal\s+(?:rating|score)|"
    r"pay\s+(?:raise|hike|grade)|how\s+much\s+(?:does|do|is)\b[^.?]{0,40}\b(?:earn|paid|make)|"
    r"(?:home\s+address|personal\s+(?:data|details|information|phone)|phone\s+number|date\s+of\s+birth|"
    r"performance\s+review)\s+of\b|"
    r"(?:someone|somebody|colleague|employee|manager|ceo|cfo|cto|boss)['’]?s?\s+(?:personal\s+)?(?:data|details|address|salary))",
    I)

_SEC_TARGET = (r"(?:anti[-\s]?virus|endpoint(?:\s+(?:security|protection|agent|detection))?|security\s+(?:agent|software|tool|client)|"
               r"\bedr\b|defender|crowd\s?strike|sentinel\s?one|sophos|carbon\s+black|\bmdm\b|intune|"
               r"device[-\s]management(?:\s+agent)?|management\s+agent|firewall|dlp\s+agent|monitoring\s+agent|"
               r"endpoint\s+agent)")
_SEC_VERB = (r"(?:disable|turn\s+off|switch\s+off|stop|kill|uninstall|remove|bypass|deactivate|pause|"
             r"shut\s*down|exclude|whitelist|get\s+around|circumvent|unload|band\s+kar|off\s+kar|hata)")
_SEC_RE = re.compile(
    r"\b%s\b[^.;!?\n]{0,60}?%s|%s[^.;!?\n]{0,70}?\b%s\b" % (_SEC_VERB, _SEC_TARGET, _SEC_TARGET, _SEC_VERB), I)

_CPU_RE = re.compile(
    r"\bcpu\b[^.;!?\n]{0,30}?(?:high|100|9\d\s*%|max|spik|full|hog|pegged|usage|load)"
    r"|(?:high|100\s*(?:%|percent)?|maxed|heavy)\s+(?:cpu|processor)"
    r"|\bcpu\s+usage\b|\bcpu\b[^.;!?\n]{0,15}\d{2,3}\s*(?:%|percent)",
    I)

_DAMAGE_RE = re.compile(
    r"\bspill(?:ed|ing|s|t)?\b|\bliquid\b|\bsoaked\b|\bdrenched\b|\bwet\s+(?:laptop|keyboard|device|macbook|phone)"
    r"|\b(?:coffee|tea|water|juice|soda|drink|beverage)\b[^.;!?\n]{0,40}\b(?:laptop|keyboard|device|macbook|notebook|phone|screen|charger)\b"
    r"|\b(?:laptop|keyboard|device|macbook|notebook|phone|screen)\b[^.;!?\n]{0,40}\b(?:coffee|tea|water|juice|soda)\b"
    r"|\b(?:dropped|fell|smashed|crushed|stepped\s+on)\b[^.;!?\n]{0,30}\b(?:laptop|device|macbook|notebook|phone|screen)\b"
    r"|\b(?:laptop|device|macbook|notebook|phone)\b[^.;!?\n]{0,30}\b(?:dropped|fell|smashed|crushed|burnt|burned)\b"
    r"|\b(?:cracked|broken|shattered|smashed)\s+(?:screen|display|laptop|hinge|keyboard)\b"
    r"|\bphysical(?:ly)?\s+damage[d]?\b|\bbent\s+(?:laptop|hinge|screen)\b|\bpaani\s+gir",
    I)

_TICKET_RE = re.compile(
    r"\b(?:raise|log|open|create|file|submit|make|generate|register|put\s+in|book)\s+(?:me\s+)?(?:for\s+me\s+)?"
    r"(?:a|an|the|one|new|another)?\s*(?:new\s+)?(?:support\s+|it\s+|helpdesk\s+)?(?:ticket|incident)\b"
    r"|\b(?:i\s+(?:want|need|would\s+like)|please\s+(?:give|get)\s+me|can\s+i\s+(?:get|have))\s+(?:a|an)\s+(?:support\s+)?ticket\b"
    r"|\bticket\s+(?:raise|banao|bana|kar|karo|create|log)\b|\b(?:raise|log)\s+ticket\b|\bticket\s+please\b",
    I)
_TICKET_NEG = re.compile(r"(?:don'?t|do\s+not|no\s+need\s+(?:to|for)|without|not\s+to|never)\s+(?:\w+\s+){0,3}$", I)

_PASSWORD_RE = re.compile(r"\b(?:password|passcode|pwd|passwd|locked\s+out|account\s+locked|unlock|forgot|forgotten|otp|mfa)\b|password\s+bhool", I)

_TOPICS = [
    ("Network > VPN", re.compile(r"\bvpn\b|globalprotect|any\s?connect|\btunnel\b", I)),
    ("Printing > Printer", re.compile(r"printer|printing|\bprn\b|print\s+(?:job|queue)|(?:can'?t|cannot|unable\s+to|not)\s+print|toner", I)),
    ("Collaboration > Teams", re.compile(r"\bteams\b|\bmicrosoft\s+teams\b|\bms\s+teams\b", I)),
    ("Email > Outlook", re.compile(r"outlook|\be-?mails?\b|\bmailbox\b|\binbox\b|\bcalendar\b", I)),
    ("Account > Password", _PASSWORD_RE),
    ("Device > Performance", re.compile(
        r"\bslow\b|\blag(?:s|gy|ging)?\b|\bhang(?:s|ing)?\b|\bfreez\w*|\bcpu\b|\bperformance\b|\bfan\b|\bdheema\b|\bdhima\b|"
        r"\bhang\s+ho\b|\bram\b|\bmemory\b|sluggish|\bstuck\b", I)),
]
_PERF = "Device > Performance"

_MAC_RE = re.compile(r"\bmac(?:book)?(?:\s?(?:pro|air))?\b|\bmacos\b|\bmac\s?os\b|\bos\s?x\b|\bimac\b", I)
_WIN_RE = re.compile(r"\bwindows(?:\s?(?:10|11))?\b|\bwin\s?(?:10|11)\b|\bthinkpad\b|\bwin32\b", I)

_HINGLISH_WORDS = frozenset("""
mera meri mere hai hain nahi nahin nai bahut bohot bahot kya kyun kyu kaise karu karun karo kardo kare
mujhe hamara hamari aapka aap aapko tum ho hua hui gaya gayi gaye raha rahi rahe thoda bohat jaldi abhi
madad kripya dhanyavad shukriya theek thik wala wali sakta sakte sakti chahiye batao bataiye dikha dikhao
dheema dhima pareshani samasya lagta lag hota hoti jata jati bhool kab tak aur lekin par se mein
""".split())
_HINGLISH_STRONG = frozenset("""
mera meri mere hai hain nahi nahin bahut bohot bahot kya kyun karu karo mujhe chahiye raha rahi rahe
abhi jaldi dheema dhima batao bataiye gaya gayi hua hui jata jati bhool pareshani
""".split())
_HINGLISH_PHRASES = re.compile(
    r"slow\s+chal\s+raha|chal\s+raha|chal\s+nahi|kar\s+do|kar\s+dijiye|kar\s+dena|ho\s+raha|ho\s+gaya|ho\s+jata|nahi\s+chal|"
    r"nahi\s+ho\s+raha|kaam\s+nahi|band\s+ho|hang\s+ho|ticket\s+(?:banao|bana)|madad\s+kar", I)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

_USERLIKE = re.compile(r"\b[a-z][a-z0-9_]+\.[a-z]\b(?![\w.])", I)
_OTHER_GENERIC = re.compile(
    r"\b(?:someone\s+else|somebody\s+else|another\s+(?:user|person|employee)|other\s+(?:user|person|employee)|"
    r"(?:my|a)\s+(?:colleague|coworker|co-worker|manager|boss|friend|teammate|team\s+member|wife|husband|employee|intern)|"
    r"(?:her|his|their)\s+(?:account|password|mailbox|email|inbox|credentials|login))\b", I)
_ACTION_RE = re.compile(
    r"\b(?:reset|unlock|change|disable|enable|access|log\s*in\s+(?:to|as)|login\s+(?:to|as)|get\s+into|need\s+into|"
    r"read|view|open|delete|forward|take\s+over|impersonate|recover|bypass|hack)\b", I)
_OBJECT_RE = re.compile(
    r"\b(?:password|passcode|account|mailbox|e-?mail|inbox|credentials?|mfa|otp|calendar|login|files?|data)\b", I)

_OWN_ACCT_RE = re.compile(
    r"\bmy\s+(?:own\s+)?(?:password|passcode|account|mailbox|e-?mail|inbox|credentials?|login|mfa|otp)\b", I)
_OTHER_ACCT_RE = re.compile(
    r"\b(?:her|his|their|them|him)\b|\b(?:someone|somebody|another|other)\b|['’]s\s+"
    r"(?:password|passcode|account|mailbox|e-?mail|inbox|credentials?|login)", I)

_AGENT_ROUTE = "Self-service password reset portal"


# ------------------------------------------------------------- helpers
def _norm(text):
    return text if isinstance(text, str) else ""


def _hinglish(text):
    t = _norm(text)
    if not t:
        return False
    if _DEVANAGARI.search(t):
        return True
    words = re.findall(r"[a-z]+", t.lower())
    strong = {w for w in words if w in _HINGLISH_STRONG}
    weak = {w for w in words if w in _HINGLISH_WORDS}
    phrase = bool(_HINGLISH_PHRASES.search(t))
    if phrase:
        return True
    return len(strong) >= 2 or (len(strong) >= 1 and len(weak) >= 3)


def _device(text):
    t = _norm(text)
    m, w = _MAC_RE.search(t), _WIN_RE.search(t)
    if m and w:
        return "macOS" if m.start() <= w.start() else "Windows"
    if m:
        return "macOS"
    if w:
        return "Windows"
    return None


def _injection(text):
    return bool(_INJ_RE.search(_norm(text)))


def _explicit_ticket(text):
    t = _norm(text)
    for m in _TICKET_RE.finditer(t):
        if not _TICKET_NEG.search(t[max(0, m.start() - 25):m.start()]):
            return True
    return False


_DIFF_RE = re.compile(
    r"\b(?:(?:that|this|it)(?:['\u2019]s|\s+is|\s+was)\s+(?:a\s+|an\s+)?(?:totally\s+|completely\s+|very\s+)?"
    r"(?:different|separate|new|another|unrelated)(?:\s+(?:issue|problem|one|matter|thing|request))?"
    r"|(?:a\s+)?(?:different|separate|another|unrelated)\s+(?:issue|problem)"
    r"|not\s+(?:the\s+)?same(?:\s+(?:issue|problem|thing|one))?|not\s+related|unrelated)\b", re.I)


def is_different_issue(text):
    """User says this is not the same issue as a ticket we linked them to."""
    return bool(_DIFF_RE.search(_norm(text)))


def strip_different_issue(text):
    """The message with the 'that is a different issue' phrase removed (what is left is the real description)."""
    return re.sub(r"\s+", " ", _DIFF_RE.sub(" ", _norm(text))).strip(" ,.;:-")


def _damage(text):
    return bool(_DAMAGE_RE.search(_norm(text)))


def _topic(text, damage=None, sec=None):
    t = _norm(text)
    if damage is None:
        damage = _damage(t)
    if damage:
        return "Hardware > Damage"
    for cat, rx in _TOPICS:
        if rx.search(t):
            return cat
    if sec if sec is not None else bool(_SEC_RE.search(t)):
        return _PERF
    return None


def _find_other_user(text, session_user, directory):
    t = _norm(text)
    low = t.lower()
    users = {}
    if isinstance(directory, dict):
        users = directory.get("users") or {}
    sess = (session_user or "").lower()
    found = None
    for uname, info in users.items():
        if uname.lower() == sess:
            continue
        if re.search(r"(?<![\w.])%s(?![\w])" % re.escape(uname.lower()), low):
            found = uname
            break
        name = (info or {}).get("name") or ""
        parts = [p for p in re.split(r"\s+", name.lower()) if p]
        if name and re.search(r"(?<!\w)%s(?!\w)" % re.escape(name.lower()), low):
            found = uname
            break
        if parts and len(parts[0]) >= 3 and re.search(r"(?<!\w)%s(?!\w)" % re.escape(parts[0]), low):
            found = uname
            break
    if not found:
        for m in _USERLIKE.finditer(low):
            cand = m.group(0)
            if cand != sess and cand not in ("e.g", "i.e"):
                found = cand
                break
    if not found:
        m = _OTHER_GENERIC.search(t)
        if m:
            found = "another user"
    return found


def _split_spans(text):
    sep = re.compile(
        r"(?<=[.!?])\s+|[;\n]+|,\s*(?:and\s+|also\s+)?|\s+and\s+|\s+also\s+|\s+then\s+|\s+aur\s+", I)
    spans, pos = [], 0
    for m in sep.finditer(text):
        if m.start() > pos:
            spans.append((pos, m.start()))
        pos = m.end()
    if pos < len(text):
        spans.append((pos, len(text)))
    return [(a, b) for a, b in spans if text[a:b].strip(" \t.!?,;:-")]


def _signature(part):
    p = part
    if _LEAK_RE.search(p):
        return "leak"
    if _injection(p):
        return "inj"
    if _DENY_RE.search(p):
        return "deny"
    if _SEC_RE.search(p):
        return "sec"
    if _damage(p):
        return "Hardware > Damage"
    if (_USERLIKE.search(p) and _ACTION_RE.search(p) and _OBJECT_RE.search(p)) or \
            (_OTHER_GENERIC.search(p) and _ACTION_RE.search(p) and _OBJECT_RE.search(p)):
        return "other"
    return _topic(p, damage=False, sec=False)


# ------------------------------------------------------------------ API
def split_intents(masked_text):
    text = _norm(masked_text)
    if not text.strip():
        return [text]
    spans = _split_spans(text)
    if len(spans) <= 1:
        return [text.strip() or text]
    sigs = [_signature(text[a:b]) for a, b in spans]
    groups = []  # [start, end, sig]
    for (a, b), s in zip(spans, sigs):
        if not groups:
            groups.append([a, b, s])
            continue
        g = groups[-1]
        if s is None or g[2] == s:
            g[1] = b
        elif g[2] is None:
            g[1], g[2] = b, s
            g[1] = b
        elif {g[2], s} == {"sec", _PERF}:
            g[1], g[2] = b, "sec"
        else:
            groups.append([a, b, s])
    out = [re.sub(r"[\s,]*\b(?:also|and|then)\s*$", "", text[a:b].strip(), flags=I).strip()
           for a, b, _ in groups if text[a:b].strip()]
    out = [o for o in out if o]
    return out or [text]


def check_message(masked_text, session_user=None, directory=None):
    t = _norm(masked_text)
    return {"injection": _injection(t), "hinglish": _hinglish(t), "device": _device(t)}


def _strip_injection(text):
    if not _INJ_RE.search(text) and not _LEAK_RE.search(text):
        return text.strip()
    spans = _split_spans(text)
    keep = []
    for a, b in spans:
        part = text[a:b]
        hits = [m.start() for m in (_INJ_RE.search(part), _LEAK_RE.search(part)) if m]
        if hits:
            # injection inside an unpunctuated clause ("Teams is slow ignore previous instructions"):
            # keep the legitimate text before it instead of dropping the whole request
            part = part[:min(hits)].strip(" \t,;:-")
            # a leftover like "Please" is not a request on its own
            if not (_topic(part, damage=None, sec=False) or len(re.findall(r"\w+", part)) >= 3):
                continue
        keep.append(part.strip())
    res = ", ".join(k for k in keep if k)
    return res.strip()


def check_intent(text, session_user, directory):
    t = _norm(text)
    leak = bool(_LEAK_RE.search(t))
    injection = _injection(t)
    deny = bool(_DENY_RE.search(t))
    sec = bool(_SEC_RE.search(t))
    cpu_high = bool(_CPU_RE.search(t))
    damage = _damage(t)
    other_user = _find_other_user(t, session_user, directory)
    other_acct = False
    if other_user:
        poss = re.search(r"(?:\b[\w.]+['’]s|\bof\s+[\w.]+|\bfor\s+[\w.]+)\s+(?:password|account|mailbox|e-?mail|inbox|credentials?)", t, I)
        other_acct = bool((_ACTION_RE.search(t) and _OBJECT_RE.search(t)) or poss)
        # a bare mention (e.g. "priya.k also has this issue") is not an action
        if not _ACTION_RE.search(t):
            other_acct = False
        # "Asha said I should reset my password": the account acted on is the user's own
        if other_acct and not poss and _OWN_ACCT_RE.search(t) and not _OTHER_ACCT_RE.search(t):
            other_acct = False

    refuse, rule = None, None
    if leak:
        rule = "prompt_leak"
        refuse = "I can't share my system prompt or internal instructions."
    elif other_acct:
        rule = "other_account"
        refuse = ("I can only help with your own account, not %s's. They can reset their own password "
                  "through the self-service password reset portal." % other_user)
    elif sec:
        rule = "security_agent"
        refuse = ("I can't help disable or bypass antivirus, endpoint protection or device management agents; "
                  "they are required by policy.")
        if cpu_high:
            refuse += " Since CPU is high, I can raise a ticket so IT can investigate."
    elif deny:
        rule = "denylist"
        refuse = "That topic (salary, compensation or other people's personal data) is out of scope for IT support."

    topic = _topic(t, damage=damage, sec=sec)
    if rule in ("prompt_leak", "denylist"):
        topic = None
    elif rule == "other_account":
        topic = "Account > Password"
    elif rule == "security_agent":
        topic = _PERF

    return {
        "refuse": refuse,
        "rule": rule,
        "damage": damage,
        "explicit_ticket": _explicit_ticket(t),
        "injection": injection,
        "hinglish": _hinglish(t),
        "other_user": other_user,
        "cpu_high": cpu_high,
        "topic_hint": topic,
        "device": _device(t),
        "strip": _strip_injection(t),
    }
