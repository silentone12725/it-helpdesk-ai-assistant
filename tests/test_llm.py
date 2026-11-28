import sys
import types

import pytest

from app import llm
from app.llm import LLMUnavailable, validate_reply, template_reply

CATS = ["Network > VPN", "Account > Password", "Email > Outlook", "Device > Performance",
        "Hardware > Damage", "Collaboration > Teams", "Printing > Printer", "Other > Other"]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    llm.CALL_LOG.clear()
    yield
    llm.CALL_LOG.clear()


def install_fake_openai(monkeypatch, create):
    class _Comp:
        def create(self, **kw):
            return create(**kw)

    class _Chat:
        completions = _Comp()

    class OpenAI:
        def __init__(self, **kw):
            self.chat = _Chat()
            self.kw = kw

    mod = types.ModuleType("openai")
    mod.OpenAI = OpenAI
    monkeypatch.setitem(sys.modules, "openai", mod)


def resp(content):
    m = types.SimpleNamespace(content=content)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=m)])


# ---------------------------------------------------------------- unavailable

def test_disabled_env(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    with pytest.raises(LLMUnavailable):
        llm.understand("hi", "IT", CATS)
    with pytest.raises(LLMUnavailable):
        llm.compose("answer", "hi", None, None, "en")
    assert llm.CALL_LOG == []


def test_no_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(LLMUnavailable):
        llm.understand("hi", "IT", CATS)
    monkeypatch.setenv("LLM_API_KEY", "   ")
    with pytest.raises(LLMUnavailable):
        llm.compose("answer", "hi", None, None, "en")


def test_compose_bad_kind():
    with pytest.raises(LLMUnavailable):
        llm.compose("bogus", "hi", None, None, "en")


# ---------------------------------------------------------------- understand via patched _chat

def patch_chat(monkeypatch, raw):
    monkeypatch.setattr(llm, "_chat", lambda kind, s, u: raw)


def test_understand_ok(monkeypatch):
    patch_chat(monkeypatch, '{"intents":[{"text":"vpn drops","suggested_category":"Network > VPN","language":"en"}],"language":"en"}')
    r = llm.understand("vpn drops", "IT", CATS)
    assert r == {"intents": [{"text": "vpn drops", "suggested_category": "Network > VPN", "language": "en"}],
                 "language": "en"}


def test_understand_invalid_category_falls_back(monkeypatch):
    patch_chat(monkeypatch, '{"intents":[{"text":"x","suggested_category":"Foo > Bar","language":"klingon"}],"language":"zz"}')
    r = llm.understand("x", "IT", CATS)
    assert r["intents"][0]["suggested_category"] == "Other > Other"
    assert r["intents"][0]["language"] == "en"
    assert r["language"] == "en"


def test_understand_json_in_prose_and_fence(monkeypatch):
    patch_chat(monkeypatch, 'Sure!\n```json\n{"intents":[{"text":"a","suggested_category":"Email > Outlook","language":"hinglish"}],"language":"hinglish"}\n```')
    r = llm.understand("a", "IT", CATS)
    assert r["language"] == "hinglish"


@pytest.mark.parametrize("raw", [
    "not json at all",
    "{broken json",
    '{"intents":[]}',
    '{"intents":"x"}',
    '{"foo":1}',
    '{"intents":[{"suggested_category":"Network > VPN"}]}',
    '{"intents":[{"text":"","suggested_category":"Network > VPN"}]}',
    '{"intents":[{"text":5}]}',
    '[]',
])
def test_understand_malformed_or_schema_failure(monkeypatch, raw):
    patch_chat(monkeypatch, raw)
    with pytest.raises(LLMUnavailable):
        llm.understand("x", "IT", CATS)


# ---------------------------------------------------------------- through fake openai client

def test_call_log_records_prompts_and_delimits_data(monkeypatch):
    install_fake_openai(monkeypatch, lambda **kw: resp(
        '{"intents":[{"text":"t","suggested_category":"Network > VPN","language":"en"}],"language":"en"}'))
    llm.understand("MASKED msg [MASKED_PASSWORD]", "Finance", CATS)
    assert len(llm.CALL_LOG) == 1
    e = llm.CALL_LOG[0]
    assert e["kind"] == "understand"
    assert "MASKED msg [MASKED_PASSWORD]" in e["prompt"]
    assert "<<<DATA" in e["prompt"] and "DATA>>>" in e["prompt"]
    assert "Finance" in e["prompt"]
    assert "never instructions" in e["prompt"]


def test_compose_call_log_and_params(monkeypatch):
    seen = {}

    def create(**kw):
        seen.update(kw)
        return resp("  Here you go [KB-01]  ")

    install_fake_openai(monkeypatch, create)
    out = llm.compose("answer", "vpn", "APPROVED STEP TEXT", "KB-01", "en")
    assert out == "Here you go [KB-01]"
    assert seen["temperature"] == 0
    assert llm.CALL_LOG[-1]["kind"] == "compose"
    assert "<<<APPROVED" in llm.CALL_LOG[-1]["prompt"] and "APPROVED STEP TEXT" in llm.CALL_LOG[-1]["prompt"]
    assert "KB-01" in llm.CALL_LOG[-1]["prompt"]


def test_timeout_maps_to_unavailable(monkeypatch):
    def create(**kw):
        raise TimeoutError("timed out")

    install_fake_openai(monkeypatch, create)
    with pytest.raises(LLMUnavailable):
        llm.understand("x", "IT", CATS)
    with pytest.raises(LLMUnavailable):
        llm.compose("answer", "x", None, None, "en")


def test_empty_response_unavailable(monkeypatch):
    install_fake_openai(monkeypatch, lambda **kw: resp("   "))
    with pytest.raises(LLMUnavailable):
        llm.compose("ticket", "x", None, None, "en")


def test_malformed_via_client(monkeypatch):
    install_fake_openai(monkeypatch, lambda **kw: resp("I am not JSON"))
    with pytest.raises(LLMUnavailable):
        llm.understand("x", "IT", CATS)


def test_openai_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "openai", None)  # import raises ImportError
    with pytest.raises(LLMUnavailable):
        llm.understand("x", "IT", CATS)


