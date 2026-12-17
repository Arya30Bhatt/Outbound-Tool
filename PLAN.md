# Mini outbound tool: build plan

A single Python web app that imports companies and contacts, scores them, writes a 3-email sequence with AI, simulates sending day by day and handles replies. No login and no real email.

## 1. Tech stack

| Part | Choice |
|---|---|
| Language | Python 3.12 |
| Web framework | FastAPI, served by Uvicorn |
| Pages | Jinja2 templates with Pico.css (loaded from a CDN) |
| Database | SQLite through the built-in `sqlite3`, plain SQL |
| CSV parsing | Built-in `csv` |
| AI | Claude API, or saved sample output when there is no key |
| Validation | Pydantic |
| Tests | pytest |

## 2. Files the user uploads

All four files are uploaded on the **Import** page. We do not have them yet, so **every column name below is an assumption** to check against the real files.

| File | Assumed columns |
|---|---|
| `companies.csv` | `company_name`, `website`, `industry`, `employees`, `country`, `tools` |
| `contacts.csv` | `first_name`, `last_name`, `email`, `company_website`, `status` |
| `replies.csv` | `day`, `email`, `reply_text` |
| `product_facts.md` | Free text, one fact per line or bullet |

- Common variants of a column name are accepted (for example `name` for `company_name`).
- A missing required column stops the import and names the column.
- For testing we write our own small made-up versions in `sample_data/`, clearly labelled as ours.

## 3. Screens

| Page | What the user does there |
|---|---|
| Dashboard | See the current day, companies by tier, people eligible and held, emails sent per day, replies by label and drafts waiting. Press **Run next day**. |
| Import | Upload the files. See accepted counts and every rejected row with its reason. |
| Companies | See each score, its tier and the points from each check. |
| Sequence | Generate 3 emails, edit them, approve them. Blocked emails show why. |
| Sent | See the final text of every sent email, by day. |
| Replies | See labels, edit and approve drafts, see unknown addresses separately. |

Normal use: upload, check scores, generate, approve, then run days 1 to 9 and approve reply drafts.

## 4. Business rules

### Import

- A website is reduced to its domain: lower case, without `http(s)://`, `www.` or anything after the domain.
- Company rows with no website are rejected. For a repeated website, the first row is kept.
- Contact rows are checked in this order, and the first failure is the reason:
  1. No email
  2. Invalid email
  3. Personal email (gmail.com, yahoo.com, outlook.com, hotmail.com)
  4. Company not in the accepted list
  5. Duplicate email (ignoring capitals)
  6. Status is unsubscribed or bounced
- Importing a file again adds nothing twice. Rows already stored are reported as "already imported".

### Fit score

| Check | Points |
|---|---|
| Industry | 40 if Retail, D2C or Manufacturing |
| Employees | 25 if 50–1,000; 10 if 20–49 or 1,001–5,000; otherwise 0 |
| Country | 20 if India |
| Tools | 15 if the list includes Tally, SAP or Zoho |

Tier A is 75 or more, B is 55–74, C is below 55. A blank field scores 0 and shows as "unknown". People at tier C companies are held.

### Daily run

Pressing **Run next day** does this for the current day:

1. Process that day's replies.
2. Pick due follow-ups: 3 or more days since that person's previous email. Oldest last email goes first.
3. Fill the remaining room with first emails.
4. Stop at 10 emails in total. The rest wait.
5. Save the final text of each email and move to the next day.

First emails, and ties between follow-ups, are ordered by score (high to low), company name (A–Z), then email (A–Z).

A person is emailed only if their company is tier A or B, they are not blocked, their sequence has not been stopped, and all 3 emails are approved.

### No double sends

- The database allows one row per email address and email number.
- All of a day's sends and the day change are saved in one transaction. A crash saves none of them.
- The button sends the day number it was showing. A double-click or page refresh cannot run a second day.

### Replies

| Label | Sequence | Draft answer |
|---|---|---|
| interested, question, not now | Stops | Yes |
| unsubscribe | Stops, and the address is blocked for good | No |
| out of office | Continues | No |

