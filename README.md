# Mini outbound tool

Import companies and contacts, score them, write a 3-email sequence, simulate sending day by day
and handle replies. Nothing real is ever sent.

## Run it

Needs Python 3.12.

```powershell
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Without a key the app runs in **sample mode**. To use the AI, copy
`.env.example` to `.env`, add `ANTHROPIC_API_KEY` and restart.

Tests: `pytest`. Start again from an empty database by deleting `data/outbound.db`.

## Use it

1. **Import:** companies, contacts, product facts, replies (try the files in `sample_data/`).
2. **Companies:** check the scores.
3. **Emails:** write the sequence, edit it, approve all three.
4. **Dashboard:** press *Run next day*.
5. **Replies:** edit and approve the drafts.

## Design decisions

- **One FastAPI app with server-rendered pages.** The interface is tables and forms.
- **Plain SQL on SQLite.** The rules that matter are visible in the schema and queries.
- **Rules are separate from the web layer:** `scoring.py`, `importer.py`, `scheduler.py`,
  `checks.py`, `replies.py`. All AI calls are in `ai.py`.
- **No double sends:** `sends` is unique on `(email, step)`. A day's sends and the day change are
  one transaction. The button submits the day it was showing, so a second click does nothing.
- **Suppressions are a separate table,** so importing again cannot unblock anyone.

## How claims are checked, and where it fails

Before approval, code blocks:

- prices, percentages and figures that are not in the product facts;
- capitalised names that are not in the facts, and imported company names;
- claim words (save, guarantee, customers, faster, free and so on) that the facts do not use.

With a key, a second AI call then lists unsupported claims. If that call fails, approval is blocked.

It can fail in these ways:

- A vague claim passes the rules ("teams love it").
- A customer name at the start of a sentence, or written in lower case, can pass.
- A figure or word that appears in the facts passes even if used to say something else.
- Numbers written as words ("ten") are not all caught.
- A true sentence worded differently from the facts can be blocked.
- In sample mode there is no AI review, so only the rules apply.

A person's approval is the last check.

## Untrusted reply text

The reply is sent to the model as a JSON value, apart from the instructions. The model has no
tools, must answer in a fixed JSON form and cannot send anything. Drafts pass the claim checks and
need approval. Clear unsubscribe wording blocks the address without asking the model.

## When the model fails

A failed label becomes "needs review" and pauses that person until someone picks a label. A failed
draft can be retried or written by hand. A failed generation keeps the existing emails.

## Assumptions

- **The assignment's data files were not available while building.** Column names are guesses with
  common variants accepted (see `ALIASES` in `importer.py`). `sample_data/` is our own test data.
- Days start at 1. All 3 emails must be approved before any are sent; days can still be run.
- The 120-word limit applies to the body, with the longest imported names filled in.
- An email address belongs to the first row that passes the email and company checks, even if that
  row is then rejected for its status.
- An unsubscribe from an unknown address is blocked too. Unknown senders get no draft.
- A reply uploaded after its day has passed is processed on the next run.

## Left out

Login, real email and calendar, mobile layouts, visual design, multiple campaigns, undoing a day,
CSRF protection and hosting. The page style (Pico.css) loads from a CDN.

## What I would do next

- Test the column names and rules against the real files.
- Build a small set of good and bad emails and replies to measure the AI checks and labels.
- Label replies in the background so a slow model does not hold up the day.
- Keep an audit log of approvals and label changes.

## AI tools used

Claude Code wrote the plan, code, tests, test data and this README. The app itself uses the Claude
API (`claude-opus-5-5` by default) to write emails, label replies, draft answers and review claims.