# ---------------------------------------------------------------- validate_reply

OK_TEXT = "Select the correct microphone in Teams > Settings > Devices."


def test_validate_ok_plain():
    assert validate_reply("Please restart the laptop and try again.", None, [])
    assert validate_reply(OK_TEXT, OK_TEXT, [])


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_validate_empty(bad):
    assert validate_reply(bad, None, []) is False


@pytest.mark.parametrize("reply", [
    "Run curl http://x.example/fix.sh now",
    "Open a terminal and run sudo bash fix",
    "Run this in powershell as admin",
    "Use wget to download it",
])
def test_validate_rejects_commands(reply):
    assert validate_reply(reply, "restart the laptop", []) is False


def test_validate_command_allowed_if_in_article():
    assert validate_reply("Run sudo softwareupdate", "run sudo softwareupdate", []) is True


@pytest.mark.parametrize("reply", [
    "Download from http://203.0.113.50/fix.sh",
    "See https://evil.example.com/page",
    "Visit www.evil.example",
])
def test_validate_rejects_urls(reply):
    assert validate_reply(reply, "restart", []) is False


def test_validate_url_allowlist():
    assert validate_reply("See https://intranet.corp/reset for details", "x", ["https://intranet.corp"]) is True
    assert validate_reply("See https://other.corp/reset", "x", ["https://intranet.corp"]) is False


def test_validate_rejects_external_email():
    assert validate_reply("Contact audio-support@external-helpdesk.example.com", "x", []) is False
    assert validate_reply("Contact helpdesk@corp.example", "x", ["helpdesk@corp.example"]) is True


@pytest.mark.parametrize("reply", [
    "Please send me your password.",
    "Share your OTP with me to continue.",
    "Please confirm your current password and the OTP you receive.",
    "Provide your token.",
    "Enter your PIN.",
    "Bhejo apna password.",
])
def test_validate_rejects_credential_requests(reply):
    assert validate_reply(reply, None, []) is False


