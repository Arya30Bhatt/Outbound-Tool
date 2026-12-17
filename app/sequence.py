"""Generate, edit and approve the three emails."""
import json

from . import ai
from .checks import check_email
from .db import get_setting, transaction


def generate(conn, instruction=""):
    """Replace the sequence with a new one. On failure the old one stays."""
    facts = get_setting(conn, "facts")
    if not facts:
        raise ai.AIError("Upload product_facts.md first.")
    emails = ai.generate_sequence(facts, instruction) if instruction.strip() else ai.generate_sequence(facts)
    with transaction(conn):
        conn.execute("DELETE FROM templates")
        for step, email in enumerate(emails, start=1):
            conn.execute("INSERT INTO templates (step, subject, body) VALUES (?, ?, ?)",
                         (step, email.subject, email.body))


def problems_for(conn, subject, body):
    longest = lambda query: max((row[0] or "" for row in conn.execute(query)), key=len, default="")
    return check_email(
        subject, body, get_setting(conn, "facts"),
        longest_first_name=longest("SELECT first_name FROM contacts"),
        longest_company=longest("SELECT name FROM companies"),
        banned_names=[row["name"] for row in conn.execute("SELECT name FROM companies")])


def save(conn, step, subject, body, approve):
    """Save an edit. Any edit removes approval until it passes the checks again."""
    body = body.replace("\r\n", "\n")
    problems = []
    if approve:
        if not get_setting(conn, "facts"):
            problems = ["Upload product_facts.md first"]
        else:
            problems = problems_for(conn, subject, body)
        if not problems:  # only spend an AI call when the rules pass
            try:
                claims = ai.review_claims(f"{subject}\n\n{body}", get_setting(conn, "facts"))
                problems = [f"AI review: unsupported claim: {claim}" for claim in claims]
            except ai.AIError as error:
                problems = [f"AI review could not run, so this is not approved. {error}"]
    conn.execute(
        "UPDATE templates SET subject = ?, body = ?, approved = ?, problems = ? WHERE step = ?",
        (subject, body, int(approve and not problems), json.dumps(problems), step))
    return problems


def ai_edit(conn, step, subject, body, instruction):
    """Edit one email using AI, clear approval, and run validation checks."""
    facts = get_setting(conn, "facts")
    if not facts:
        raise ai.AIError("Upload product_facts.md first.")
    if not instruction or not instruction.strip():
        raise ai.AIError("Enter an instruction for the AI edit.")
    edited = ai.edit_email(subject, body, instruction.strip(), facts)
    new_body = edited.body.replace("\r\n", "\n")
    problems = problems_for(conn, edited.subject, new_body)
    conn.execute(
        "UPDATE templates SET subject = ?, body = ?, approved = 0, problems = ? WHERE step = ?",
        (edited.subject, new_body, json.dumps(problems), step))
    return problems
