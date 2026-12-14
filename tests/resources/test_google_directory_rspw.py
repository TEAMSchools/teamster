"""Mocked unit tests for the rspw-* group membership sync. No live API calls."""

from unittest.mock import MagicMock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from teamster.libraries.google.directory.resources import (
    GoogleDirectoryResource,
    MemberRemovalLimitError,
    desired_members_from_rows,
    plan_member_changes,
    sync_group_members,
    unsynced_groups,
)


def _http_error(status: int) -> HttpError:
    return HttpError(resp=httplib2.Response({"status": str(status)}), content=b"x")


def _make_batch_side_effect(responses_per_batch: list[list[tuple]]):
    """Return a ``new_batch_http_request`` side_effect that feeds the callback.

    Copied from tests/resources/test_resource_google_directory.py: tests/ has
    no __init__.py, so it cannot be imported.
    """
    batch_idx = [-1]

    def new_batch(callback):
        batch_idx[0] += 1
        batch_responses = responses_per_batch[batch_idx[0]]
        mock_batch = MagicMock()

        def execute():
            for i, (response, exception) in enumerate(batch_responses):
                callback(str(i + 1), response, exception)

        mock_batch.execute.side_effect = execute
        return mock_batch

    return new_batch


def _make_identity_resource() -> tuple[GoogleDirectoryResource, MagicMock]:
    """Return a resource whose Cloud Identity client is a MagicMock."""
    resource = GoogleDirectoryResource(customer_id="C123")
    resource._log = MagicMock()
    mock_api = MagicMock()
    mock_api.groups.return_value.lookup.return_value.execute.return_value = {
        "name": "groups/g1"
    }
    resource._identity = mock_api
    return resource, mock_api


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


# ── list_group_memberships / batch_delete_members ─────────────────────────────


def test_list_group_memberships_reads_every_page():
    resource, mock_api = _make_identity_resource()
    list_mock = mock_api.groups.return_value.memberships.return_value.list
    list_mock.return_value.execute.side_effect = [
        {"memberships": [{"name": "m1"}], "nextPageToken": "t"},
        {"memberships": [{"name": "m2"}]},
    ]

    result = resource.list_group_memberships("g@x")

    assert [x["name"] for x in result] == ["m1", "m2"]
    assert list_mock.call_args_list[1].kwargs["pageToken"] == "t"
    assert list_mock.call_args_list[0].kwargs["parent"] == "groups/g1"


def test_batch_delete_members_deletes_by_name():
    resource, mock_api = _make_identity_resource()
    mock_api.new_batch_http_request.side_effect = _make_batch_side_effect(
        [[({}, None)]]
    )
    delete_mock = mock_api.groups.return_value.memberships.return_value.delete

    errors = resource.batch_delete_members(
        [{"groupKey": "g@x", "email": "a@b.com", "name": "groups/g1/memberships/m1"}]
    )

    assert errors == []
    delete_mock.assert_called_once_with(name="groups/g1/memberships/m1")


# ── sync_group_members ────────────────────────────────────────────────────────


def _patched(resource, memberships_by_group):
    """Patch the resource's API-calling methods with MagicMocks."""

    def list_group_memberships(group_key):
        value = memberships_by_group[group_key]
        if isinstance(value, Exception):
            raise value
        return value

    insert, delete = MagicMock(return_value=[]), MagicMock(return_value=[])
    object.__setattr__(resource, "list_group_memberships", list_group_memberships)
    object.__setattr__(resource, "batch_insert_members", insert)
    object.__setattr__(resource, "batch_delete_members", delete)
    return insert, delete


def test_sync_skips_a_group_whose_lookup_fails_and_syncs_the_rest():
    resource, _ = _make_identity_resource()
    insert, _ = _patched(resource, {"missing@x": _http_error(404), "g@x": []})

    adds, removes, errs = sync_group_members(
        resource, {"missing@x": {"a@b.com"}, "g@x": {"c@b.com"}}
    )

    assert adds == [{"groupKey": "g@x", "email": "c@b.com"}]
    assert removes == []
    assert len(errs) == 1 and "missing@x" in errs[0]
    insert.assert_called_once_with(adds)


def test_sync_writes_nothing_when_a_group_is_over_the_limit():
    resource, _ = _make_identity_resource()
    insert, delete = _patched(
        resource,
        {"g@x": [m(f"{i}@b.com") for i in range(4)], "h@x": []},
    )

    with pytest.raises(MemberRemovalLimitError):
        sync_group_members(resource, {"g@x": {"0@b.com"}, "h@x": {"new@b.com"}})

    insert.assert_not_called()
    delete.assert_not_called()


def test_sync_honors_a_raised_removal_limit():
    resource, _ = _make_identity_resource()
    _, delete = _patched(resource, {"g@x": [m(f"{i}@b.com") for i in range(4)]})

    _, removes, _ = sync_group_members(
        resource, {"g@x": {"0@b.com"}}, max_remove_fraction=1.0
    )

    assert len(removes) == 3
    delete.assert_called_once_with(removes)


def test_desired_members_from_rows_groups_emails_by_group():
    rows = [
        {"group_key": "g@x", "email": "a@b.com", "org_unit_path": "/S/A"},
        {"group_key": "g@x", "email": "b@b.com", "org_unit_path": "/S/A"},
        {"group_key": "h@x", "email": "c@b.com", "org_unit_path": "/S/B"},
    ]

    assert desired_members_from_rows(rows) == {
        "g@x": {"a@b.com", "b@b.com"},
        "h@x": {"c@b.com"},
    }


def test_desired_members_from_rows_refuses_a_group_spanning_two_org_units():
    rows = [
        {"group_key": "g@x", "email": "a@b.com", "org_unit_path": "/Newark/Lab"},
        {"group_key": "g@x", "email": "b@b.com", "org_unit_path": "/Camden/Lab"},
    ]

    with pytest.raises(ValueError, match="g@x"):
        desired_members_from_rows(rows)


def test_unsynced_groups_lists_rspw_groups_missing_from_the_roster():
    group_emails = ["rspw-old@x", "RSPW-Kept@x", "group-staff-a@x", "rspw-new@x"]

    assert unsynced_groups(group_emails, {"rspw-kept@x": {"a@b.com"}}) == [
        "rspw-new@x",
        "rspw-old@x",
    ]
