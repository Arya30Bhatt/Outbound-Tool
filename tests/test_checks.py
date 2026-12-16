import pytest

from app import ai, sequence
from app.checks import check_email
from app.db import set_setting

FACTS = "- Northlane tracks stock for retail teams.\n- Setup takes 2 days.\n- Works with Tally."
GOOD = "Hi {{first_name}},\n\nNorthlane tracks stock. Could it help {{company}}?"


def check(body, subject="Stock at {{company}}", **kwargs):
    return check_email(subject, body, FACTS, **kwargs)


def test_good_email_passes():
    assert check(GOOD) == []
    assert check("Setup takes 2 days and works with Tally.") == []


@pytest.mark.parametrize("body", [
    "Plans start at $2 a month.",          # price, even though "2" is in the facts
    "Teams see 30% less waste.",           # percentage
    "We save you hours every week.",       # saving
    "Our customers love it.",              # customer claim
    "We already work with Zudio stores.",  # customer name
    "We guarantee results.",
    "Hi {{last_name}}",
    "Hi [Name],",
    "Hi {first_name}",
])
def test_unsupported_content_is_blocked(body):
    assert check(body)


def test_imported_company_name_used_as_reference_is_blocked():
    assert check("Acme uses it daily.", banned_names=["Acme"])


def test_no_subject_and_too_long():
    assert "No subject" in check(GOOD, subject="  ")
    assert any("Too long" in p for p in check("word " * 121))
    assert check("word " * 120) == []


def test_word_limit_counts_the_longest_names():
    body = "word " * 119 + "{{company}}"
    assert check(body, longest_company="Acme") == []
    assert any("Too long" in p for p in check(body, longest_company="Very Long Name Ltd"))


def test_sample_sequence_passes_its_own_checks():
    for email in ai.SAMPLE_SEQUENCE:
        assert check_email(email.subject, email.body, FACTS) == []


def test_editing_removes_approval(conn):
    set_setting(conn, "facts", FACTS)
    sequence.generate(conn)
    email = ai.SAMPLE_SEQUENCE[0]
    assert sequence.save(conn, 1, email.subject, email.body, approve=True) == []
    sequence.save(conn, 1, email.subject, email.body, approve=False)
    assert conn.execute("SELECT approved FROM templates WHERE step = 1").fetchone()[0] == 0


def test_failed_generation_keeps_existing_emails(conn, monkeypatch):
    set_setting(conn, "facts", FACTS)
    sequence.generate(conn)

    def fail(facts):
        raise ai.AIError("down")

    monkeypatch.setattr(ai, "generate_sequence", fail)
    with pytest.raises(ai.AIError):
        sequence.generate(conn)
    assert conn.execute("SELECT COUNT(*) FROM templates").fetchone()[0] == 3


def test_ai_review_failure_blocks_approval(conn, monkeypatch):
    set_setting(conn, "facts", FACTS)
    sequence.generate(conn)

    def fail(*args):
        raise ai.AIError("down")

    monkeypatch.setattr(ai, "review_claims", fail)
    assert sequence.save(conn, 1, "Hello", GOOD, approve=True)
