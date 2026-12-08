# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "google-api-python-client",
#     "google-auth-oauthlib",
#     "google-cloud-bigquery",
# ]
# ///
"""Create the rspw-* security groups and give each Reset Student PW on its school.

Reads the groups from kipptaf_extracts.rpt_google_directory__admin_import, the
same model the Dagster sync reads, so both use the same group addresses. For each
group it makes sure that:

1. the group exists, labelled security at creation (the label can never be
   removed),
2. the Dagster service account is a Manager, so the sync can add and remove
   members without an admin role (it adds the role to an existing membership
   that lacks it), and
3. the group holds Reset Student PW, scoped to the school's student org unit.

It never removes a role assignment. When a school's org unit moves, it assigns
the role on the new org unit and prints the old assignment, which you remove in
the Admin console.

Run it as a Super Admin; assigning an admin role needs one. It signs in through
a Desktop OAuth client with a local redirect, so it never touches your ADC login.
Dry run unless --apply. Idempotent: it skips whatever already exists, so re-run
it after a partial failure.

Usage:
    uv run scripts/google_directory_rspw_groups.py --client-file <client.json> \
        --customer-id C0xxxxxxx --service-account <dagster-sa-email> [--apply]
"""

import argparse
import time

from google.cloud import bigquery
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient import discovery, errors

BQ_PROJECT = "teamster-332318"
QUERY = """
select distinct group_key, org_unit_path,
from kipptaf_extracts.rpt_google_directory__admin_import
"""
ROLE_NAME = "Reset Student PW"
SCOPES = [
    "https://www.googleapis.com/auth/cloud-identity.groups",
    "https://www.googleapis.com/auth/admin.directory.group.readonly",
    "https://www.googleapis.com/auth/admin.directory.orgunit.readonly",
    "https://www.googleapis.com/auth/admin.directory.rolemanagement",
]


def groups_from_rows(rows: list[dict]) -> list[tuple[str, str]]:
    """Return sorted, distinct ``(group_key, org_unit_path)`` pairs.

    Raises:
        ValueError: If one group key maps to 2 or more org units, meaning 2
            org units produce the same slug.
    """
    org_units: dict[str, set[str]] = {}
    for row in rows:
        org_units.setdefault(row["group_key"], set()).add(row["org_unit_path"])

    collisions = [g for g, ous in org_units.items() if len(ous) > 1]
    if collisions:
        raise ValueError(f"Group keys shared by 2+ org units: {collisions}")

    return sorted((g, next(iter(ous))) for g, ous in org_units.items())


def lookup_or_none(request) -> dict | None:
    try:
        return request.execute()
    except errors.HttpError as e:
        if e.resp.status in (403, 404):  # a lookup of a missing key can return either
            return None
        raise


