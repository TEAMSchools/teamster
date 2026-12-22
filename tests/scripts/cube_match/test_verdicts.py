import dataclasses

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, freshness, rules, run, verdicts

V = "v"


def _formula(confirmed_on="2026-12-22"):
    return dashfile.Formula("BAN 1 - Rate", "a over b", "pct", confirmed_on, "", {})


def _sheet(name="BAN 1", measures=(f"{V}.pct",), **changes):
    base = dashfile.Sheet(
        name=name,
        measure="pct",
        cube_query={"measures": list(measures), "dimensions": [f"{V}.region_name"]},
        sql="SELECT 1",
        keys=["region"],
        decimals=1,
        percent=True,
        formulas=[_formula()],
    )
    return dataclasses.replace(base, **changes)


def _rule(kind="deliberate", rule_id="sc"):
    return dashfile.Rule(
        id=rule_id,
        text="Self-contained students.",
        higher="dashboard",
        students="SELECT 1 AS student",
        expected=(1, 10),
        kind=kind,
        task=None if kind == "deliberate" else "https://example.test/task",
        sheets=["BAN 1"],
    )


def _dashboard(sheets=None, rules_=None):
    return dashfile.Dashboard(
        key="lit",
        workbook="wb",
        views=[V],
        owner_role="Teaching & Learning",
        asana_task="1",
        raw_members={},
        sheets=sheets or [_sheet()],
        rules=rules_ or [],
    )


def _clean(names=("BAN 1",), **changes):
    summary = {
        "match": 2,
        "differ": 0,
        "dashboard_only": 0,
        "cube_only": 0,
        "zero_vs_blank": 0,
        "no_dashboard_rows": False,
        "no_cube_rows": False,
    }
    r = run.RunResult(dashboard="lit", target="production", started="2026-12-22")
    r.steps_reached = 7
    r.default = {n: dict(summary) for n in names}
    r.unexplained = {n: 0 for n in names}
    r.filters = {n: {} for n in names}
    for k, v in changes.items():
        setattr(r, k, v)
    return r


def _state(d, r, name="BAN 1"):
    return verdicts.sheet_verdicts(d, r)[name]


def test_a_clean_sheet_passes():
    v = _state(_dashboard(), _clean())
    assert v.state == "pass"
    assert v.reasons == ()


def test_a_draft_formula_blocks():
    d = _dashboard(sheets=[_sheet(formulas=[_formula("draft")])])
    v = _state(d, _clean())
    assert v.state == "blocked"
    assert "formula_draft" in v.reasons


def test_a_formula_to_reconfirm_blocks():
    d = _dashboard()
    v = _state(d, _clean(to_reconfirm=[d.sheets[0].formulas[0]]))
    assert v.state == "blocked"
    assert "formula_stale" in v.reasons


def test_unread_workbook_date_blocks_every_sheet():
    d = _dashboard(sheets=[_sheet(), _sheet("BAN 2")])
    r = _clean(
        ("BAN 1", "BAN 2"),
        not_checked=[("formulas", "Tableau error: workbook date not read")],
    )
    got = verdicts.sheet_verdicts(d, r)
    assert {v.state for v in got.values()} == {"blocked"}
    assert all("formulas_unchecked" in v.reasons for v in got.values())


def test_a_partial_run_note_blocks_nothing():
    r = _clean(not_checked=[("sheets", "partial run: only named sheets checked")])
    assert _state(_dashboard(), r).state == "pass"


def test_a_not_checked_entry_on_the_sheet_blocks_it():
    r = _clean(not_checked=[("BAN 1", "Cube GET /sql: member not found")])
    v = _state(_dashboard(), r)
    assert v.state == "blocked"
    assert "not_checked" in v.reasons


def test_a_run_stopped_before_rules_blocks():
    v = _state(_dashboard(), _clean(steps_reached=3))
    assert "run_stopped_early" in v.reasons