- Blocked addresses are stored in their own table, so importing again cannot bring them back.
- Replies from unknown addresses are listed separately.
- Each reply is processed once, even if the run is repeated.

## 5. AI use and safety

The AI does three things: writes the sequence, labels replies and drafts answers. It never scores companies or decides who gets an email.

### Checks before an email can be approved

| Blocked when | How the code checks |
|---|---|
| No subject | Empty after trimming |
| Over 120 words | Body word count, with names filled in using the longest ones |
| Other placeholders | Any bracketed token except `{{first_name}}` and `{{company}}` |
| Unsupported numbers | Prices, percentages and figures must appear in the product facts |
| Unsupported names | Capitalised names must appear in the facts or an allowed list |
| Risky claims | Words such as "guarantee", "save", "customers" or "trusted by" must be backed by the facts |
| Anything else | With an AI key, a second model call lists unsupported claims |

**Where this can fail:** a vague claim with no number or name ("teams love it") can pass the code checks. The AI check can miss things too. The rules can also block a true sentence worded differently from the facts. A person's approval is the last check. Editing an approved email removes its approval.

### Reply text is untrusted

- It is passed to the model as data, separate from the instructions.
- The label must be one of the five allowed values.
- The model has no tools and cannot send or change anything.
- Drafts go through the same claim checks, and a person approves each one.
- Clear wording such as "unsubscribe" or "remove me" blocks the address even if the model says otherwise.

### When the model fails

- A failed or badly formed label becomes "needs review". That person's emails pause, and a user picks the label.
- A failed draft is left empty with the error shown, for the user to write or retry.
- A failed sequence shows the error and keeps the existing emails.
- One failure never stops the rest of the day.

### Running without a key

Sample mode is used automatically. The sequence is a saved template with no factual claims, labels come from keyword rules, and drafts quote matching lines from the product facts. If nothing matches, the draft says the facts do not cover the question. A banner shows that sample mode is on.

## 6. Data and code layout

| Table | Holds |
|---|---|
| `companies` | Domain (unique), fields, score, score breakdown, tier |
| `contacts` | Email (unique), name, company, stopped or paused state |
| `suppressions` | Blocked addresses |
| `import_results` | Accepted and rejected rows with reasons |
| `templates` | The 3 emails and their approval state |
| `sends` | Email, step (unique together), day, final text |
| `replies` | Day, sender, text, label, draft, draft approval |
| `settings` | Current day, product facts |

```
app/
  main.py          web routes
  db.py            tables and connection
  importer.py      CSV reading and rejection rules
  scoring.py       fit score
  scheduler.py     daily run
  checks.py        email and claim checks
  sequence.py      generate, edit, approve
  replies.py       reply processing
  ai.py            Claude calls and sample mode
  templates/       HTML pages
tests/
sample_data/
README.md
```

## 7. Tests and build order

| Tests | Cover |
|---|---|
| Score | Each rule, boundary values (20, 49, 50, 1,000, 1,001, 5,000, 5,001), blanks |
| Import | Rejection order, domain cleanup, importing twice, blocked stays blocked |
| Sending | 10-a-day limit, 3-day gap, order and ties, approval required, tier C held |
| No duplicates | Repeated day, crash halfway, double-click |
| AI safety | Each blocking check, injection text in a reply, model failure |

Build order, with a commit after each step:

1. Setup and database
2. Import and fit score
3. Daily sending and no-duplicate rule
4. Sequence, checks and approval
5. Replies and drafts
6. Dashboard, README and a full run of days 1 to 9

The virtual environment (`.venv`) and `requirements.txt` are already in place.

## 8. Left out

Login, real email or calendar connections, mobile layouts, visual design, multiple campaigns and hosting.

## 9. Assumptions to confirm

- Column names match section 2.
- Days start at 1, and the first press processes day 1.
- All 3 emails must be approved before any are sent.
- A blank first name becomes "there".
- An email address belongs to the first row that passes checks 1–4, even if that row is then rejected for its status.
- A reply uploaded after its day has passed is processed on the next run.

The screen recording is yours to make.
