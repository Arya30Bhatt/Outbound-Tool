def add_company(conn, domain, name, score, tier):
    conn.execute("INSERT INTO companies (domain, name, score, tier, breakdown) VALUES (?, ?, ?, ?, '[]')",
                 (domain, name, score, tier))


def add_contact(conn, email, domain, first_name="Sam"):
    conn.execute("INSERT INTO contacts (email, first_name, domain) VALUES (?, ?, ?)",
                 (email, first_name, domain))


def approve_templates(conn):
    for step in (1, 2, 3):
        conn.execute("INSERT OR REPLACE INTO templates (step, subject, body, approved) VALUES (?, ?, ?, 1)",
                     (step, f"Email {step} for {{{{company}}}}", "Hi {{first_name}}"))
