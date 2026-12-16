import sqlite3

import pytest

from app import scheduler
from app.db import current_day
from app.scheduler import send_day

from .helpers import add_company, add_contact, approve_templates


def people(conn, count, domain="big.com", name="Big", score=80, tier="A", prefix="p"):
    add_company(conn, domain, name, score, tier)
    for number in range(count):
        add_contact(conn, f"{prefix}{number:02}@{domain}", domain)


def sent_on(conn, day):
    query = "SELECT email, step FROM sends WHERE day = ? ORDER BY rowid"
    return [tuple(row) for row in conn.execute(query, (day,))]


def run(conn, days):
    for _ in range(days):
        send_day(conn, current_day(conn))


def test_nothing_is_sent_before_approval(conn):
    people(conn, 3)
    assert send_day(conn, 1) == 0
    assert current_day(conn) == 2


def test_one_unapproved_email_blocks_everything(conn):
    people(conn, 3)
    approve_templates(conn)
    conn.execute("UPDATE templates SET approved = 0 WHERE step = 3")
    assert send_day(conn, 1) == 0


def test_at_most_ten_a_day(conn):
    people(conn, 25)
    approve_templates(conn)
    assert [send_day(conn, day) for day in (1, 2, 3)] == [10, 10, 5]


def test_follow_up_is_due_three_days_later(conn):
    people(conn, 1)
    approve_templates(conn)
    run(conn, 10)
    assert [tuple(r) for r in conn.execute("SELECT step, day FROM sends ORDER BY step")] == [(1, 1), (2, 4), (3, 7)]


def test_follow_ups_go_first_and_oldest_leads(conn):
    people(conn, 25)
    approve_templates(conn)
    run(conn, 3)
    # Day 4: the ten from day 1 are due. The 5 from day 3 are not.
    send_day(conn, 4)
    assert sent_on(conn, 4) == [(f"p{n:02}@big.com", 2) for n in range(10)]
    # Day 5: the ten from day 2 are due, ahead of anything newer.
    send_day(conn, 5)
    assert sent_on(conn, 5) == [(f"p{n:02}@big.com", 2) for n in range(10, 20)]


def test_waiting_follow_up_beats_newer_one_and_first_emails(conn):
    add_company(conn, "a.com", "Alpha", 90, "A")
    for email in ("old@a.com", "new@a.com", "fresh@a.com"):
        add_contact(conn, email, "a.com")
    approve_templates(conn)
    conn.execute("INSERT INTO sends VALUES ('new@a.com', 1, 3, '', '')")
    conn.execute("INSERT INTO sends VALUES ('old@a.com', 1, 2, '', '')")
    conn.execute("INSERT INTO settings VALUES ('current_day', '8')")
    send_day(conn, 8)
    assert [email for email, _ in sent_on(conn, 8)] == ["old@a.com", "new@a.com", "fresh@a.com"]


def test_order_is_score_then_company_then_email(conn):
    people(conn, 1, "z.com", "Zeta", 95, prefix="a")
    people(conn, 1, "y.com", "beta", 80, prefix="z")
    people(conn, 2, "x.com", "Alpha", 80, prefix="m")
    approve_templates(conn)
    send_day(conn, 1)
    assert [email for email, _ in sent_on(conn, 1)] == ["a00@z.com", "m00@x.com", "m01@x.com", "z00@y.com"]


def test_tier_c_stopped_paused_and_blocked_are_never_emailed(conn):
    people(conn, 1, "c.com", "Cee", 40, "C")
    people(conn, 4)
    conn.execute("UPDATE contacts SET state = 'stopped' WHERE email = 'p00@big.com'")
    conn.execute("UPDATE contacts SET state = 'paused' WHERE email = 'p01@big.com'")
    conn.execute("INSERT INTO suppressions VALUES ('p02@big.com', 'unsubscribed')")
    approve_templates(conn)
    send_day(conn, 1)
    assert sent_on(conn, 1) == [("p03@big.com", 1)]


def test_final_text_is_saved_with_names_filled_in(conn):
    people(conn, 1)
    approve_templates(conn)
    send_day(conn, 1)
    row = conn.execute("SELECT subject, body FROM sends").fetchone()
    assert tuple(row) == ("Email 1 for Big", "Hi Sam")


def test_repeating_a_day_sends_nothing(conn):
    people(conn, 25)
    approve_templates(conn)
    assert send_day(conn, 1) == 10
    assert send_day(conn, 1) is None
    assert conn.execute("SELECT COUNT(*) FROM sends").fetchone()[0] == 10


def test_crash_half_way_saves_nothing_and_rerun_has_no_duplicates(conn, monkeypatch):
    people(conn, 15)
    approve_templates(conn)
    real_render, calls = scheduler.render, []

    def crash_on_sixth_person(*args):
        calls.append(1)
        if len(calls) > 10:
            raise RuntimeError("power cut")
        return real_render(*args)

    monkeypatch.setattr(scheduler, "render", crash_on_sixth_person)
    with pytest.raises(RuntimeError):
        send_day(conn, 1)
    assert sent_on(conn, 1) == [] and current_day(conn) == 1

    monkeypatch.setattr(scheduler, "render", real_render)
    assert send_day(conn, 1) == 10
    assert len({email for email, _ in sent_on(conn, 1)}) == 10


def test_database_refuses_a_duplicate_email(conn):
    conn.execute("INSERT INTO sends VALUES ('a@b.com', 1, 1, '', '')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO sends VALUES ('a@b.com', 1, 2, '', '')")
