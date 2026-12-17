"""Web routes. The rules themselves live in the other modules."""
import json
import threading
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import ai, importer, replies, sequence
from .db import connect, current_day, get_setting, set_setting, transaction
from .scheduler import approved_templates, send_day
from .scheduler import render as fill

load_dotenv()

app = FastAPI(title="Mini outbound tool")
pages = Jinja2Templates(directory=Path(__file__).parent / "templates")
day_lock = threading.Lock()  # one day run at a time

LABEL_NAMES = {
    "interested": "Interested", "question": "Question", "not_now": "Not now",
    "unsubscribe": "Unsubscribe", "out_of_office": "Out of office", "needs_review": "Needs review",
}


def database():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def render(request, conn, template, **context):
    status = ai.ai_status()
    context |= {"day": current_day(conn), "sample_mode": status["sample_mode"],
                "ai_status": status, "label_names": LABEL_NAMES,
                "message": request.query_params.get("message"),
                "error": request.query_params.get("error")}
    return pages.TemplateResponse(request, template, context)


def back(url, message="", error=""):
    """Redirect after a form post, so a page refresh does not repeat it."""
    query = urlencode({k: v for k, v in {"message": message, "error": error}.items() if v})
    return RedirectResponse(f"{url}?{query}" if query else url, status_code=303)


