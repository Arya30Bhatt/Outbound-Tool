"""Label replies, stop sequences, draft answers.

AI calls happen outside database transactions. Each reply is saved on its own, so a crash
leaves the rest unlabelled and they are picked up on the next run.
"""
import re

from . import ai
from .checks import claim_problems, placeholder_problems
from .db import get_setting, transaction

DRAFT_LABELS = ("interested", "question", "not_now")
STOPPING_LABELS = (*DRAFT_LABELS, "unsubscribe")
# Clear wording blocks the address whatever the model says.
UNSUBSCRIBE = re.compile(
    r"\bunsubscribe\b|\bremove me\b|\bopt[- ]?out\b|\btake me off\b|"
    r"\bstop (emailing|contacting|mailing) (me|us)\b", re.IGNORECASE)


def _contact(conn, email):
    return conn.execute(
        "SELECT c.*, co.name AS company FROM contacts c JOIN companies co USING (domain) "
        "WHERE c.email = ?", (email,)).fetchone()


def _update_contact_state(conn, email):
    """Work out from all their replies whether this person may still be emailed."""
    labels = {row["label"] for row in
              conn.execute("SELECT label FROM replies WHERE email = ?", (email,))}
    if labels & set(STOPPING_LABELS):
        state = "stopped"
    elif "needs_review" in labels:
        state = "paused"
    else:
        state = "active"
    conn.execute("UPDATE contacts SET state = ? WHERE email = ?", (state, email))


def apply_label(conn, reply_id, label, error=None):
    with transaction(conn):
        email = conn.execute("SELECT email FROM replies WHERE id = ?", (reply_id,)).fetchone()["email"]
        conn.execute("UPDATE replies SET label = ?, error = ? WHERE id = ?", (label, error, reply_id))
        if label == "unsubscribe":
            conn.execute("INSERT OR IGNORE INTO suppressions VALUES (?, 'unsubscribed')", (email,))
        _update_contact_state(conn, email)


def make_draft(conn, reply_id):
    reply = conn.execute("SELECT * FROM replies WHERE id = ?", (reply_id,)).fetchone()
    contact = _contact(conn, reply["email"])
    if contact is None or reply["label"] not in DRAFT_LABELS or reply["draft_status"] == "approved":
        return
    facts = get_setting(conn, "facts")
    draft, error = "", None
    try:
        if not facts:
            raise ai.AIError("Upload product_facts.md first.")
        draft = ai.draft_reply(reply["text"], reply["label"], facts, contact["first_name"])
    except ai.AIError as failure:
        error = f"No draft was written: {failure}"
    conn.execute("UPDATE replies SET draft = ?, draft_status = 'pending', error = ? WHERE id = ?",
                 (draft, error, reply_id))


def process_replies(conn, day):
    """Handle every unprocessed reply dated today or earlier."""
    waiting = conn.execute(
        "SELECT id, text FROM replies WHERE label IS NULL AND day <= ? ORDER BY day, id",
        (day,)).fetchall()
    for reply in waiting:
        label, error = "needs_review", None
        try:
            label = "unsubscribe" if UNSUBSCRIBE.search(reply["text"]) else ai.label_reply(reply["text"])
            if label not in ai.LABELS:
                label, error = "needs_review", "The AI returned an unknown label."
        except Exception as failure:  # one bad reply must never stop the day
            error = str(failure) or "Labelling failed."
        apply_label(conn, reply["id"], label, error)
        make_draft(conn, reply["id"])
    return len(waiting)


def draft_problems(conn, reply_id, draft):
    """The same claim rules as the sequence emails."""
    reply = conn.execute("SELECT email FROM replies WHERE id = ?", (reply_id,)).fetchone()
    contact = _contact(conn, reply["email"])
    facts = get_setting(conn, "facts")
    if not draft.strip():
        return ["The draft is empty"]
    names = [contact["first_name"] or "", contact["company"]] if contact else []
    problems = placeholder_problems(draft) + claim_problems(draft, facts, allowed_names=names)
    if not problems:
        try:
            problems = [f"AI review: unsupported claim: {claim}"
                        for claim in ai.review_claims(draft, facts)]
        except ai.AIError as error:
            problems = [f"AI review could not run, so this is not approved. {error}"]
    return problems


def save_draft(conn, reply_id, draft, approve):
    draft = draft.replace("\r\n", "\n")
    problems = draft_problems(conn, reply_id, draft) if approve else []
    status = "approved" if approve and not problems else "pending"
    conn.execute("UPDATE replies SET draft = ?, draft_status = ?, error = NULL WHERE id = ?",
                 (draft, status, reply_id))
    return problems
