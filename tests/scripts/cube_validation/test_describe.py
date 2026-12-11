import dataclasses

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import answers, cli, describe

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.config import ColumnPair, Comparison, Decision, ViewConfig

SCHOOL = Comparison(
    id="mastery-school",
    measure="pct_proficient",
    dims=[ColumnPair("school", "abbreviation")],
    workbook="DDI Suite",
)
REGION = Comparison(
    id="mastery-region",
    measure="pct_proficient",
    dims=[ColumnPair("region", "region")],
    workbook="DDI Suite",
)
COUNT = Comparison(id="count", measure="count_students", workbook="DDI Suite")


def _cfg(*decisions):
    return ViewConfig(
        view="v",
        fact="m.fct",
        comparisons=[SCHOOL, REGION, COUNT],
        decisions=list(decisions),
    )


def _cause(id, comparison, label, call="deliberate"):
    return Decision(
        id=id,
        comparison=comparison,
        call=call,
        reason="the owner says both are right",
        cause={"side": "dashboard", "label": label},
    )


def test_a_cause_decided_deliberate_drafts_one_line_per_measure():
    cfg = _cfg(
        _cause("d1", "mastery-school", "the dashboard drops WPP modules"),
        # The same cause explained on the region comparison: one line, 2 ids.
        _cause("d2", "mastery-region", "the dashboard drops WPP modules"),
        _cause("d3", "mastery-school", "not this one", call="domain_owner"),
    )

    (note,) = describe.notes(cfg)

    assert note.measure == "pct_proficient" and note.dashboards == ["DDI Suite"]
    assert note.lines == [
        (
            "the dashboard drops WPP modules (dashboard side)",
            "the owner says both are right",
            ["d1", "d2"],
        )
    ]
    assert note.draft() == (
        "Differs from DDI Suite on purpose: the dashboard drops WPP modules "
        "(dashboard side)."
    )


def test_the_approval_link_never_reaches_the_draft():
    d = Decision(
        id="d1",
        comparison="count",
        call="deliberate",
        reason="Both are right. Owner: ok (approved: https://app.asana.com/0/1/2)",
        missing_cut="Team",
    )
    d2 = Decision(
        id="d2",
        comparison="count",
        call="deliberate",
        reason="Fine. Owner: x (approved: https://app.asana.com/0/1/2)",
        group={"column": "abbreviation", "values": ["S"]},
    )

    text = describe.render([_cfg(d, d2)])

    assert "Owner: x" in text and "app.asana.com" not in text


def test_describe_strips_the_suffix_record_answers_writes():
    d = Decision(
        id="d1",
        comparison="count",
        call="domain_owner",
        reason="Both are right.",
        missing_cut="Team",
    )
    answer = answers.Answer(
        question="q1",
        decisions=("d1",),
        call="deliberate",
        note="ok",
        approval="https://app.asana.com/1/2/task/3",
    )
    (change,) = answers.answer_changes([answer], [("v.yml", _cfg(d))])
    recorded = dataclasses.replace(d, call="deliberate", reason=change.reason[1])

    text = describe.render([_cfg(recorded)])

    assert "Owner: ok" in text and "app.asana.com" not in text


def test_a_comparison_decision_drafts_no_cube_text():
    whole = Decision("w", "mastery-school", "deliberate", "an old sheet",
                     all_groups=True)  # fmt: skip

    # Its groups were left unexplained, not explained as intended.
    assert describe.notes(_cfg(whole)) == []
    (note,) = describe.notes(
        _cfg(whole, _cause("d1", "mastery-school", "the dashboard drops WPP"))
    )
    assert [ids for _, _, ids in note.lines] == [["d1"]]


def test_a_missing_filter_reads_under_every_measure_and_values_stay_out():
    cfg = _cfg(
        Decision(
            id="g1",
            comparison="",
            call="deliberate",
            reason="Cube has no school-type member yet",
            missing_filter="School Type",
        ),
        Decision(
            id="r1",
            comparison="count",
            call="deliberate",
            reason="student 1234567 moved mid-year",
            group={"column": "abbreviation", "values": ["Secret School"]},
        ),
    )

    notes = {n.measure: n for n in describe.notes(cfg)}

    assert set(notes) == {"pct_proficient", "count_students"}
    assert notes["pct_proficient"].lines[0][0] == (
        "the dashboard's sheet filter `School Type` has no Cube member"
    )
    text = describe.render([cfg])
    assert "Secret School" not in text and "1234567" not in text
    assert "student <n> moved mid-year" in text


def test_describe_says_so_when_nothing_is_deliberate(tmp_path, capsys):
    path = tmp_path / "v.yml"
    path.write_text("view: v\nfact: m.fct\ncomparisons:\n  - id: c\n    measure: m\n")

    assert cli.main(["describe", str(path)]) == 0

    assert "nothing to describe" in capsys.readouterr().out


def test_a_draft_past_cube_s_cap_says_to_shorten_it():
    long = _cause("d1", "count", "x" * (describe.AI_CONTEXT_CAP + 10))

    assert "Shorten it." in describe.render([_cfg(long)])
