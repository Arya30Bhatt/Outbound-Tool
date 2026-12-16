import pytest

from app.importer import CsvError, import_companies, import_contacts, normalise_domain

COMPANIES = (b"company_name,website,industry,employees,country,tools\n"
             b"Acme,https://www.Acme.com/about,Retail,100,India,Tally\n"
             b"Acme again,acme.com,Retail,100,India,Tally\n"
             b"No Site,,Retail,100,India,Tally\n")

CONTACTS = (b"first_name,email,company_website,status\n"
            b"A,,acme.com,\n"
            b"B,not-an-email,acme.com,\n"
            b"C,c@Gmail.com,nowhere.com,unsubscribed\n"
            b"D,d@nowhere.com,nowhere.com,bounced\n"
            b"E,e@acme.com,acme.com,\n"
            b"E2,E@ACME.com,acme.com,unsubscribed\n"
            b"F,f@acme.com,acme.com,Bounced\n"
            b"G,g@acme.com,WWW.ACME.COM/x,active\n")


def outcomes(conn, kind):
    query = "SELECT outcome, reason FROM import_results WHERE kind = ? ORDER BY row_no"
    return [tuple(row) for row in conn.execute(query, (kind,))]


@pytest.mark.parametrize("website", [
    "acme.com", "HTTP://ACME.COM", "https://www.acme.com/a/b", "www.Acme.com?q=1", " acme.com/ ",
])
def test_domain_is_normalised(website):
    assert normalise_domain(website) == "acme.com"


def test_company_rejections(conn):
    import_companies(conn, COMPANIES)
    assert outcomes(conn, "companies") == [
        ("accepted", ""),
        ("rejected", "duplicate website (first row kept)"),
        ("rejected", "no website"),
    ]


def test_contact_rejections_give_the_first_reason_that_applies(conn):
    import_companies(conn, COMPANIES)
    import_contacts(conn, CONTACTS)
    assert [reason for _, reason in outcomes(conn, "contacts")] == [
        "no email", "invalid email", "personal email", "company not in the accepted list",
        "", "duplicate email (first row kept)", "status is bounced", "",
    ]


def test_importing_twice_creates_no_duplicates(conn):
    for _ in range(2):
        import_companies(conn, COMPANIES)
        import_contacts(conn, CONTACTS)
    assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] == 2
    assert outcomes(conn, "companies")[0][0] == "already imported"


def test_blocked_address_cannot_be_imported(conn):
    import_companies(conn, COMPANIES)
    conn.execute("INSERT INTO suppressions VALUES ('e@acme.com', 'unsubscribed')")
    import_contacts(conn, CONTACTS)
    assert not conn.execute("SELECT 1 FROM contacts WHERE email = 'e@acme.com'").fetchone()


def test_missing_column_names_it(conn):
    with pytest.raises(CsvError, match="website"):
        import_companies(conn, b"company_name\nAcme\n")
