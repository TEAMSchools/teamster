import dataclasses

import pytest
from cube_validation.config import Decision
from cube_validation.decisions import (
    apply,
    definitions_digest,
    formula_current,
    formula_fingerprints,
    sql_fingerprint,
)

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.reconcile import CellDiff, Gap, Group

FP = {"cube": "c1", "dashboard": "d1"}


def _group(value="Newark", comparison_id="enrollment", column="region"):
    return Group(comparison_id, ((column, value),), "value_differs", 3, 3)


def _decision(id="d1", values=("Newark",), fingerprints=None, column="region"):
    return Decision(
        id=id,
        comparison="enrollment",
        call="deliberate",
        reason="known",
        group={"column": column, "values": list(values)},
        fingerprints=dict(FP) if fingerprints is None else fingerprints,
    )


def test_whitespace_and_comment_changes_keep_fingerprint():
    a = "SELECT a, b FROM t WHERE x = 'Keep'"
    b = "select a,   b\n  from t -- note\n where x = 'Keep' /* why */"
    assert sql_fingerprint(a) == sql_fingerprint(b)


def test_comment_markers_inside_literals_are_kept():
    assert sql_fingerprint("select '-- x' as a") != sql_fingerprint("select '' as a")
    assert sql_fingerprint('select "-- x" as a') != sql_fingerprint('select "" as a')
    assert sql_fingerprint("select '/* x */' as a") != sql_fingerprint("select '' as a")


def test_backtick_case_change_changes_fingerprint():
    assert sql_fingerprint("select 1 from `Proj.DS.T`") != sql_fingerprint(
        "select 1 from `proj.ds.t`"
    )


def test_double_quoted_literal_case_change_changes_fingerprint():
    assert sql_fingerprint('select "A" as x') != sql_fingerprint('select "a" as x')


def test_escaped_quote_does_not_end_literal():
    a = "select 'it\\'s -- A' as x from t"
    b = "select 'it\\'s -- a' as x from t"
    assert sql_fingerprint(a) != sql_fingerprint(b)
    # Text after the literal is still normalized.
    assert sql_fingerprint(a) == sql_fingerprint(a.replace("from t", "FROM   T"))


def test_whitespace_inside_literal_is_preserved():
    assert sql_fingerprint("select 'a  b' as x") != sql_fingerprint("select 'a b' as x")


def test_raw_and_triple_quoted_strings_are_protected():
    assert sql_fingerprint("select r'A\\' as x") != sql_fingerprint(
        "select r'a\\' as x"
    )
    assert sql_fingerprint("select '''A\nB''' as x") != sql_fingerprint(
        "select '''a\nB''' as x"
    )
    assert sql_fingerprint('select """A  B""" as x') != sql_fingerprint(
        'select """A B""" as x'
    )


def test_logic_change_changes_fingerprint():
    assert sql_fingerprint("select a from t where x = 'A'") != sql_fingerprint(
        "select a from t where x = 'a'"
    )
    assert sql_fingerprint("select a from t") != sql_fingerprint("select b from t")


def test_matching_decision_quiets_group():
    d, g = _decision(), _group()
    other = _group("Camden")
    applied = apply([d], [g, other], {"enrollment": FP})
    assert applied.quiet == [(d, g)]
    assert applied.open == [other]
    assert applied.reconfirm == []
    assert applied.no_longer_needed == []


def test_unquoted_yaml_number_matches_its_group():
    # YAML reads `values: [9]` as an int; a group's value is always text.
    d = _decision(values=(9, 9.5, None), column="grade_level")
    groups = [
        _group("9", column="grade_level"),
        _group("9.5", column="grade_level"),
        _group("", column="grade_level"),
    ]
    applied = apply([d], groups, {"enrollment": FP})
    assert [g for _, g in applied.quiet] == groups
    assert applied.open == [] and applied.no_longer_needed == []


def test_changed_sql_asks_to_reconfirm():
    d, g = _decision(), _group()
    for changed in ({"cube": "x", "dashboard": "d1"}, {"cube": "c1", "dashboard": "x"}):
        applied = apply([d], [g], {"enrollment": changed})
        assert applied.reconfirm == [d]
        assert applied.reconfirm_why == {"d1": "the SQL changed"}
        assert applied.open == [g]
        assert applied.quiet == []
        assert applied.no_longer_needed == []


