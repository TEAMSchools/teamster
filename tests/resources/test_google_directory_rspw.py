"""Mocked unit tests for the rspw-* group membership sync. No live API calls."""

import pytest

from teamster.libraries.google.directory.resources import (
    MemberRemovalLimitError,
    plan_member_changes,
)


def m(email: str, *roles: str) -> dict:
    """Build a Cloud Identity membership dict."""
    return {
        "name": f"groups/g/memberships/{email}",
        "preferredMemberKey": {"id": email},
        "roles": [{"name": r} for r in (roles or ("MEMBER",))],
    }


# ── plan_member_changes ───────────────────────────────────────────────────────


def test_adds_missing_and_removes_extra():
    adds, removes = plan_member_changes(
        {"g@x": {"a@b.com", "c@b.com", "e@b.com", "f@b.com"}},
        {"g@x": [m("a@b.com"), m("c@b.com"), m("e@b.com"), m("old@b.com")]},
    )
    assert adds == [{"groupKey": "g@x", "email": "f@b.com"}]
    assert [r["email"] for r in removes] == ["old@b.com"]
    assert removes[0]["name"] == "groups/g/memberships/old@b.com"


def test_email_case_does_not_churn():
    assert plan_member_changes(
        {"g@x": {"Jane.Doe@b.com"}}, {"g@x": [m("jane.doe@b.com")]}
    ) == ([], [])


def test_never_removes_manager_owner_or_service_account():
    current = {
        "g@x": [
            m("a@b.com"),
            m("mgr@b.com", "MEMBER", "MANAGER"),
            m("own@b.com", "MEMBER", "OWNER"),
            m("sa@p.iam.gserviceaccount.com"),
        ]
    }
    assert plan_member_changes({"g@x": {"a@b.com"}}, current) == ([], [])


def test_empty_desired_skips_removals():
    assert plan_member_changes({"g@x": set()}, {"g@x": [m("a@b.com")]}) == ([], [])


def test_over_limit_raises_and_names_group():
    current = {"g@x": [m(f"{i}@b.com") for i in range(4)]}
    with pytest.raises(MemberRemovalLimitError, match="g@x"):
        plan_member_changes({"g@x": {"0@b.com", "1@b.com"}}, current)  # 2/4 = 50%


def test_exactly_at_limit_is_allowed():
    current = {"g@x": [m(f"{i}@b.com") for i in range(4)]}
    _, removes = plan_member_changes(
        {"g@x": {"0@b.com", "1@b.com", "2@b.com"}}, current
    )
    assert len(removes) == 1  # 1/4 = 25%
