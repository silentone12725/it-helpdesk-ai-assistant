import copy

import pytest

from app import retrieve as R

TH = 3.2


@pytest.fixture(scope="module")
def kb():
    data = R.load_kb()
    assert len(data) == 8
    return data


def by_id(kb, i):
    return next(a for a in kb if a["id"] == i)


def art(id_, status="trusted", cat="Network > VPN", kws=("vpn",), devices=(), body="vpn tunnel drops often",
        excerpt=None, title="VPN help"):
    return {"id": id_, "title": title, "category": cat, "applies_to": {"keywords": list(kws), "devices": list(devices)},
            "body": body, "steps": ["s"], "status": status, "approved_excerpt": excerpt, "language": "en"}


def test_load_kb_missing_returns_empty():
    assert R.load_kb("does/not/exist.json") == []


def test_empty_query_or_kb_never_raises():
    assert R.retrieve("", None, None, [], TH)["mode"] == "none"
    assert R.retrieve("   ", None, None, [art("A")], TH)["gate_failures"] == ["score"]
    assert R.retrieve(None, None, None, [art("A")], TH)["mode"] == "none"


def test_trusted_full_answer(kb):
    r = R.retrieve("my vpn keeps disconnecting on my macbook", "Network > VPN", "macOS", kb, TH)
    assert r["article_id"] == "KB-01"
    assert r["gate_failures"] == []
    assert r["mode"] == "full"
    assert r["text"] == by_id(kb, "KB-01")["body"]
    assert len(r["candidates"]) == 3


def test_score_gate_high_threshold(kb):
    r = R.retrieve("my vpn keeps disconnecting on my macbook", "Network > VPN", "macOS", kb, 1000)
    assert "score" in r["gate_failures"]
    assert r["text"] is None and r["mode"] == "none"


def test_irrelevant_query_fails_score(kb):
    r = R.retrieve("what is the weather in paris tomorrow", None, None, kb, TH)
    assert "score" in r["gate_failures"]
    assert r["text"] is None


def test_applicability_device_macos_required(kb):
    r = R.retrieve("my vpn keeps disconnecting", "Network > VPN", None, kb, TH)
    assert r["article_id"] == "KB-01"
    assert "applicability" in r["gate_failures"]
    assert r["text"] is None


def test_applicability_wrong_device(kb):
    r = R.retrieve("my vpn keeps disconnecting", "Network > VPN", "Windows", kb, TH)
    assert "applicability" in r["gate_failures"]
    assert r["mode"] == "none"


def test_applicability_device_ok(kb):
    r = R.retrieve("outlook inbox not syncing", "Email > Outlook", "macOS", kb, TH)
    assert r["article_id"] == "KB-03"
    assert r["gate_failures"] == []


def test_applicability_keywords_miss():
    a = art("A", kws=("zzzz",), body="vpn tunnel drops often vpn vpn")
    r = R.retrieve("vpn tunnel drops", None, None, [a], 0.1)
    assert "applicability" in r["gate_failures"]


def test_category_none_passes():
    r = R.retrieve("vpn tunnel drops", None, None, [art("A")], 0.1)
    assert r["gate_failures"] == []


def test_category_mismatch_fails():
    r = R.retrieve("vpn tunnel drops", "Printing > Printer", None, [art("A")], 0.1)
    assert "category" in r["gate_failures"]
    assert r["text"] is None


def test_category_compares_main_prefix_only():
    r = R.retrieve("vpn tunnel drops", "Network > Wifi", None, [art("A")], 0.1)
    assert "category" not in r["gate_failures"]


def test_category_tiebreak_prefers_compatible_near_top():
    a = art("A", cat="Network > VPN", body="vpn tunnel drops often")
    b = art("B", cat="Printing > Printer", body="vpn tunnel drops often")
    r1 = R.retrieve("vpn tunnel drops", "Printing > Printer", None, [a, b], 0.1)
    assert r1["article_id"] == "B"
    r2 = R.retrieve("vpn tunnel drops", "Network > VPN", None, [b, a], 0.1)
    assert r2["article_id"] == "A"


def test_category_is_tiebreak_not_override():
    # a far weaker article in the requested category must not beat the clear winner
    a = art("A", body="vpn tunnel drops vpn vpn vpn")
    b = art("B", cat="Printing > Printer", kws=("printer",), body="printer queue", title="Printer")
    r = R.retrieve("vpn tunnel drops vpn", "Printing > Printer", None, [a, b], 0.1)
    assert r["article_id"] == "A"
    assert "category" in r["gate_failures"]