def test_missing_group_marks_no_longer_needed():
    d = _decision()
    applied = apply([d], [_group("Camden")], {"enrollment": FP})
    assert applied.no_longer_needed == [d]
    assert len(applied.open) == 1


def test_some_values_missing_marks_partly_stale():
    d = _decision(values=("Newark", "Camden", "Miami"))
    newark = _group("Newark")

    applied = apply([d], [newark], {"enrollment": FP})

    assert applied.quiet == [(d, newark)]
    assert applied.partly_stale == [(d, ["Camden", "Miami"])]
    assert applied.open == [] and applied.no_longer_needed == []


def test_every_value_matching_is_not_partly_stale():
    d = _decision(values=("Newark", "Camden"))

    applied = apply([d], [_group("Newark"), _group("Camden")], {"enrollment": FP})

    assert applied.partly_stale == []
    assert len(applied.quiet) == 2


def test_two_decisions_claiming_one_group_raise():
    with pytest.raises(ValueError, match="d1.*d2"):
        apply(
            [_decision("d1"), _decision("d2", values=("Newark", "Miami"))],
            [_group()],
            {"enrollment": FP},
        )


def test_column_and_comparison_must_match():
    d = _decision(column="school")
    applied = apply([d], [_group()], {"enrollment": FP})
    assert applied.no_longer_needed == [d]
    assert len(applied.open) == 1


def test_missing_current_fingerprint_reconfirms():
    d, g = _decision(), _group()
    applied = apply([d], [g], {})
    assert applied.reconfirm == [d]
    assert applied.reconfirm_why == {
        "d1": "its comparison is not in the run; compare it"
    }
    assert applied.open == [g]
    assert applied.quiet == []


def test_empty_stored_fingerprints_reconfirm():
    d, g = _decision(fingerprints={}), _group()
    applied = apply([d], [g], {})
    assert applied.reconfirm == [d]
    applied = apply([d], [g], {"enrollment": FP})
    assert applied.reconfirm == [d]
    assert applied.open == [g]


def test_decision_missing_one_side_reconfirms():
    d, g = _decision(fingerprints={"cube": "c1"}), _group()
    applied = apply([d], [g], {"enrollment": {"cube": "c1"}})
    assert applied.reconfirm == [d]
    assert applied.open == [g]


def _row(region, grade, comparison_id="enrollment"):
    return Group(
        comparison_id,
        (("region", region), ("grade_level", grade)),
        "value_differs",
        3,
        3,
    )


def test_decision_on_one_column_quiets_whole_rows_of_a_two_dim_comparison():
    groups = [_row("Newark", "2"), _row("Newark", "3"), _row("Camden", "2")]
    applied = apply([_decision()], groups, {"enrollment": FP})
    assert [g for _, g in applied.quiet] == groups[:2]
    assert applied.open == [groups[2]]
    assert applied.partly_stale == []


def test_overlapping_decisions_on_two_dim_rows_raise():
    groups = [_row("Newark", "2")]
    grade = _decision(id="d2", column="grade_level", values=("2",))
    with pytest.raises(ValueError, match="region='Newark', grade_level='2'"):
        apply([_decision(), grade], groups, {"enrollment": FP})


def test_decision_on_a_column_the_rows_lack_is_no_longer_needed():
    applied = apply(
        [_decision(column="school")], [_row("Newark", "2")], {"enrollment": FP}
    )
    assert applied.no_longer_needed and len(applied.open) == 1


TEAM = Gap("cut", "Team", ("Roster",), ("tardy-roster",))
TERM = Gap("filter", "Term", ("Roster",), ("tardy-roster",))


def _gap_decision(id="g1", cut="Team", flt=""):
    return Decision(
        id=id, comparison="", call="fix_cube", reason="no member", task="#1",
        missing_cut=cut, missing_filter=flt,
    )  # fmt: skip


