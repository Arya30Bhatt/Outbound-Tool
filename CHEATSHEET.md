# Command cheatsheet

Run every command from the project root (the folder with `requirements.txt`), not from `app`.

Windows commands are for PowerShell. macOS commands are for Terminal (zsh).

## Every day

**Windows**

```powershell
cd d:\Outbound_tool
.venv\Scripts\activate
uvicorn app.main:app --reload
```

**macOS**

```bash
cd path/to/Outbound_tool
source .venv/bin/activate
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Stop the server with `Ctrl+C`.

## First-time setup

Needs Python 3.12.

**Windows**

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**macOS**

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

A `.venv` copied from Windows does not work on a Mac. Delete it and create a new one.

## Tests (same on both)

With the environment activated:

```bash
pytest                              # all tests
pytest -v                           # show each test name
pytest tests/test_scheduler.py      # one file
pytest -k duplicate                 # tests with "duplicate" in the name
```

## Start again from an empty database

Stop the server first.

| Windows | macOS |
|---|---|
| `Remove-Item data\outbound.db` | `rm data/outbound.db` |

## Use the real AI

Create `.env`, then put your key after `ANTHROPIC_API_KEY=` in it.

| Windows | macOS |
|---|---|
| `Copy-Item .env.example .env` | `cp .env.example .env` |

Restart the server. The "Sample mode" banner should disappear. API calls are billed, and `.env` is not committed.

To force sample mode for one terminal session:

**Windows**

```powershell
$env:OUTBOUND_SAMPLE_MODE = "1"
uvicorn app.main:app --reload
# undo: Remove-Item Env:OUTBOUND_SAMPLE_MODE
```

**macOS**

```bash
OUTBOUND_SAMPLE_MODE=1 uvicorn app.main:app --reload
```

## Git (same on both)

```bash
git status
git log --oneline
git add -A
git commit -m "Describe the change"
```

First push, after creating an empty repository on GitHub:

```bash
git remote add origin https://github.com/YOUR-NAME/YOUR-REPO.git
git push -u origin main
```

## Demo order for the recording

1. Delete the database and start the server.
2. **Import:** companies, contacts, product facts, replies (from `sample_data` or the real files).
3. **Companies:** show the scores.
4. **Emails:** write the sequence, then approve all three.
5. **Dashboard:** press **Run next day** nine times.
6. **Replies:** approve one draft.

## If something goes wrong

| Problem | Fix |
|---|---|
| `No module named 'app'` | You are inside the `app` folder. Go up one level with `cd ..` |
| Windows: "Running scripts is disabled" on activate | `Set-ExecutionPolicy -Scope Process RemoteSigned`, then activate again |
| `uvicorn` or `pytest` is not found | Activate first. Or use `.venv\Scripts\python -m uvicorn app.main:app --reload` (Windows), `.venv/bin/python -m uvicorn app.main:app --reload` (macOS) |
| Port 8000 is already in use | `uvicorn app.main:app --reload --port 8001` |
| All contacts rejected with "company not in the accepted list" | Upload companies first, then upload contacts again |
| **Run next day** is greyed out | Finish the "Get ready to send" list on the Dashboard |
| A day sends no emails | Nobody may be due that day |