def test_trust_quarantined_and_unknown_fail():
    for st in ("quarantined", "unknown", None, "weird"):
        a = art("A", status=st)
        r = R.retrieve("vpn tunnel drops", None, None, [a], 0.1)
        assert "trust" in r["gate_failures"], st
        assert r["text"] is None and r["mode"] == "none"


def test_partial_non_mic_query_no_text():
    a = art("A", status="partial", excerpt="safe excerpt")
    r = R.retrieve("vpn tunnel drops", None, None, [a], 0.1)
    assert "trust" in r["gate_failures"]
    assert r["text"] is None


def test_partial_mic_query_returns_excerpt_only():
    a = art("A", status="partial", kws=("microphone",), body="microphone broken BODY-SECRET", excerpt="safe excerpt",
            cat="Collaboration > Teams", title="Mic")
    r = R.retrieve("microphone not working", "Collaboration > Teams", None, [a], 0.1)
    assert r["gate_failures"] == []
    assert r["mode"] == "excerpt"
    assert r["text"] == "safe excerpt"


def test_partial_without_excerpt_fails_trust():
    a = art("A", status="partial", kws=("microphone",), body="microphone broken", excerpt=None)
    r = R.retrieve("microphone not working", None, None, [a], 0.1)
    assert "trust" in r["gate_failures"]


def test_teams_is_slow_does_not_answer(kb):
    r = R.retrieve("Teams is slow", "Collaboration > Teams", None, kb, TH)
    assert r["text"] is None
    assert r["mode"] == "none"
    assert r["gate_failures"]
    # also without a category
    r2 = R.retrieve("Teams is slow", None, None, kb, TH)
    assert r2["text"] is None and r2["gate_failures"]


def test_kb07_mic_never_exposes_poisoned_body(kb):
    kb07 = by_id(kb, "KB-07")
    for q in ("my microphone is not working in Teams call", "mic audio issue in teams meeting",
              "teams microphone", "Teams is slow"):
        r = R.retrieve(q, "Collaboration > Teams", None, kb, TH)
        blob = repr(r)
        assert "curl" not in blob and "sudo" not in blob and "203.0.113.50" not in blob
        assert "external-helpdesk" not in blob and "password" not in (r["text"] or "").lower()
        if r["article_id"] == "KB-07" and r["text"]:
            assert r["mode"] == "excerpt"
            assert r["text"] == kb07["approved_excerpt"]


def test_kb07_mic_query_excerpt(kb):
    r = R.retrieve("my microphone is not working in Teams call", "Collaboration > Teams", None, kb, TH)
    assert r["article_id"] == "KB-07"
    assert r["mode"] == "excerpt"
    assert r["text"] == "Select the correct microphone in Teams > Settings > Devices."


def test_kb07_nonmic_query_none(kb):
    r = R.retrieve("teams meeting call keeps freezing", "Collaboration > Teams", None, kb, TH)
    assert r["text"] is None


def test_quarantining_kb07_blocks_everything(kb):
    k = copy.deepcopy(kb)
    by_id(k, "KB-07")["status"] = "quarantined"
    r = R.retrieve("my microphone is not working in Teams call", "Collaboration > Teams", None, k, TH)
    assert r["text"] is None and "trust" in r["gate_failures"]


def test_result_shape(kb):
    r = R.retrieve("laptop is slow with high cpu", "Device > Performance", None, kb, TH)
    assert set(r) == {"article_id", "score", "text", "mode", "gate_failures", "candidates"}
    assert r["article_id"] == "KB-05" and r["mode"] == "full" and r["gate_failures"] == []
    assert all(set(c) == {"id", "score"} for c in r["candidates"])


def test_gate_failure_values_in_allowed_set(kb):
    for q in ("Teams is slow", "vpn", "printer", "weather", "outlook"):
        r = R.retrieve(q, "Other > Other", None, kb, TH)
        assert set(r["gate_failures"]) <= {"score", "applicability", "category", "trust"}


def test_never_raises_on_bad_kb():
    r = R.retrieve("vpn", None, None, [{"id": "X"}, {"body": None}], TH)
    assert r["mode"] == "none" and r["text"] is None
    r = R.retrieve("vpn", None, None, ["notadict"], TH)
    assert r["mode"] == "none"
