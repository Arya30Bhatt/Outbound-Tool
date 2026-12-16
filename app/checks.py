"""Rule checks an email must pass before approval."""
import re

from .scheduler import render

MAX_WORDS = 120
ALLOWED_PLACEHOLDERS = {"{{first_name}}", "{{company}}"}
PLACEHOLDER = re.compile(r"\{\{[^{}]*\}\}|\{[^{}]*\}|\[[^\[\]]*\]|<[^<>]*>")
NUMBER = re.compile(r"(?P<currency>[₹$€£]|\b(?:rs\.?|inr|usd)\s?)?\s?(?P<value>\d[\d,]*(?:\.\d+)?)"
                    r"\s?(?P<percent>%|percent\b)?", re.IGNORECASE)
# Words that usually signal a claim. Each is allowed only if the product facts use it too.
RISKY = re.compile(
    r"\b(guarantee\w*|sav(?:e|es|ed|ing|ings)|discount\w*|free|cheap\w*|pric\w+|cost\w*|"
    r"customers?|clients?|trusted|used by|leading|award\w*|roi|doubl\w+|tripl\w+|half|"
    r"increas\w+|reduc\w+|cut(?:s|ting)?|faster|boost\w*|lakhs?|crores?|hundreds?|thousands?)\b",
    re.IGNORECASE)
# Capitalised words that are not claims.
COMMON_NAMES = {"i", "i'm", "i'd", "i'll", "i've", "northlane", "hi", "hello", "monday", "tuesday",
                "wednesday", "thursday", "friday", "january", "february", "march", "april", "may",
                "june", "july", "august", "september", "october", "november", "december"}


def _numbers(text):
    found = {}
    for match in NUMBER.finditer(text):
        kind = "money" if match["currency"] else "percent" if match["percent"] else "number"
        found[(kind, match["value"].replace(",", ""))] = match[0].strip()
    return found


def _words(text):
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9'&]*", text)}


def claim_problems(text, facts, allowed_names=(), banned_names=()):
    """Numbers, names and claim words that the product facts do not back up."""
    problems = []
    text = PLACEHOLDER.sub(" ", text.replace("’", "'"))

    fact_numbers = _numbers(facts)
    fact_values = {value for _, value in fact_numbers}
    for (kind, value), shown in _numbers(text).items():
        # A plain number may match any figure in the facts; money and % must match exactly.
        supported = value in fact_values if kind == "number" else (kind, value) in fact_numbers
        if not supported:
            problems.append(f"Figure not in the product facts: {shown}")

    fact_words = _words(facts)
    allowed = fact_words | COMMON_NAMES | _words(" ".join(allowed_names))
    for name in banned_names:  # e.g. imported companies presented as references
        if len(name) > 2 and re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE):
            problems.append(f"Company name not in the product facts: {name}")

    # Capitalised words that do not start a line or sentence look like names.
    for match in re.finditer(r"(?<=[A-Za-z0-9,;:] )[A-Z][A-Za-z0-9'&]+", text):
        if match[0].lower() not in allowed:
            problems.append(f"Name not in the product facts: {match[0]}")

    for match in RISKY.finditer(text.replace("feel free", "")):
        if match[0].lower() not in facts.lower():
            problems.append(f"Unsupported claim word: {match[0]}")
    return list(dict.fromkeys(problems))


def placeholder_problems(text):
    problems = [f"Placeholder not allowed: {found}" for found in PLACEHOLDER.findall(text)
                if found not in ALLOWED_PLACEHOLDERS]
    if re.search(r"[{}]", PLACEHOLDER.sub("", text)):
        problems.append("Unmatched { or } in the text")
    return list(dict.fromkeys(problems))


def check_email(subject, body, facts, longest_first_name="", longest_company="", banned_names=()):
    problems = []
    if not subject.strip():
        problems.append("No subject")
    words = len(render(body, longest_first_name, longest_company).split())
    if words > MAX_WORDS:
        problems.append(f"Too long: {words} words, the limit is {MAX_WORDS}")
    text = f"{subject}\n{body}"
    problems += placeholder_problems(text)
    problems += claim_problems(text, facts, banned_names=banned_names)
    return problems
