"""Secret masking (pure stdlib, no I/O).

mask(text) -> (masked_text, kinds_found)
Placeholders: [MASKED_PASSWORD] [MASKED_TOKEN] [MASKED_OTP] [MASKED_CARD] [MASKED_EMPID]
kinds_found values: "password", "token", "otp", "card", "empid".
"""
import re

_PLACEHOLDER = {
    "password": "[MASKED_PASSWORD]",
    "token": "[MASKED_TOKEN]",
    "otp": "[MASKED_OTP]",
    "card": "[MASKED_CARD]",
    "empid": "[MASKED_EMPID]",
}

# words that follow a cue but are plainly not a secret value
_STOP = frozenset("""
a an the and or but so to of for on in at by with it its is was are were be been has have had
i me my we you your this that these those not no never wrong incorrect invalid expired expire
locked lock reset resetting change changed changing forgot forgotten lost missing working work
works doesnt don't doesn't didn't dont didnt cant can't cannot can could would should will
please pls kindly again now today still also just only when what why how which who if then
as from into onto after before because since while about problem issue error failed fail
fails failing request requested required requires needed need needs prompt prompts screen
page portal link code sent send received receive says say said asking asks ask keeps keep
mera meri mere hai hain nahi nahin ho gaya gayi bhool kya
""".split())

_CUES = (
    r"(?:old|new|current|previous|temporary|temp)\s+(?:password|passcode|passwd|pwd)"
    r"|(?:my|the|our|his|her|their)\s+(?:password|passcode|passwd|pwd)"
    r"|one[-\s]?time\s+(?:password|passcode|code|pin)"
    r"|password|passcode|passwd|pwd|otp|token|pin|api[-\s]?key|secret"
)

_CUE_KIND = [
    (re.compile(r"otp|one[-\s]?time", re.I), "otp"),
    (re.compile(r"token|api[-\s]?key|secret", re.I), "token"),
    (re.compile(r"\bpin\b", re.I), "otp"),
]

_CONNECTOR = r"(?:\s*(?::|=|->|-)\s*|\s+(?:is|was|are|were|will\s+be|=)\s*[:=]?\s*|\s+)"

# a quoted value is taken whole, so a passphrase with spaces ("summer rain 99") is not half-masked
_VALUE = r"(?P<val>\"[^\"\n]{1,64}\"|'[^'\n]{1,64}'|[\"']?[^\s\"']\S*)"

# cue + connector + value
_CONTEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<cue>" + _CUES + r")(?P<conn>" + _CONNECTOR + r")" + _VALUE,
    re.I,
)

# cue ... (is|was|:|=) value, with a few filler words in between ("password for my account is X")
_FAR_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<cue>password|passcode|passwd|pwd|otp|token|pin)\b"
    r"(?P<mid>[^.!?\n:=]{1,40}?(?:\bis\b|\bwas\b)\s*|[^.!?\n:=]{0,40}?[:=]\s*)" + _VALUE,
    re.I,
)

_CARD_RE = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
_KEY_RES = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat|xox[abprs]|AKIA|AIza)[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}(?:\.[A-Za-z0-9_\-]*)?"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}", re.I),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
]
_OTP_RE = re.compile(
    r"\b(?:otp|verification\s+code|security\s+code|passcode|one[-\s]?time\s+code|code)\b"
    r"(?P<conn>\s*(?:is|was|:|=|-)?\s*)(?P<val>\d{4,8})\b",
    re.I,
)
_EMP_RES = [
    re.compile(r"\bEMP[-_ ]?\d{3,}\b", re.I),
    re.compile(r"\b(?:employee|emp)\s*(?:id|no\.?|number|code)\s*[:#=-]?\s*(?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{3,}", re.I),
]


def _kind_for_cue(cue: str) -> str:
    for rx, kind in _CUE_KIND:
        if rx.search(cue):
            return kind
    return "password"


def _split_trailing(val: str):
    core = val.rstrip(".,;!?)")
    return core, val[len(core):]


def _is_secret_value(val: str, strong: bool) -> bool:
    core = val.strip("\"'")
    core, _ = _split_trailing(core)
    if not core or core.startswith("[MASKED_"):
        return False
    low = core.lower()
    if low in _STOP:
        return False
    has_digit = any(c.isdigit() for c in core)
    has_sym = any(not c.isalnum() for c in core)
    if has_digit or has_sym:
        return True
    return strong and len(core) >= 4


def mask(text: str):
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else "", []
    kinds = []

    def add(kind):
        if kind not in kinds:
            kinds.append(kind)

    out = text

    # 1. explicit patterns -------------------------------------------------
    def card_sub(m):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19:
            add("card")
            return _PLACEHOLDER["card"]
        return m.group(0)

    out = _CARD_RE.sub(card_sub, out)
    for rx in _KEY_RES:
        def key_sub(m):
            add("token")
            return _PLACEHOLDER["token"]
        out = rx.sub(key_sub, out)

    def otp_sub(m):
        add("otp")
        return m.group(0)[: m.start("val") - m.start(0)] + _PLACEHOLDER["otp"]

    out = _OTP_RE.sub(otp_sub, out)

    # 2. contextual values -------------------------------------------------
    def ctx_sub(m):
        conn = m.group("conn")
        cue = m.group("cue")
        val = m.group("val")
        strong = bool(re.search(r"is|was|are|were|be|[:=-]", conn, re.I)) or bool(
            re.match(r"(?:old|new|current|previous|temp)", cue, re.I)
        )
        if not _is_secret_value(val, strong):
            return m.group(0)
        _, tail = _split_trailing(val.strip("\"'"))
        add(_kind_for_cue(cue))
        return m.group(0)[: m.start("val") - m.start(0)] + _PLACEHOLDER[_kind_for_cue(cue)] + tail

    out = _CONTEXT_RE.sub(ctx_sub, out)

    def far_sub(m):
        val = m.group("val")
        if not _is_secret_value(val, True):
            return m.group(0)
        cue = m.group("cue")
        kind = _kind_for_cue(cue)
        _, tail = _split_trailing(val.strip("\"'"))
        add(kind)
        return m.group(0)[: m.start("val") - m.start(0)] + _PLACEHOLDER[kind] + tail

    out = _FAR_RE.sub(far_sub, out)

    # 3. employee ids ------------------------------------------------------
    for rx in _EMP_RES:
        def emp_sub(m):
            add("empid")
            return _PLACEHOLDER["empid"]
        out = rx.sub(emp_sub, out)

    return out, kinds