def wait_for(make_request, what: str, email: str) -> dict:
    """Retry a lookup for 2 minutes while a new group propagates.

    A missing group answers 403 or 404, so a real permission error looks the
    same; the exit message carries the last error to tell them apart.
    """
    last_error = None
    for attempt in range(12):
        try:
            return make_request().execute()
        except errors.HttpError as e:
            if e.resp.status not in (403, 404):
                raise
            last_error = e
        print(f"  waiting for {what} to see the group ({attempt + 1}/12)")
        time.sleep(10)
    raise SystemExit(f"{what} still cannot see {email} after 2 min: {last_error}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--client-file", required=True, help="Desktop OAuth client JSON")
    p.add_argument("--customer-id", required=True, help="starts with C")
    p.add_argument("--service-account", required=True, help="Dagster SA email")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()

    rows = [dict(r) for r in bigquery.Client(project=BQ_PROJECT).query(QUERY).result()]
    groups = groups_from_rows(rows)
    print(f"{len(groups)} groups")

    flow = InstalledAppFlow.from_client_secrets_file(a.client_file, scopes=SCOPES)
    creds = flow.run_local_server(port=0, open_browser=False)  # 0 = any free port
    ci = discovery.build("cloudidentity", "v1", credentials=creds)
    di = discovery.build("admin", "directory_v1", credentials=creds)

    roles = di.roles().list(customer="my_customer").execute().get("items", [])
    # shortcut: first page only (100 roles); page through if the role is not found.
    role_id = next((r["roleId"] for r in roles if r["roleName"] == ROLE_NAME), None)
    if role_id is None:
        raise SystemExit(f"Role {ROLE_NAME!r} not found on the first page of roles.")
    print(f"role {ROLE_NAME!r} = {role_id}")

    for email, ou_path in groups:
        print(f"\n== {email} -> {ou_path}")

        found = lookup_or_none(ci.groups().lookup(groupKey_id=email))
        if not found:
            print("  create group")
            if not a.apply:
                print("  (dry run: stopping here for this group)")
                continue
            ci.groups().create(
                initialGroupConfig="EMPTY",
                body={
                    "parent": f"customers/{a.customer_id}",
                    "groupKey": {"id": email},
                    "displayName": f"Reset Student PW - {email.split('@')[0]}",
                    "labels": {
                        "cloudidentity.googleapis.com/groups.discussion_forum": "",
                        "cloudidentity.googleapis.com/groups.security": "",
                    },
                },
            ).execute()
            found = wait_for(
                lambda e=email: ci.groups().lookup(groupKey_id=e),
                "Cloud Identity",
                email,
            )
        group_name = found["name"]  # groups/<id>

        dir_group = wait_for(
            lambda e=email: di.groups().get(groupKey=e), "Directory", email
        )
        dir_id = dir_group["id"]

        sa_membership = lookup_or_none(
            ci.groups()
            .memberships()
            .lookup(parent=group_name, memberKey_id=a.service_account)
        )
        if sa_membership:
            # lookup returns only the membership name; get returns its roles.
            sa_roles = {
                r["name"]
                for r in ci.groups()
                .memberships()
                .get(name=sa_membership["name"])
                .execute()
                .get("roles", [])
            }
            if "MANAGER" in sa_roles:
                print("  service account already a MANAGER")
            else:
                print(f"  service account roles {sorted(sa_roles)}: add MANAGER")
                if a.apply:
                    ci.groups().memberships().modifyMembershipRoles(
                        name=sa_membership["name"],
                        body={"addRoles": [{"name": "MANAGER"}]},
                    ).execute()
        else:
            print("  add service account as MANAGER")
            if a.apply:
                ci.groups().memberships().create(
                    parent=group_name,
                    body={
                        "preferredMemberKey": {"id": a.service_account},
                        "roles": [{"name": "MEMBER"}, {"name": "MANAGER"}],
                    },
                ).execute()

        ou_id = (
            di.orgunits()
            .get(customerId="my_customer", orgUnitPath=ou_path.lstrip("/"))
            .execute()["orgUnitId"]
            .removeprefix("id:")
        )
        # userKey together with roleId returns 403; filter the role here.
        existing = (
            di.roleAssignments()
            .list(customer="my_customer", userKey=dir_id)
            .execute()
            .get("items", [])
        )
        for r in existing:
            if r["roleId"] == role_id and r.get("orgUnitId") != ou_id:
                print(
                    f"  stale role assignment {r['roleAssignmentId']} on org unit "
                    f"{r.get('orgUnitId')}: remove it in the Admin console"
                )
        if any(
            r["roleId"] == role_id and r.get("orgUnitId") == ou_id for r in existing
        ):
            print(f"  role assignment exists on org unit {ou_id}")
        else:
            print(f"  assign role on org unit {ou_id}")
            if a.apply:
                r = (
                    di.roleAssignments()
                    .insert(
                        customer="my_customer",
                        body={
                            "roleId": role_id,
                            "assignedTo": dir_id,
                            "scopeType": "ORG_UNIT",
                            "orgUnitId": ou_id,
                        },
                    )
                    .execute()
                )
                print(f"  assigned {r['roleAssignmentId']}")


if __name__ == "__main__":
    main()