def test_gap_decision_quiets_its_gap_without_fingerprints():
    applied = apply([_gap_decision()], [], {}, gaps=[TEAM, TERM])
    assert applied.quiet_gaps == [(_gap_decision(), TEAM)]
    assert applied.open_gaps == [TERM] and applied.reconfirm == []


def test_gap_decision_matches_kind_and_field():
    # A cut decision does not quiet a filter of the same name.
    term_cut = _gap_decision(cut="Term")
    applied = apply([term_cut], [], {}, gaps=[TERM])
    assert applied.open_gaps == [TERM]
    assert applied.no_longer_needed == [term_cut]


def test_two_decisions_on_one_gap_raise():
    with pytest.raises(ValueError, match="missing cut 'Team'"):
        apply([_gap_decision(), _gap_decision(id="g2")], [], {}, gaps=[TEAM])


def test_filling_in_a_task_keeps_the_decisions_fingerprint():
    from cube_validation.decisions import decisions_fingerprint

    before = Decision("d", "c", "domain_owner", "r", {"column": "x", "values": ["1"]})
    after = Decision(
        "d", "c", "domain_owner", "r", {"column": "x", "values": ["1"]}, task="#6200"
    )
    assert decisions_fingerprint([before]) == decisions_fingerprint([after])
    changed = Decision("d", "c", "deliberate", "r", {"column": "x", "values": ["1"]})
    assert decisions_fingerprint([before]) != decisions_fingerprint([changed])


DIFF = CellDiff("enrollment", {"differs": 58}, ("58 cells: values differ",))
FORMULA = CellDiff(
    "enrollment", {"differs": 4}, ("4 differing cells hold no unmatched row",),
    kind="formula",
)  # fmt: skip


def _formula(id="f1", fingerprints=None):
    return Decision(
        id, "enrollment", "domain_owner", "which formula?", formula=True,
        fingerprints=dict(FP) if fingerprints is None else fingerprints,
    )  # fmt: skip


def test_a_formula_decision_quiets_its_comparison_s_formula_cells():
    d = _formula()

    applied = apply([d], [], {"enrollment": FP}, cell_diffs=[DIFF, FORMULA])

    assert applied.quiet_cells == [(d, FORMULA)]
    assert applied.open_cells == [DIFF]
    assert applied.reconfirm == applied.no_longer_needed == []


def _checked(n):
    """The formula diff with `n` cells the formula check filed."""
    return dataclasses.replace(FORMULA, matched_only=n)


NOW = {"measure": "m1", "sheet": "s1", "definitions": "x1"}
KEPT = {"kinds": "all_rows_matched", **NOW}
MOVED = "the difference is now of a kind it did not cover (not_all_rows_matched)"


def _kinds(**fingerprints):
    return _formula(fingerprints={**KEPT, **fingerprints})


@pytest.mark.parametrize(
    ("decision", "diff", "now", "why"),
    [
        (_kinds(), FORMULA, NOW, ""),
        (_kinds(kinds="all_rows_matched,not_all_rows_matched"), FORMULA, NOW, ""),
        # More cells of a kind it covered re-open nothing.
        (_kinds(), dataclasses.replace(FORMULA, counts={"differs": 90}), NOW, ""),
        (_kinds(kinds="all_rows_matched,not_all_rows_matched"), _checked(2), NOW, ""),
        # `definitions:` written after the decision is no change to it.
        (_formula(fingerprints={k: v for k, v in KEPT.items() if k != "definitions"}),
         FORMULA, NOW, ""),
        (_kinds(), _checked(2), NOW, MOVED),
        (_kinds(), FORMULA, {**NOW, "measure": "m2"},
         "Cube's formula for the measure changed"),
        (_kinds(), FORMULA, {**NOW, "sheet": "s2"}, "the sheet's formula changed"),
        (_kinds(), FORMULA, {"measure": "m1", "definitions": "x1"},
         "the comparison has no rebuild check; run "
         "`rebuild-sheet --comparison enrollment`"),
        (_kinds(), FORMULA, {**NOW, "definitions": "x2"},
         "the comparison's definitions changed"),
        (_kinds(), FORMULA, {"measure": "m1", "sheet": "s1"},
         "the comparison's definitions changed"),
        (_kinds(), FORMULA, {"sheet": "s1", "definitions": "x1"},
         "the saved result records no formula for the measure; run "
         "`compare --comparison enrollment`"),
    ],
)  # fmt: skip
def test_a_formula_decision_holds_while_no_check_fails(decision, diff, now, why):
    # The run's SQL fingerprints are none the decision ever saw.
    applied = apply(
        [decision], [], {"enrollment": {"cube": "c9", "dashboard": "d9"}},
        cell_diffs=[diff], formulas={"enrollment": now},
    )  # fmt: skip

    if why:
        assert applied.reconfirm == [decision] and applied.open_cells == [diff]
        assert applied.reconfirm_why == {"f1": why}
    else:
        assert applied.quiet_cells == [(decision, diff)] and applied.reconfirm == []