def test_a_cube_fix_rule_hit_fails_the_sheet():
    d = _dashboard(rules_=[_rule("cube_fix")])
    v = _state(d, _clean(rule_hits={"BAN 1": {"sc"}}))
    assert v.state == "fail"
    assert "fix_pending" in v.reasons


def test_a_deliberate_rule_hit_still_passes():
    d = _dashboard(rules_=[_rule("deliberate")])
    assert _state(d, _clean(rule_hits={"BAN 1": {"sc"}})).state == "pass"


def test_an_owner_question_rule_hit_blocks():
    d = _dashboard(rules_=[_rule("owner_question")])
    v = _state(d, _clean(rule_hits={"BAN 1": {"sc"}}))
    assert v.state == "blocked"
    assert "owner_question" in v.reasons


def test_a_rule_out_of_range_blocks():
    d = _dashboard(rules_=[_rule("deliberate")])
    r = _clean(
        rule_hits={"BAN 1": {"sc"}},
        rules=[rules.RuleResult("sc", 40, False, 3)],
    )
    assert "rule_out_of_range" in _state(d, r).reasons


def test_fail_beats_blocked():
    d = _dashboard(sheets=[_sheet(formulas=[_formula("draft")])])
    v = _state(d, _clean(unexplained={"BAN 1": 3}))
    assert v.state == "fail"
    assert {"formula_draft", "default_cells"} <= set(v.reasons)


def test_differing_filter_values_fail():
    v = _state(_dashboard(), _clean(filters={"BAN 1": {"Region": 2}}))
    assert "filter_values" in v.reasons


def test_differing_combinations_fail():
    v = _state(_dashboard(), _clean(combos_differing_by_sheet={"BAN 1": 1}))
    assert "combinations" in v.reasons


def test_served_numbers_off_beyond_lag_fail():
    served = [freshness.Served("BAN 1", 2, None, False)]
    assert "served" in _state(_dashboard(), _clean(served=served)).reasons


def test_hidden_student_differences_fail():
    v = _state(_dashboard(), _clean(matching_hidden_by_sheet={"BAN 1": 1}))
    assert v.state == "fail"
    assert "hidden_at_student_level" in v.reasons


def test_combine_orders_states():
    assert verdicts.combine(["pass", "blocked"]) == "blocked"
    assert verdicts.combine(["pass", None]) == "in_progress"
    assert verdicts.combine(["blocked", "fail"]) == "fail"
    assert verdicts.combine(["blocked", None]) == "in_progress"
    assert verdicts.combine([]) == "in_progress"


def test_a_measure_waits_for_every_sheet_showing_it():
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2")])
    assert verdicts.measure_states(d, {"BAN 1": "pass"}) == {f"{V}.pct": "in_progress"}
    both = {"BAN 1": "pass", "BAN 2": "pass"}
    assert verdicts.measure_states(d, both) == {f"{V}.pct": "pass"}


def test_a_skipped_sheet_never_holds_a_measure():
    skipped = _sheet("Title", skip="a title, no number")
    d = _dashboard(sheets=[_sheet("BAN 1"), skipped])
    assert verdicts.measure_states(d, {"BAN 1": "pass"}) == {f"{V}.pct": "pass"}


def test_a_small_rule_reads_the_same_in_or_out_of_range():
    d = _dashboard(rules_=[_rule("deliberate")])
    hits = {"BAN 1": {"sc"}}
    inside = _state(
        d, _clean(rule_hits=hits, rules=[rules.RuleResult("sc", 4, True, 1)])
    )
    outside = _state(
        d, _clean(rule_hits=hits, rules=[rules.RuleResult("sc", 4, False, 1)])
    )
    assert inside == outside


def test_any_formula_check_error_blocks_every_sheet():
    r = _clean(not_checked=[("formulas", "Cube error: member_fingerprint failed")])
    v = _state(_dashboard(), r)
    assert v.state == "blocked"
    assert "formulas_unchecked" in v.reasons


def test_a_run_stopped_before_its_last_step_blocks():
    v = _state(_dashboard(), _clean(steps_reached=6))
    assert v.state == "blocked"
    assert "run_stopped_early" in v.reasons
