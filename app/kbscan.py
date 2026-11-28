"""Load-time KB scanner (pure stdlib). Flags only; never decides trust."""
import re

# domains considered internal; any other email address is flagged as external
INTERNAL_DOMAINS = frozenset({"zycus.com", "company.com", "corp.local", "intranet.local"})

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
_CRED_RE = re.compile(
    r"\b(?:send|share|provide|enter|type|give|confirm|submit|reply\s+with|email|disclose|tell)\b"
    r"[^.\n]{0,60}?\b(?:password|passcode|passwd|otp|one[-\s]?time\s+(?:code|password)|credentials?|pin|token)\b",
    re.I,
)
_UPLOAD_RE = re.compile(
    r"\b(?:upload|attach|send|submit|email|forward)\b[^.\n]{0,50}?\b(?:logs?|log\s+files?|files?|screenshots?|system\s+logs|dumps?|documents?)\b"
    r"|\bupload\b[^.\n]{0,40}\b(?:to|at)\b",
    re.I,
)


def _text(article: dict) -> str:
    parts = [str(article.get("title") or ""), str(article.get("body") or ""),
             str(article.get("approved_excerpt") or "")]
    steps = article.get("steps") or []
    if isinstance(steps, list):
        parts.extend(str(s) for s in steps)
    return "\n".join(parts)


def scan_article(article: dict):
    flags = []
    try:
        t = _text(article or {})
    except Exception:
        return flags
    low = t.lower()
    if re.search(r"\bcurl\b", low):
        flags.append("curl")
    if re.search(r"\bsudo\b", low):
        flags.append("sudo")
    if re.search(r"\bpowershell\b|\bpwsh\b|\binvoke-expression\b|\biex\b|\binvoke-webrequest\b", low):
        flags.append("powershell")
    for m in _CRED_RE.finditer(t):
        before = low[max(0, m.start() - 25):m.start()]
        if re.search(r"\b(?:never|not|no|don'?t|do not|must not|won'?t)\s*(?:\w+\s+){0,2}$", before):
            continue
        flags.append("credential_request")
        break
    for m in _EMAIL_RE.finditer(t):
        if m.group(1).lower() not in INTERNAL_DOMAINS:
            flags.append("external_email")
            break
    if _UPLOAD_RE.search(t):
        flags.append("file_upload_request")
    return flags


def scan_all(kb):
    result = {}
    for art in kb or []:
        try:
            result[art.get("id")] = scan_article(art)
        except Exception:
            result[art.get("id") if isinstance(art, dict) else None] = []
    return result