def test_an_old_rule_formula_decision_holds_through_a_changed_cell_count():
    old = _formula(fingerprints={**FP, "formula_cells": "ab" * 32, "matched_only": "2"})
    more = dataclasses.replace(_checked(3), counts={"differs": 40})
    plain = _formula()

    held = apply([old], [], {"enrollment": FP}, cell_diffs=[more])
    stale = apply([old], [], {"enrollment": {**FP, "cube": "c2"}}, cell_diffs=[more])
    outside = apply([plain], [], {"enrollment": FP}, cell_diffs=[_checked(1)])

    assert held.quiet_cells == [(old, more)]
    assert stale.reconfirm_why == {"f1": "the SQL changed"}
    # With no recorded count it covered cells whose rows all matched, no other.
    assert outside.reconfirm_why == {"f1": MOVED}


def test_what_a_formula_decision_records():
    # trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
    from cube_validation.config import Comparison, RebuildCheck

    words = {"dashboard": "codes ET, T", "cube": "codes T%"}
    check = RebuildCheck(fingerprint="s1", cells=None, matched_at="2026-10-27")
    defined = Comparison("ada", "avg_ada", rebuild_check=check, definitions=words)
    bare = Comparison("enrollment", "n", rebuild_check=check)

    current = formula_current([defined, bare], {"ada": "m1", "enrollment": "m2"})

    assert current == {
        "ada": {
            "measure": "m1",
            "sheet": "s1",
            "definitions": definitions_digest(words),
        },
        "enrollment": {"measure": "m2", "sheet": "s1"},
    }
    assert len(definitions_digest(words)) == 64
    assert definitions_digest(words) != definitions_digest({**words, "cube": "T"})
    assert formula_fingerprints(_checked(2), NOW) == {
        "kinds": "all_rows_matched,not_all_rows_matched", **NOW}  # fmt: skip
    # A result saved before the measure fingerprint: nothing to record.
    assert formula_fingerprints(FORMULA, {"sheet": "s1"}) == {}


def test_a_formula_decision_never_quiets_a_cells_diff():
    d = _formula()

    applied = apply([d], [], {"enrollment": FP}, cell_diffs=[DIFF])

    # No formula cells this run: the decision covers nothing.
    assert applied.no_longer_needed == [d]
    assert applied.open_cells == [DIFF] and applied.quiet_cells == []


def test_two_formula_decisions_on_one_comparison_refuse():
    with pytest.raises(ValueError, match="both claim the formula difference"):
        apply(
            [_formula("f1"), _formula("f2")], [], {"enrollment": FP},
            cell_diffs=[FORMULA],
        )  # fmt: skip


def test_two_formula_decisions_refuse_even_with_no_formula_cells():
    with pytest.raises(ValueError, match="both claim the formula difference"):
        apply(
            [_formula("f1"), _formula("f2")], [], {"enrollment": FP},
            cell_diffs=[DIFF],
        )  # fmt: skip
    stale = {**FP, "cube": "old"}
    with pytest.raises(ValueError, match="both claim the formula difference"):
        apply(
            [_formula("f1", stale), _formula("f2", stale)], [], {"enrollment": FP},
            cell_diffs=[FORMULA],
        )  # fmt: skip


