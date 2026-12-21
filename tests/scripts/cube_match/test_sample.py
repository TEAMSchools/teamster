import random

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, sample

REGIONS = ["Newark", "Camden", "Miami", "Paterson"]


def _sheet(name, captions):
    filters = [
        dashfile.FilterMap(c, c.lower().replace(" ", "_"), f"v.{c.lower()}", None)
        for c in captions
    ]
    filters.append(dashfile.FilterMap("Has IEP", "iep_status", None, None))
    return dashfile.Sheet(name=name, filters=filters)


SHEETS = [
    _sheet("BAN 1", ["Region", "Grade Level"]),
    _sheet("Bars", ["Region", "School"]),
    _sheet("Trend", ["Grade Level", "School"]),
]
DOMAINS = {
    "BAN 1": {"Region": REGIONS, "Grade Level": ["3", "4", "5"]},
    "Bars": {"Region": REGIONS, "School": [f"S{i}" for i in range(20)]},
    "Trend": {"Grade Level": ["3", "4", "5"], "School": ["A", "B"]},
}


def test_draws_are_uniform_over_every_combination():
    # 540 combinations, 400 of them on Bars: a uniform draw of 60 puts about 44
    # there; picking a sheet first, then a combination, puts about 20.
    domains = {
        "BAN 1": {"Region": REGIONS, "Grade Level": [str(g) for g in range(10)]},
        "Bars": {"Region": REGIONS, "School": [f"S{i}" for i in range(100)]},
        "Trend": {
            "Grade Level": [str(g) for g in range(10)],
            "School": [f"T{i}" for i in range(10)],
        },
    }
    combos = sample.draw(SHEETS, domains, n=60, seed=1)
    assert len(combos) == len(set(combos)) == 60
    assert sum(c.sheet == "Bars" for c in combos) >= 35


def test_small_dashboards_check_everything():
    small = [_sheet("Trend", ["Grade Level", "School"])]
    domains = {"Trend": {"Grade Level": ["3", "4", "5"], "School": ["A", "B"]}}
    assert sample.possible(small, domains) == 6
    combos = sample.draw(small, domains, n=60, seed=1)
    assert len(combos) == 6
    assert len(set(combos)) == 6


def test_every_combination_sets_exactly_two_filters():
    combos = sample.draw(SHEETS, DOMAINS, n=60, seed=4)
    assert all(len(c.values) == 2 for c in combos)


def test_a_sheet_with_one_mapped_filter_has_no_combinations():
    one = [_sheet("Solo", ["Grade Level"])]
    assert sample.possible(one, {"Solo": {"Grade Level": ["3", "4"]}}) == 0


def test_unmapped_filters_are_never_sampled():
    combos = sample.draw(SHEETS, DOMAINS, n=60, seed=2)
    assert all("Has IEP" not in c.values for c in combos)


def test_redraw_only_tiny_combinations():
    rng = random.Random(3)
    combo = sample.Combo("BAN 1", {"Region": "Camden"})
    assert sample.redraw(combo, 50, SHEETS, DOMAINS, rng) is None
    again = sample.redraw(combo, 4, SHEETS, DOMAINS, rng)
    assert again is not None and again.sheet == "BAN 1"


def test_confidence_line_for_60():
    assert sample.confidence_line(60, 0) == (
        "At 95% confidence, fewer than 5% of two-filter combinations of 10 or more "
        "students differ."
    )


def test_confidence_line_with_a_difference_says_not_validated():
    assert sample.confidence_line(60, 2) == (
        "Not validated: 2 of 60 sampled combinations differ with no rule "
        "explaining them."
    )


def test_confidence_line_when_every_combination_was_checked():
    assert sample.confidence_line(4, 0, exhaustive=True) == (
        "All 4 two-filter combinations checked; none differ."
    )
    assert sample.confidence_line(0, 0, exhaustive=True) == (
        "No two-filter combinations to check: no sheet has 2 mapped filters."
    )
