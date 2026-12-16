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