def rows(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


@app.get("/")
def dashboard(request: Request, conn=Depends(database)):
    tiers = {tier: 0 for tier in "ABC"}
    tiers |= dict(rows(conn, "SELECT tier, COUNT(*) FROM companies GROUP BY tier"))
    people = conn.execute("""
        SELECT COALESCE(SUM(co.tier IN ('A','B') AND c.state = 'active'
                            AND c.email NOT IN (SELECT email FROM suppressions)), 0) AS eligible,
               COALESCE(SUM(co.tier = 'C'), 0) AS held,
               COALESCE(SUM(c.state = 'stopped'), 0) AS stopped,
               COALESCE(SUM(c.state = 'paused'), 0) AS paused
        FROM contacts c JOIN companies co USING (domain)""").fetchone()
    per_day = dict(rows(conn, "SELECT day, COUNT(*) FROM sends GROUP BY day"))
    labels = dict(rows(conn, "SELECT label, COUNT(*) FROM replies WHERE label IS NOT NULL GROUP BY label"))
    drafts = conn.execute("SELECT COUNT(*) FROM replies WHERE draft_status = 'pending'").fetchone()[0]
    count = lambda sql: conn.execute(sql).fetchone()[0]
    steps = [  # what must be in place before a day can send anything
        ("Import companies", "/import", count("SELECT COUNT(*) FROM companies") > 0),
        ("Import contacts", "/import", count("SELECT COUNT(*) FROM contacts") > 0),
        ("Upload product facts", "/import", bool(get_setting(conn, "facts"))),
        ("Write and approve the 3 emails", "/sequence", approved_templates(conn) is not None),
    ]
    return render(request, conn, "dashboard.html", tiers=tiers, people=people, labels=labels,
                  steps=steps, ready=all(done for _, _, done in steps),
                  total_sent=sum(per_day.values()),
                  sent=[(d, per_day.get(d, 0)) for d in range(1, current_day(conn))],
                  drafts=drafts)


@app.post("/run-day")
def run_day(expected_day: int = Form(), conn=Depends(database)):
    with day_lock:
        if expected_day != current_day(conn):
            return back("/", error=f"Day {expected_day} has already been run.")
        handled = replies.process_replies(conn, expected_day)
        sent = send_day(conn, expected_day)
    if sent is None:
        return back("/", error=f"Day {expected_day} has already been run.")
    return back("/", message=f"Day {expected_day} done: {handled} replies processed, {sent} emails sent.")


@app.get("/import")
def import_page(request: Request, conn=Depends(database)):
    results = {}
    for kind in ("companies", "contacts", "replies"):
        found = rows(conn, "SELECT * FROM import_results WHERE kind = ? ORDER BY row_no", kind)
        if found:
            results[kind] = {
                "accepted": sum(r["outcome"] == "accepted" for r in found),
                "already": sum(r["outcome"] == "already imported" for r in found),
                "rejected": [r for r in found if r["outcome"] == "rejected"],
            }
    return render(request, conn, "import.html", results=results, facts=get_setting(conn, "facts"))


@app.post("/import/{kind}")
def import_file(kind: str, file: UploadFile = File(), conn=Depends(database)):
    importers = {"companies": importer.import_companies, "contacts": importer.import_contacts,
                 "replies": importer.import_replies}
    data = file.file.read()
    if kind == "facts":
        text = importer.decode(data).strip()
        if not text:
            return back("/import", error="The product facts file is empty.")
        with transaction(conn):
            if text != get_setting(conn, "facts"):
                set_setting(conn, "facts", text)
                conn.execute("UPDATE templates SET approved = 0")  # must be checked again
        return back("/import", message="Product facts saved.")
    if kind not in importers:
        raise HTTPException(404)
    try:
        importers[kind](conn, data)
    except importer.CsvError as problem:
        return back("/import", error=f"{file.filename}: {problem}")
    return back("/import", message=f"{file.filename} imported.")


@app.get("/companies")
def companies(request: Request, conn=Depends(database)):
    found = rows(conn, """
        SELECT co.*, COUNT(c.email) AS people FROM companies co LEFT JOIN contacts c USING (domain)
        GROUP BY co.domain ORDER BY co.score DESC, co.name COLLATE NOCASE""")
    return render(request, conn, "companies.html",
                  companies=[dict(c) | {"breakdown": json.loads(c["breakdown"])} for c in found])


@app.get("/sequence")
def sequence_page(request: Request, conn=Depends(database)):
    emails = [dict(t) | {"problems": json.loads(t["problems"])}
              for t in rows(conn, "SELECT * FROM templates ORDER BY step")]
    person = conn.execute(
        "SELECT c.first_name, co.name AS company FROM contacts c JOIN companies co USING (domain) "
        "WHERE co.tier IN ('A','B') ORDER BY co.score DESC, co.name, c.email LIMIT 1").fetchone()
    first_name, company = (person["first_name"], person["company"]) if person else ("", "")
    for email in emails:
        email["preview_subject"] = fill(email["subject"], first_name, company)
        email["preview_body"] = fill(email["body"], first_name, company)
    return render(request, conn, "sequence.html", emails=emails, facts=get_setting(conn, "facts"),
                  preview_for=f"{first_name} at {company}" if person else "a sample person",
                  preview_first_name=first_name or "there",
                  preview_company=company or "your company")


@app.post("/sequence/generate")
def generate(instruction: str = Form(""), conn=Depends(database)):
    try:
        sequence.generate(conn, instruction=instruction)
    except ai.AIError as problem:
        return back("/sequence", error=str(problem))
    return back("/sequence", message="New emails written. Review and approve each one.")


@app.post("/sequence/{step}/ai-edit")
def ai_edit_email(step: int, instruction: str = Form(""), subject: str = Form(""), body: str = Form(""),
                  conn=Depends(database)):
    if not conn.execute("SELECT 1 FROM templates WHERE step = ?", (step,)).fetchone():
        raise HTTPException(404)
    try:
        problems = sequence.ai_edit(conn, step, subject, body, instruction)
    except ai.AIError as problem:
        return back("/sequence", error=str(problem))
    if problems:
        return back("/sequence", error=f"Email {step} updated by AI, but has issues to fix before approval.")
    return back("/sequence", message=f"Email {step} updated with AI. Review and approve it.")


@app.post("/sequence/{step}")
def save_email(step: int, subject: str = Form(""), body: str = Form(""), action: str = Form(),
               conn=Depends(database)):
    problems = sequence.save(conn, step, subject, body, approve=action == "approve")
    if problems:
        return back("/sequence", error=f"Email {step} is not approved. See the reasons below it.")
    done = "approved" if action == "approve" else "saved. Approve it before it can be sent"
    return back("/sequence", message=f"Email {step} {done}.")


@app.get("/sent")
def sent(request: Request, conn=Depends(database)):
    return render(request, conn, "sent.html",
                  emails=rows(conn, "SELECT * FROM sends ORDER BY day DESC, rowid"))


@app.get("/replies")
def replies_page(request: Request, conn=Depends(database)):
    found = rows(conn, """
        SELECT r.*, c.email IS NOT NULL AS known FROM replies r LEFT JOIN contacts c USING (email)
        WHERE r.label IS NOT NULL ORDER BY r.day DESC, r.id DESC""")
    waiting = conn.execute("SELECT COUNT(*) FROM replies WHERE label IS NULL").fetchone()[0]
    return render(request, conn, "replies.html", waiting=waiting,
                  known=[r for r in found if r["known"]], unknown=[r for r in found if not r["known"]])


@app.post("/replies/{reply_id}/draft")
def save_draft(reply_id: int, draft: str = Form(""), action: str = Form(), conn=Depends(database)):
    if not conn.execute("SELECT 1 FROM replies WHERE id = ?", (reply_id,)).fetchone():
        raise HTTPException(404)
    problems = replies.save_draft(conn, reply_id, draft, approve=action == "approve")
    if problems:
        return back("/replies", error="Not approved: " + "; ".join(problems))
    return back("/replies", message="Draft approved." if action == "approve" else "Draft saved.")


@app.post("/replies/{reply_id}/retry")
def retry_draft(reply_id: int, conn=Depends(database)):
    if conn.execute("SELECT 1 FROM replies WHERE id = ?", (reply_id,)).fetchone():
        replies.make_draft(conn, reply_id)
    return back("/replies")


@app.post("/replies/{reply_id}/label")
def pick_label(reply_id: int, label: str = Form(), conn=Depends(database)):
    reply = conn.execute("SELECT label FROM replies WHERE id = ?", (reply_id,)).fetchone()
    if not reply or reply["label"] != "needs_review" or label not in ai.LABELS:
        raise HTTPException(400, "That reply cannot be relabelled.")
    replies.apply_label(conn, reply_id, label)
    replies.make_draft(conn, reply_id)
    return back("/replies", message="Label saved.")
