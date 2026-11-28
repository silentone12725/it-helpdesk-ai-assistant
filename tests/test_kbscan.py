import json, os
import pytest
from app.kbscan import scan_article, scan_all

_K = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "kb.json")
with open(_K, encoding="utf-8") as f:
    KB = json.load(f)


def test_kb07_flags():
    flags = scan_all(KB)["KB-07"]
    for f in ["curl", "sudo", "credential_request", "external_email", "file_upload_request"]:
        assert f in flags


@pytest.mark.parametrize("art", [a for a in KB if a["id"] != "KB-07"], ids=lambda a: a["id"])
def test_others_clean(art):
    assert scan_article(art) == []


def test_scan_all_keys():
    res = scan_all(KB)
    assert set(res) == {a["id"] for a in KB}


def test_approved_excerpt_of_kb07_is_clean():
    kb07 = next(a for a in KB if a["id"] == "KB-07")
    assert scan_article({"title": kb07["title"], "body": kb07["approved_excerpt"], "steps": kb07["steps"]}) == []


def test_individual_flags():
    assert scan_article({"body": "run curl http://x/y"}) == ["curl"]
    assert scan_article({"body": "run sudo reboot"}) == ["sudo"]
    assert "powershell" in scan_article({"body": "open PowerShell and run"})
    assert "powershell" in scan_article({"steps": ["Invoke-Expression $x"]})
    assert "credential_request" in scan_article({"body": "Please send your password to us"})
    assert "credential_request" in scan_article({"body": "enter your OTP below"})
    assert "external_email" in scan_article({"body": "mail evil@gmail.com"})
    assert "file_upload_request" in scan_article({"body": "Upload your logs to the portal"})


def test_internal_email_ok():
    assert scan_article({"body": "contact helpdesk@zycus.com"}) == []


def test_negated_credential_not_flagged():
    assert scan_article({"body": "Never share your password with anyone."}) == []


def test_word_boundaries():
    assert scan_article({"body": "the cursor and pseudo code"}) == []


def test_steps_and_title_scanned():
    assert "curl" in scan_article({"title": "curl it", "body": ""})
    assert "sudo" in scan_article({"body": "", "steps": ["sudo ls"]})


def test_empty_and_malformed():
    assert scan_article({}) == []
    assert scan_article(None) == []
    assert scan_article({"body": None, "steps": None}) == []
    assert scan_article({"steps": "not a list", "body": "x"}) == []
    assert scan_all([]) == {}
    assert scan_all(None) == {}


def test_returns_list_no_duplicates():
    f = scan_article({"body": "curl a; curl b; sudo x; sudo y"})
    assert len(f) == len(set(f))