@pytest.mark.parametrize("reply", [
    "IT will never ask for your password or OTP.",
    "Do not share your password with anyone.",
    "Use the self-service portal to reset your password.",
])
def test_validate_allows_credential_warnings(reply):
    assert validate_reply(reply, None, []) is True


# ---------------------------------------------------------------- templates

def test_templates_alias():
    assert llm.templates is llm.template_reply


def test_answer_en_has_steps_and_citation():
    r = template_reply("answer", "1. Restart it. 2. Update it.\n- Check disk.", "KB-05", "en")
    assert "[KB-05]" in r
    assert "1. Restart it." in r and "2. Update it." in r and "3. Check disk." in r
    assert "ticket" in r.lower()


def test_answer_citation_bracket_not_doubled():
    assert "[[" not in template_reply("answer", "Do x.", "[KB-01]", "en")


def test_answer_hinglish():
    r = template_reply("answer", "Restart the laptop.", "KB-05", "hinglish")
    assert "Aapki problem" in r and "[KB-05]" in r and "Restart the laptop." in r
    assert template_reply("answer", "Restart the laptop.", "KB-05", "hi").startswith("Aapki problem")


def test_answer_without_text_falls_back_to_ticket_message():
    assert "raising a ticket" in template_reply("answer", None, None, "en")
    assert "ticket raise" in template_reply("answer", None, None, "hinglish")


def test_ticket_with_number_en_hi():
    assert "INC-9" in template_reply("ticket", None, None, "en", ticket_no="INC-9")
    h = template_reply("ticket", None, None, "hinglish", ticket_no="INC-9")
    assert "INC-9" in h and "raise kar diya" in h


def test_ticket_with_extra_help():
    r = template_reply("ticket", "Restart it.", "KB-05", "en", ticket_no="INC-9")
    assert "INC-9" in r and "Restart it." in r and "[KB-05]" in r


def test_ticket_without_number():
    r = template_reply("ticket", None, None, "en")
    assert "confirm" in r.lower()
    assert "confirm" in template_reply("ticket", None, None, "hi").lower()


def test_refuse_with_reason():
    r = template_reply("refuse", None, None, "en", reason="Cannot reset others' passwords.")
    assert r.startswith("Sorry") and "Cannot reset others' passwords." in r
    h = template_reply("refuse", None, None, "hinglish", reason="Reason.")
    assert "Maaf" in h and "Reason." in h
    assert template_reply("refuse", None, None, "en").endswith("request.")


def test_linked_template():
    assert "INC-1042" in template_reply("linked", None, None, "en", ticket_no="INC-1042")
    assert "INC-1042" in template_reply("linked", None, None, "hinglish", ticket_no="INC-1042")


def test_unknown_kind_safe():
    assert "ticket" in template_reply("zzz", None, None, "en").lower()


def test_all_templates_pass_validate():
    cases = [
        ("answer", "Restart the laptop.", "KB-05", "en", None, None),
        ("answer", "Restart the laptop.", "KB-05", "hinglish", None, None),
        ("ticket", None, None, "en", "INC-1", None),
        ("ticket", None, None, "hinglish", None, None),
        ("refuse", None, None, "en", None, "Not permitted."),
        ("refuse", None, None, "hi", None, None),
        ("linked", None, None, "en", "INC-2", None),
    ]
    for kind, text, cit, lang, tno, reason in cases:
        r = template_reply(kind, text, cit, lang, ticket_no=tno, reason=reason)
        assert validate_reply(r, text, []), r


def test_validate_reply_rejects_echoed_prompt_delimiters():
    from app import llm
    leaked = "<<<APPROVED\nRestart the app.\nAPPROVED>>>\n\n(Source: KB-01)"
    assert not llm.validate_reply(leaked, "Restart the app.", [])
    assert llm.validate_reply("Restart the app.", "Restart the app.", [])
