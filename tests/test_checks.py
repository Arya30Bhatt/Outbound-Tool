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


def test_provider_priority_and_lightweight_defaults(monkeypatch):
    monkeypatch.delenv("OUTBOUND_SAMPLE_MODE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)

    assert ai.active_provider() == ("sample", None)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert ai.active_provider() == ("anthropic", "claude-haiku-5-5")

    monkeypatch.setenv("GEMINI_API_KEY", "gem-test")
    assert ai.active_provider() == ("gemini", "gemini-3.5-flash-lite")

    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom")
    assert ai.active_provider() == ("gemini", "gemini-custom")

    monkeypatch.setenv("OUTBOUND_SAMPLE_MODE", "1")
    assert ai.active_provider() == ("sample", None)


def test_gemini_schema_uses_uppercase_types_and_handles_400_detail(monkeypatch):
    schema = ai._gemini_schema(ai.Sequence)
    assert schema["type"] == "OBJECT"
    assert schema["properties"]["emails"]["type"] == "ARRAY"
    assert schema["properties"]["emails"]["items"]["type"] == "OBJECT"
    assert schema["properties"]["emails"]["items"]["properties"]["subject"]["type"] == "STRING"

    import httpx

    def mock_400(detail):
        req = httpx.Request("POST", "https://example.com")
        resp = httpx.Response(400, json={"error": {"message": detail}}, request=req)
        def raise_post(*args, **kwargs):
            resp.raise_for_status()
        return raise_post

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(httpx, "post", mock_400("API key not valid. Please pass a valid API key."))
    with pytest.raises(ai.AIError, match="GEMINI_API_KEY"):
        ai._ask_gemini("sys", "hi", ai.Email, "gemini-3.5-flash-lite")

    monkeypatch.setattr(httpx, "post", mock_400("Invalid JSON payload received."))
    with pytest.raises(ai.AIError, match="Invalid JSON payload received"):
        ai._ask_gemini("sys", "hi", ai.Email, "gemini-3.5-flash-lite")


def test_format_email_body_restores_paragraphs_and_signoff():
    collapsed = (
        "Hi {{first_name}}, happy new year! Northlane tracks stock for {{company}}. "
        "Would you be open to a quick chat? Best regards, The Northlane team"
    )
    formatted = ai._format_email_body(collapsed)
    assert formatted == (
        "Hi {{first_name}},\n\n"
        "happy new year! Northlane tracks stock for {{company}}.\n\n"
        "Would you be open to a quick chat?\n\n"
        "Best regards,\nThe Northlane team"
    )
    no_signoff = "Hi {{first_name}}, Northlane works with Tally. Can we talk?"
    assert ai._format_email_body(no_signoff).endswith("Best regards,\nThe Northlane team")


def test_gemini_503_retries_and_falls_back(monkeypatch):
    import httpx
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        req = httpx.Request("POST", url)
        if "gemini-3.5-flash-lite" in url:
            return httpx.Response(503, json={"error": {"message": "high demand"}}, request=req)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"subject": "Hi", "body": "Body"}'}]}}]},
            request=req,
        )

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(ai.time, "sleep", lambda *_: None)
    monkeypatch.setattr(httpx, "post", fake_post)

    res = ai._ask_gemini("sys", "hi", ai.Email, "gemini-3.5-flash-lite")
    assert res.subject == "Hi"
    assert len(calls) == 3
    assert "gemini-3.1-flash-lite" in calls[-1]


def test_vercel_defaults_db_to_tmp(monkeypatch):
    from app import db
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    captured = {}
    real_connect = db.sqlite3.connect

    def fake_connect(p, **kwargs):
        captured["path"] = p
        return real_connect(":memory:", **kwargs)

    monkeypatch.setattr(db.sqlite3, "connect", fake_connect)
    conn = db.connect()
    conn.close()
    assert captured["path"] == "/tmp/outbound.db"
