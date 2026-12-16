"""Fit score: fixed rules, no AI."""
import re

TARGET_INDUSTRIES = {"retail", "d2c", "manufacturing"}
TARGET_TOOLS = re.compile(r"\b(tally\w*|sap|zoho\w*)\b", re.IGNORECASE)


def parse_employees(value):
    """Return the head count, or None if the text is not a single whole number."""
    text = (value or "").replace(",", "").strip()
    return int(text) if re.fullmatch(r"[0-9]+", text) else None


def employee_points(count):
    if count is None:
        return 0
    if 50 <= count <= 1000:
        return 25
    if 20 <= count <= 49 or 1001 <= count <= 5000:
        return 10
    return 0


def tier_for(score):
    if score >= 75:
        return "A"
    return "B" if score >= 55 else "C"


def score_company(industry, employees, country, tools):
    """Return (score, tier, breakdown). The breakdown is what the user sees."""
    checks = [
        ("Industry", industry, 40 if industry.strip().lower() in TARGET_INDUSTRIES else 0, 40),
        ("Employees", employees, employee_points(parse_employees(employees)), 25),
        ("Country", country, 20 if country.strip().lower() == "india" else 0, 20),
        ("Tools", tools, 15 if TARGET_TOOLS.search(tools) else 0, 15),
    ]
    breakdown = [
        {"check": name, "value": value.strip() or "unknown", "points": points, "max": top}
        for name, value, points, top in checks
    ]
    score = sum(item["points"] for item in breakdown)
    return score, tier_for(score), breakdown
