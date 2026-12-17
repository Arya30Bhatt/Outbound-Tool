"""The whole journey through the web pages, using the files in sample_data."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import app

SAMPLES = Path(__file__).parent.parent / "sample_data"
FILES = [("companies", "companies.csv"), ("contacts", "contacts.csv"),
         ("facts", "product_facts.md"), ("replies", "replies.csv")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    return TestClient(app)


def test_import_approve_run_nine_days_and_approve_a_reply(client):
    for kind, name in FILES:
        response = client.post(f"/import/{kind}", files={"file": (name, (SAMPLES / name).read_bytes())})
        assert response.status_code == 200
    client.post("/sequence/generate")
    conn = connect()
    for email in conn.execute("SELECT * FROM templates").fetchall():
        client.post(f"/sequence/{email['step']}",
                    data={"subject": email["subject"], "body": email["body"], "action": "approve"})
    assert conn.execute("SELECT SUM(approved) FROM templates").fetchone()[0] == 3

    for day in range(1, 10):
        client.post("/run-day", data={"expected_day": day})
    before = conn.execute("SELECT COUNT(*) FROM sends").fetchone()[0]
    client.post("/run-day", data={"expected_day": 9})  # repeated press
    assert conn.execute("SELECT COUNT(*) FROM sends").fetchone()[0] == before
    assert conn.execute("SELECT MAX(n) FROM (SELECT COUNT(*) n FROM sends GROUP BY day)").fetchone()[0] <= 10

    reply = conn.execute("SELECT * FROM replies WHERE draft_status = 'pending' ORDER BY id").fetchone()
    client.post(f"/replies/{reply['id']}/draft", data={"draft": reply["draft"], "action": "approve"})
    assert conn.execute("SELECT draft_status FROM replies WHERE id = ?",
                        (reply["id"],)).fetchone()[0] == "approved"
    for page in ("/", "/import", "/companies", "/sequence", "/sent", "/replies"):
        assert client.get(page).status_code == 200
    conn.close()


def test_bad_file_shows_a_clear_error(client):
    response = client.post("/import/companies", files={"file": ("x.csv", b"a,b\n1,2\n")})
    assert "Missing column(s): website" in response.text


def test_ai_edit_unapproves_and_preserves_checks(client, monkeypatch):
    for kind, name in FILES[:3]:
        client.post(f"/import/{kind}", files={"file": (name, (SAMPLES / name).read_bytes())})
    client.post("/sequence/generate", data={"instruction": "Focus on Tally"})
    conn = connect()
    email = conn.execute("SELECT * FROM templates WHERE step = 1").fetchone()
    assert "Tally" in email["body"]

    # Approve step 1 first
    client.post("/sequence/1", data={"subject": email["subject"], "body": email["body"], "action": "approve"})
    assert conn.execute("SELECT approved FROM templates WHERE step = 1").fetchone()[0] == 1

    # Sample-mode AI edit clears approval and updates the email cleanly
    res = client.post("/sequence/1/ai-edit", data={
        "subject": email["subject"], "body": email["body"], "instruction": "Make it casual and shorter"
    })
    assert res.status_code == 200
    updated = conn.execute("SELECT * FROM templates WHERE step = 1").fetchone()
    assert updated["approved"] == 0
    assert "Hey" in updated["body"]
    assert "updated with AI" in res.text

    # Re-approve, then simulate an AI edit returning an unsupported claim -> blocked & unapproved
    client.post("/sequence/1", data={"subject": updated["subject"], "body": updated["body"], "action": "approve"})
    assert conn.execute("SELECT approved FROM templates WHERE step = 1").fetchone()[0] == 1

    from app import ai
    monkeypatch.setattr(ai, "edit_email", lambda *_: ai.Email(subject="Save 50%", body="Hi {{first_name}}, we guarantee 50% off!"))
    bad_res = client.post("/sequence/1/ai-edit", data={
        "subject": updated["subject"], "body": updated["body"], "instruction": "Add 50% discount"
    })
    assert bad_res.status_code == 200
    flagged = conn.execute("SELECT * FROM templates WHERE step = 1").fetchone()
    assert flagged["approved"] == 0
    assert flagged["problems"] != "[]"
    assert "Blocked:" in bad_res.text

    # Unknown step returns 404
    assert client.post("/sequence/99/ai-edit", data={"instruction": "shorter"}).status_code == 404
    conn.close()
