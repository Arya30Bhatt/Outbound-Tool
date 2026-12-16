import pytest

from app.scoring import employee_points, parse_employees, score_company, tier_for


@pytest.mark.parametrize("count, points", [
    (19, 0), (20, 10), (49, 10), (50, 25), (1000, 25), (1001, 10), (5000, 10), (5001, 0), (None, 0),
])
def test_employee_boundaries(count, points):
    assert employee_points(count) == points


@pytest.mark.parametrize("score, tier", [(100, "A"), (75, "A"), (74, "B"), (55, "B"), (54, "C"), (0, "C")])
def test_tier_boundaries(score, tier):
    assert tier_for(score) == tier


def test_full_marks_ignore_capitals():
    score, tier, _ = score_company("d2c", "1,000", "INDIA", "Slack; Zoho CRM")
    assert (score, tier) == (100, "A")


def test_blank_fields_score_zero_and_show_unknown():
    score, tier, breakdown = score_company("", "", "", "")
    assert (score, tier) == (0, "C")
    assert [item["value"] for item in breakdown] == ["unknown"] * 4


def test_similar_words_do_not_count():
    assert score_company("Software", "about 100", "Indonesia", "Sapient")[0] == 0
    assert parse_employees("200-500") is None