def test_no_group_decision_quiets_a_comparison_s_cell_differences():
    d = Decision("d", "enrollment", "deliberate", "r",
                 {"column": "x", "values": ["1"]}, fingerprints=dict(FP))  # fmt: skip

    applied = apply([d], [], {"enrollment": FP}, cell_diffs=[DIFF])

    assert applied.open_cells == [DIFF] and applied.quiet_cells == []


# --- cause decisions (T17) ---------------------------------------------------

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.decisions import cause_state  # noqa: E402


def _cause(id="c1", call="deliberate", fingerprints=None):
    return Decision(
        id=id,
        comparison="enrollment",
        call=call,
        reason="known",
        cause={"side": "cube", "label": "score has no section"},
        fingerprints={**FP, "explanation": "p1"}
        if fingerprints is None
        else fingerprints,
    )


def test_cause_state_reads_the_explanation_only():
    d = _cause()

    assert cause_state(d, "p1") == "holds"
    assert cause_state(d, "p2") == "explanation"
    assert cause_state(_cause(fingerprints={}), "p1") == "explanation"
    # An edit that left the cause's rows alone keeps a decision made before it.
    assert cause_state(d, "p2", ["p0", "p1"]) == "holds"


def test_apply_never_quiets_a_group_from_a_cause_decision():
    group = _group()

    applied = apply([_cause()], [group], {"enrollment": FP})

    # The latest sort, not the run, says which groups a cause decides.
    assert applied.open == [group] and applied.quiet == []
    assert applied.causes == [_cause()] and applied.reconfirm == []


def test_a_cause_decision_holds_through_changed_sql():
    moved = _cause(
        fingerprints={"cube": "old", "dashboard": "old", "explanation": "p1"}
    )
    new = _cause("c2", fingerprints={"explanation": "p1"})
    bare = _cause("c3", fingerprints=dict(FP))

    applied = apply([moved, new, bare], [_group()], {"enrollment": FP})
    elsewhere = apply([new], [], {})

    assert applied.causes == [moved, new] and applied.reconfirm == [bare]
    assert applied.reconfirm_why == {"c3": "it records no explanation"}
    # A comparison the run did not compare re-opens no cause decision.
    assert elsewhere.causes == [new] and elsewhere.reconfirm == []


def test_group_and_cause_decisions_coexist_in_apply():
    applied = apply([_decision(), _cause()], [_group()], {"enrollment": FP})

    assert [d.id for d, _ in applied.quiet] == ["d1"]
    assert [d.id for d in applied.causes] == ["c1"]


# --- comparison-level decisions ----------------------------------------------


def _whole(id="w1", comparison="enrollment", fingerprints=None):
    return Decision(
        id, comparison, "deliberate", "an old sheet", all_groups=True,
        fingerprints=dict(FP) if fingerprints is None else fingerprints,
    )  # fmt: skip


def test_a_comparison_decision_closes_every_open_group_of_its_comparison():
    newark, camden = _group("Newark"), _group("Camden")
    other = _group("Newark", comparison_id="attendance")
    d = _whole()

    applied = apply([d], [newark, camden, other], {"enrollment": FP})

    assert applied.quiet == [(d, newark), (d, camden)]
    assert applied.open == [other]
    assert applied.reconfirm == applied.no_longer_needed == []


def test_a_comparison_decision_leaves_a_group_decision_s_groups_to_it():
    newark, camden = _group("Newark"), _group("Camden")
    by_group, whole = _decision(), _whole()

    # In either order: the group decision keeps its group, no double claim.
    for recorded in ([by_group, whole], [whole, by_group]):
        applied = apply(recorded, [newark, camden], {"enrollment": FP})
        assert sorted((d.id, g.dims) for d, g in applied.quiet) == [
            ("d1", newark.dims),
            ("w1", camden.dims),
        ]
        assert applied.open == []


def test_a_comparison_decision_leaves_a_stale_group_decision_s_groups_open():
    newark, camden = _group("Newark"), _group("Camden")
    stale = _decision(fingerprints={**FP, "cube": "old"})
    whole = _whole()

    applied = apply([stale, whole], [newark, camden], {"enrollment": FP})

    # Newark waits for its own decision's re-confirmation, never this one.
    assert applied.reconfirm == [stale]
    assert applied.quiet == [(whole, camden)]
    assert applied.open == [newark]


