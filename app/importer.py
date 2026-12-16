"""CSV import and the rejection rules."""
import csv
import io
import json
import re

from .db import transaction
from .scoring import score_company

PERSONAL_DOMAINS = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com"}
EMAIL_PATTERN = re.compile(r"[^@\s.]+(\.[^@\s.]+)*@[^@\s.]+(\.[^@\s.]+)+")

# Accepted column names. The first one in each list is the name we use.
ALIASES = {
    "company_name": ["company_name", "name", "company"],
    "website": ["website", "company_website", "domain", "company_domain", "url"],
    "industry": ["industry"],
    "employees": ["employees", "employee_count", "no_of_employees", "size"],
    "country": ["country"],
    "tools": ["tools", "tech_stack", "software"],
    "first_name": ["first_name", "firstname"],
    "last_name": ["last_name", "lastname"],
    "full_name": ["full_name", "name"],
    "email": ["email", "email_address", "from_email", "from"],
    "company_website": ["company_website", "website", "company_domain", "domain", "company"],
    "status": ["status"],
    "day": ["day"],
    "text": ["reply_text", "text", "reply", "body", "message"],
}


class CsvError(ValueError):
    """The whole file cannot be used."""


def decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_rows(data, fields, required):
    """Return [(line_number, {field: value})] using our own field names."""
    try:
        reader = csv.DictReader(io.StringIO(decode(data)))
        headers = {(h or "").strip().lower().replace(" ", "_"): h for h in reader.fieldnames or []}
        columns = {}
        for field in fields:
            columns[field] = next((headers[a] for a in ALIASES[field] if a in headers), None)
        missing = [f for f in required if columns[f] is None]
        if missing:
            raise CsvError(f"Missing column(s): {', '.join(missing)}. Found: {', '.join(headers) or 'none'}.")
        rows = []
        for record in reader:
            row = {f: (record.get(c) or "").strip() if c else "" for f, c in columns.items()}
            rows.append((reader.line_num, row))
        return rows
    except csv.Error as error:
        raise CsvError(f"This is not a readable CSV file: {error}") from error


def normalise_domain(website):
    """'HTTPS://www.Acme.com/about?x=1' -> 'acme.com'."""
    text = (website or "").strip().lower()
    text = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text)
    text = re.split(r"[/?#]", text)[0].split("@")[-1].split(":")[0]
    return text.removeprefix("www.").strip(". ")


def _save_results(conn, kind, results):
    conn.execute("DELETE FROM import_results WHERE kind = ?", (kind,))
    conn.executemany(
        "INSERT INTO import_results VALUES (?, ?, ?, ?, ?)",
        [(kind, *result) for result in results],
    )


def import_companies(conn, data):
    fields = ["company_name", "website", "industry", "employees", "country", "tools"]
    rows = read_rows(data, fields, ["website"])
    results, seen = [], set()
    with transaction(conn):
        for line, row in rows:
            domain = normalise_domain(row["website"])
            label = row["company_name"] or row["website"]
            if not domain:
                results.append((line, "rejected", label, "no website"))
            elif domain in seen:
                results.append((line, "rejected", label, "duplicate website (first row kept)"))
            elif conn.execute("SELECT 1 FROM companies WHERE domain = ?", (domain,)).fetchone():
                results.append((line, "already imported", label, ""))
            else:
                score, tier, breakdown = score_company(
                    row["industry"], row["employees"], row["country"], row["tools"])
                conn.execute(
                    "INSERT INTO companies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (domain, row["company_name"] or domain, row["industry"], row["employees"],
                     row["country"], row["tools"], score, tier, json.dumps(breakdown)))
                results.append((line, "accepted", label, ""))
            seen.add(domain)
        _save_results(conn, "companies", results)


def import_contacts(conn, data):
    fields = ["first_name", "last_name", "full_name", "email", "company_website", "status"]
    rows = read_rows(data, fields, ["email", "company_website"])
    results, seen = [], set()
    with transaction(conn):
        domains, names = set(), {}
        for company in conn.execute("SELECT domain, name FROM companies"):
            domains.add(company["domain"])
            names[company["name"].strip().lower()] = company["domain"]

        for line, row in rows:
            email = row["email"].lower()
            domain = normalise_domain(row["company_website"])
            if domain not in domains:  # the file may give a company name instead
                domain = names.get(row["company_website"].lower())
            status = row["status"].lower()
            outcome, reason = "rejected", ""

            # The order of these checks is part of the specification.
            if not email:
                reason = "no email"
            elif not EMAIL_PATTERN.fullmatch(email):
                reason = "invalid email"
            elif email.split("@")[1] in PERSONAL_DOMAINS:
                reason = "personal email"
            elif domain is None:
                reason = "company not in the accepted list"
            elif email in seen:
                reason = "duplicate email (first row kept)"
            elif status in ("unsubscribed", "bounced"):
                reason = f"status is {status}"
                conn.execute("INSERT OR IGNORE INTO suppressions VALUES (?, ?)", (email, status))
                seen.add(email)
            elif conn.execute("SELECT 1 FROM contacts WHERE email = ?", (email,)).fetchone():
                outcome = "already imported"
                seen.add(email)
            elif blocked := conn.execute(
                    "SELECT reason FROM suppressions WHERE email = ?", (email,)).fetchone():
                reason = f"status is {blocked['reason']} (blocked earlier)"
                seen.add(email)
            else:
                first, _, last = row["full_name"].partition(" ")
                conn.execute(
                    "INSERT INTO contacts (email, first_name, last_name, domain) VALUES (?, ?, ?, ?)",
                    (email, row["first_name"] or first, row["last_name"] or last, domain))
                outcome = "accepted"
                seen.add(email)
            results.append((line, outcome, email or row["first_name"] or row["full_name"], reason))
        _save_results(conn, "contacts", results)


def import_replies(conn, data):
    rows = read_rows(data, ["day", "email", "text"], ["day", "email", "text"])
    results = []
    with transaction(conn):
        for line, row in rows:
            email = row["email"].lower()
            if not re.fullmatch(r"[0-9]+", row["day"]) or int(row["day"]) < 1:
                results.append((line, "rejected", email, "day must be a whole number from 1"))
            elif not email:
                results.append((line, "rejected", email, "no email"))
            else:
                added = conn.execute(
                    "INSERT OR IGNORE INTO replies (day, email, text) VALUES (?, ?, ?)",
                    (int(row["day"]), email, row["text"])).rowcount
                results.append((line, "accepted" if added else "already imported", email, ""))
        _save_results(conn, "replies", results)
