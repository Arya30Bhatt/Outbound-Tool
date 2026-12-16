"""Which emails go out on a day, and saving them exactly once."""
import re

from .db import current_day, set_setting, transaction

DAILY_LIMIT = 10
FOLLOW_UP_GAP_DAYS = 3
STEPS = 3

# Everyone who may still be emailed, with how far they are in the sequence.
CANDIDATES = """
SELECT c.email, c.first_name, co.name AS company, co.score,
       COALESCE(MAX(s.step), 0) AS last_step, MAX(s.day) AS last_day
FROM contacts c
JOIN companies co ON co.domain = c.domain
LEFT JOIN sends s ON s.email = c.email
WHERE c.state = 'active' AND co.tier IN ('A', 'B')
  AND c.email NOT IN (SELECT email FROM suppressions)
GROUP BY c.email
"""


def _rank(person):
    return (-person["score"], person["company"].lower(), person["email"])


def plan_day(candidates, day, limit=DAILY_LIMIT):
    """Pure function: return the people to email today, in order."""
    follow_ups = [p for p in candidates
                  if 0 < p["last_step"] < STEPS and day - p["last_day"] >= FOLLOW_UP_GAP_DAYS]
    follow_ups.sort(key=lambda p: (p["last_day"], *_rank(p)))
    first_emails = sorted((p for p in candidates if p["last_step"] == 0), key=_rank)
    return (follow_ups + first_emails)[:limit]


def render(text, first_name, company):
    values = {"first_name": first_name or "there", "company": company or "your company"}
    return re.sub(r"\{\{(first_name|company)\}\}", lambda match: values[match[1]], text)


def approved_templates(conn):
    """The sequence, or None until all three emails are approved."""
    rows = conn.execute("SELECT * FROM templates WHERE approved = 1").fetchall()
    return {row["step"]: row for row in rows} if len(rows) == STEPS else None


def send_day(conn, expected_day):
    """Send one day's emails and move to the next day, in one transaction.

    Returns the number sent, or None if expected_day was already processed.
    A crash part way through saves nothing, so running again is safe.
    """
    with transaction(conn):
        day = current_day(conn)
        if day != expected_day:
            return None
        templates = approved_templates(conn)
        batch = plan_day(conn.execute(CANDIDATES).fetchall(), day) if templates else []
        for person in batch:
            step = person["last_step"] + 1
            template = templates[step]
            conn.execute(
                "INSERT INTO sends (email, step, day, subject, body) VALUES (?, ?, ?, ?, ?)",
                (person["email"], step, day,
                 render(template["subject"], person["first_name"], person["company"]),
                 render(template["body"], person["first_name"], person["company"])))
        set_setting(conn, "current_day", day + 1)
    return len(batch)
