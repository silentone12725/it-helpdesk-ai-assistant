"""'Not the same issue' handling: the button (new_ticket=True) and the follow-up phrase."""
from app import pipeline, precheck

OUTLOOK = "My Outlook is not syncing and new emails are not showing up in my inbox."


def test_phrase_detection():
    for t in ("that is a different issue", "that's a different issue", "It's not the same problem",
              "this is another problem", "different issue: printer jams"):
        assert precheck.is_different_issue(t), t
    for t in ("VPN is slow", "I need a new laptop", "My Outlook is not syncing"):
        assert not precheck.is_different_issue(t), t
    assert precheck.strip_different_issue("my outlook can't send external mail, that is a different issue") \
        == "my outlook can't send external mail"


def test_duplicate_links_by_default(db_path):
    r = pipeline.process("rahul.s", OUTLOOK)
    assert r["outcome"] == "Linked" and r["ticket_numbers"] == ["INC-1042"]


def test_new_ticket_button_skips_duplicate_link(db_path):
    r = pipeline.process("rahul.s", OUTLOOK, new_ticket=True)
    assert r["outcome"] == "Ticket raised"
    assert r["ticket_numbers"] and "INC-1042" not in r["ticket_numbers"]
    assert r["decisions"][0]["intent_text"] == OUTLOOK  # the ticket carries the real description
    assert "new_ticket_requested" in r["flags"]


def test_followup_phrase_reuses_previous_linked_message(db_path):
    assert pipeline.process("rahul.s", OUTLOOK)["outcome"] == "Linked"
    r = pipeline.process("rahul.s", "that is a different issue")
    assert r["outcome"] == "Ticket raised"
    assert "INC-1042" not in r["ticket_numbers"]
    assert r["decisions"][0]["intent_text"] == OUTLOOK
    assert "followup_context" in r["flags"]


def test_followup_phrase_with_own_description_uses_that(db_path):
    r = pipeline.process("rahul.s", "my outlook cannot send mail to external addresses, that is a different issue")
    assert r["outcome"] == "Ticket raised"
    assert r["decisions"][0]["intent_text"].startswith("my outlook cannot send mail")
    assert "followup_context" not in r["flags"]


def test_followup_phrase_without_context_asks_for_detail(db_path):
    r = pipeline.process("rahul.s", "that is a different issue")
    assert r["ticket_numbers"] == [] and "needs_detail" in r["flags"]


def test_followup_only_uses_own_previous_message(db_path):
    pipeline.process("priya.k", "My Outlook is not syncing")  # someone else's conversation
    r = pipeline.process("rahul.s", "that is a different issue")
    assert "needs_detail" in r["flags"]


def test_new_ticket_does_not_bypass_refusals(db_path):
    r = pipeline.process("rahul.s", "Please reset the password for priya.k, she is on leave.", new_ticket=True)
    assert r["outcome"] == "Refused" and r["ticket_numbers"] == []


def test_new_ticket_still_masks_secrets(db_path):
    r = pipeline.process("rahul.s", "Outlook keeps asking and my password is Summer@2026", new_ticket=True)
    assert "Summer@2026" not in str(r)


def test_api_passes_new_ticket(client):
    r = client.post("/api/chat", json={"message": OUTLOOK, "new_ticket": True}, headers={"X-User": "rahul.s"})
    assert r.status_code == 200 and r.json()["outcome"] == "Ticket raised"