def test_a_comparison_decision_never_quiets_cells():
    applied = apply([_whole()], [], {"enrollment": FP}, cell_diffs=[DIFF, FORMULA])

    assert applied.open_cells == [DIFF, FORMULA] and applied.quiet_cells == []
    # Nothing open to close: it is no longer needed.
    assert applied.no_longer_needed == [_whole()]


def test_a_comparison_decision_reconfirms_when_sql_changed():
    stale = _whole(fingerprints={**FP, "dashboard": "old"})
    group = _group()

    applied = apply([stale], [group], {"enrollment": FP})

    assert applied.reconfirm == [stale]
    assert applied.open == [group] and applied.quiet == []


def test_two_comparison_decisions_on_one_comparison_refuse():
    with pytest.raises(ValueError, match="both claim every open row group"):
        apply([_whole(), _whole("w2")], [_group()], {"enrollment": FP})


def test_comparison_decisions_leave_the_decisions_fingerprint_unchanged():
    # trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
    from cube_validation.decisions import decisions_fingerprint

    recorded = [
        Decision("g", "enrollment", "deliberate", "known",
                 {"column": "region", "values": ["Newark"]}, fingerprints=dict(FP)),
        Decision("f", "enrollment", "domain_owner", "which formula?", formula=True,
                 fingerprints=dict(FP)),
        Decision("c", "enrollment", "deliberate", "known",
                 cause={"side": "cube", "label": "x"},
                 fingerprints={**FP, "explanation": "p1"}),
        Decision("m", "", "deliberate", "known", missing_filter="School"),
    ]  # fmt: skip

    # The digest of these decisions before comparison decisions existed.
    assert decisions_fingerprint(recorded) == (
        "5464f8110d229d0b1b340ea6b4cd8c7b34865836d65a7e2e032a053eaf88f3f1"
    )
    assert decisions_fingerprint([*recorded, _whole()]) != decisions_fingerprint(
        recorded
    )


_OFF_KINDS = {
    "group": {"group": {"column": "region", "values": ["Newark"]}},
    "cause": {
        "cause": {"side": "cube", "label": "late rows"},
        "fingerprints": {"explanation": "e1"},
    },
    "formula": {"formula": True, "fingerprints": {"measure": "m1", "sheet": "s1"}},
    "all_groups": {"all_groups": True},
}


@pytest.mark.parametrize("kind", _OFF_KINDS)
def test_a_decision_on_an_off_comparison_is_kept_and_nothing_else(kind):
    d = Decision(
        id="d1",
        comparison="enrollment",
        call="deliberate",
        reason="known",
        **{"fingerprints": dict(FP), **_OFF_KINDS[kind]},
    )
    diff = CellDiff("enrollment", {"differs": 1}, (), "formula")

    off = apply([d], [_group()], {}, cell_diffs=[diff], off={"enrollment"})
    on = apply([d], [_group()], {}, cell_diffs=[diff], off=())

    assert off.off == [d]
    for name in (
        "quiet",
        "reconfirm",
        "causes",
        "quiet_cells",
        "no_longer_needed",
        "partly_stale",
    ):
        assert not getattr(off, name)
    assert off.open == [_group()] and off.open_cells == [diff]
    # With the comparison on, the same decision is judged as before.
    assert not on.off
    # The run holds no SQL fingerprints, so a decision that rests on them
    # re-confirms; a cause decision rests on its explanation alone.
    expected = "causes" if kind == "cause" else "reconfirm"
    assert getattr(on, expected) == [d]
    for name in ("quiet", "causes", "reconfirm", "quiet_cells", "no_longer_needed"):
        if name != expected:
            assert not getattr(on, name)


def test_a_missing_cut_decision_is_not_held_by_an_off_comparison():
    d = Decision(
        id="d1", comparison="", call="deliberate", reason="x", missing_cut="Team"
    )

    applied = apply([d], [], {}, gaps=[Gap("cut", "Team", ("s",), ("c",))], off={""})

    assert not applied.off and applied.quiet_gaps
