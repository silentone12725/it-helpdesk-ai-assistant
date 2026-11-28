import pytest
from app.mask import mask


def test_summer_password_old():
    out, kinds = mask("My old password is Summer@2026 and it expired")
    assert "Summer@2026" not in out and "2026" not in out
    assert "[MASKED_PASSWORD]" in out
    assert "password" in kinds


@pytest.mark.parametrize("msg", [
    "my password: Summer@2026",
    "password is Summer@2026.",
    "password=Summer@2026",
    "My current password Summer@2026 does not work",
    "old password - Summer@2026",
    "The password for my account is Summer@2026, please reset",
    'my password is "Summer@2026"',
])
def test_summer_variants_never_survive(msg):
    out, kinds = mask(msg)
    assert "Summer@2026" not in out
    assert "Summer" not in out
    assert "password" in kinds


def test_trailing_punctuation_preserved():
    out, _ = mask("password is Summer@2026.")
    assert out.endswith("[MASKED_PASSWORD].")


def test_otp_contextual():
    out, kinds = mask("my OTP is 482913")
    assert "482913" not in out and "[MASKED_OTP]" in out and "otp" in kinds


def test_otp_verification_code():
    out, kinds = mask("verification code 7741 did not arrive")
    assert "7741" not in out and "otp" in kinds


def test_pin_masked():
    out, _ = mask("my PIN is 4321")
    assert "4321" not in out


def test_token_prefixes():
    for tok in ["sk-abcdef1234567890", "ghp_abcdefgh12345678", "AKIAABCDEFGH12345",
                "eyJhbGciOiJIUzI1.eyJzdWIiOiIx.sig123"]:
        out, kinds = mask("here is " + tok + " ok")
        assert tok not in out, tok
        assert "token" in kinds


def test_bearer_token():
    out, kinds = mask("Authorization: Bearer abcdef1234567890xyz")
    assert "abcdef1234567890xyz" not in out and "token" in kinds


def test_long_hex_token():
    h = "a" * 16 + "0123456789abcdef"
    out, kinds = mask("key " + h)
    assert h not in out and "token" in kinds


def test_token_cue():
    out, kinds = mask("my token is abc123xyz")
    assert "abc123xyz" not in out and "[MASKED_TOKEN]" in out


@pytest.mark.parametrize("card", ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111"])
def test_cards(card):
    out, kinds = mask("card " + card + " charged")
    assert "4111" not in out
    assert "[MASKED_CARD]" in out and "card" in kinds


def test_empid():
    out, kinds = mask("My employee ID is EMP12345 thanks")
    assert "12345" not in out and "empid" in kinds


def test_empid_forms():
    for s in ["EMP10234", "emp-10234", "employee id: A10234"]:
        out, kinds = mask("id " + s)
        assert "10234" not in out, s
        assert "empid" in kinds


def test_multiple_kinds():
    out, kinds = mask("EMP10234 password is Summer@2026 otp 123456 card 4111 1111 1111 1111")
    for s in ["10234", "Summer@2026", "123456", "4111"]:
        assert s not in out
    assert set(kinds) >= {"password", "otp", "card", "empid"}


# ---- no over-masking
@pytest.mark.parametrize("msg", [
    "VPN is not connecting since morning",
    "I forgot my password and need to reset it",
    "My password expired yesterday",
    "my password is not working",
    "Teams is slow on my Windows 11 laptop",
    "printer FL3-PRN-01 is jammed",
    "Please reset my password",
    "Raise a ticket for INC-1042 please",
    "I have 3 meetings at 10:30 and 2026 budget review",
    "mera password bhool gaya",
    "The token expired, how to get a new one?",
    "OTP not received",
    "",
])
def test_no_overmasking(msg):
    out, kinds = mask(msg)
    assert out == msg
    assert kinds == []


def test_short_number_not_card():
    out, kinds = mask("ticket 1234567890 opened")  # 10 digits
    assert out == "ticket 1234567890 opened" and "card" not in kinds


def test_idempotent():
    once, _ = mask("password is Summer@2026 otp 123456")
    twice, k2 = mask(once)
    assert once == twice and k2 == []


def test_non_string():
    assert mask(None) == ("", [])
    assert mask("") == ("", [])


def test_returns_tuple_types():
    out, kinds = mask("hello")
    assert isinstance(out, str) and isinstance(kinds, list)
