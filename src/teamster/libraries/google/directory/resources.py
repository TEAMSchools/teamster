import time
from collections.abc import Callable, Sequence
from itertools import batched

from dagster import ConfigurableResource, DagsterLogManager, InitResourceContext
from dagster_shared import check
from google.auth import default, load_credentials_from_file
from google.auth.compute_engine import Credentials
from google.auth.credentials import AnonymousCredentials
from google.auth.iam import Signer
from google.auth.transport import requests
from google.oauth2 import service_account
from googleapiclient import discovery, errors
from pydantic import PrivateAttr
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

_TRANSIENT_HTTP_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})

# googleapiclient retries a single request itself (5xx, 429, rate-limit 403s,
# connection errors) with random waits of rand() * 2**n seconds. 7 retries
# average about 127s, so most runs outlast a per-minute rateLimitExceeded; 6
# would average 63s and fall short about 4 times in 10.
_NUM_RETRIES: int = 7

# Batch envelope attempts (1 initial + 6 retries): deterministic waits of 1, 2,
# 4, 8, 16, 32s plus jitter, 63s in all.
_BATCH_ENVELOPE_ATTEMPTS: int = 7

# Total attempts per batch (1 initial + retries) for sub-requests that fail with
# a transient code.
_MAX_BATCH_ATTEMPTS: int = 5


class _TransientHttpError(errors.HttpError):
    """``HttpError`` subclass raised only for retryable (5xx, 429) responses.

    The retry target of :func:`_execute_batch_envelope`, so client errors (4xx)
    propagate immediately instead of being retried.
    """


@retry(
    retry=retry_if_exception_type(_TransientHttpError),
    stop=stop_after_attempt(_BATCH_ENVELOPE_ATTEMPTS),
    wait=wait_exponential_jitter(initial=1, max=32),
    reraise=True,
)
def _execute_batch_envelope(batch_request) -> None:
    """Execute a ``BatchHttpRequest``, retrying a transient failure of the envelope.

    ``BatchHttpRequest.execute()`` takes no ``num_retries``. Waits of 1, 2, 4, 8,
    16, 32s plus jitter match the single-request budget.

    Args:
        batch_request: The ``BatchHttpRequest`` to execute.

    Raises:
        _TransientHttpError: If all attempts fail with a 5xx or 429.
        HttpError: On any other error response, without retrying.
    """
    try:
        batch_request.execute()
    except errors.HttpError as e:
        if e.resp.status in _TRANSIENT_HTTP_CODES:
            raise _TransientHttpError(e.resp, e.content) from e
        raise


def _user_error(user: dict, exception: Exception) -> dict:
    """Redacted per-user error: primaryEmail plus the API message, never the payload."""
    return {"primaryEmail": user["primaryEmail"], "error": str(exception)}


class GoogleDirectoryResource(ConfigurableResource):
    """Google Admin SDK Directory API resource.

    Authenticates as the service account itself, from a key file or Workload
    Identity, with no domain-wide delegation: the service account holds its own
    Workspace admin roles, so it cannot act as any other user. Wraps the Admin
    SDK Directory API v1 with paginated list helpers and batch mutation methods.

    Attributes:
        customer_id: Google Workspace customer ID (use ``"my_customer"`` for
            the primary domain).
        version: Directory API version. Defaults to ``"v1"``.
        max_results: Default page size for list operations. Defaults to 500.
        scopes: OAuth 2.0 scopes requested during authentication.
        service_account_file_path: Path to a service account JSON key file.
            If ``None``, Workload Identity (GCE/Cloud Run) is used instead.
        api_endpoint: Base URL of a credential-injecting proxy. When set, the
            client sends no credential and only the Directory client is built
            (``_identity`` is unset).
    """

    customer_id: str
    version: str = "v1"
    max_results: int = 500
    scopes: list[str] = [
        "https://www.googleapis.com/auth/admin.directory.user",
        "https://www.googleapis.com/auth/admin.directory.group",
        "https://www.googleapis.com/auth/admin.directory.rolemanagement",
        "https://www.googleapis.com/auth/admin.directory.orgunit",
        "https://www.googleapis.com/auth/cloud-identity.groups",
    ]
    service_account_file_path: str | None = None
    api_endpoint: str | None = None

    _resource: discovery.Resource = PrivateAttr()
    _identity: discovery.Resource = PrivateAttr()
    _log: DagsterLogManager = PrivateAttr()
    _exceptions: list[tuple] = PrivateAttr(default_factory=list)

    def setup_for_execution(self, context: InitResourceContext) -> None:
        """Initialize the Directory API client before asset execution.

        Selects one of two credential paths based on ``service_account_file_path``:

        - **Service account key file** (local dev): loads credentials from the
          JSON key file.
        - **Workload Identity** (GCE/Cloud Run): uses the instance's default
          service account with IAM-based signing to obtain scoped credentials
          without a key file on disk.

        Args:
            context: Dagster resource init context; provides the logger.
        """
        self._log = check.not_none(value=context.log)

        if self.api_endpoint is not None:
            self._resource = discovery.build(
                serviceName="admin",
                version=f"directory_{self.version}",
                credentials=AnonymousCredentials(),
                client_options={"api_endpoint": self.api_endpoint},
            )
            return

        if self.service_account_file_path is not None:
            credentials, _ = load_credentials_from_file(
                filename=self.service_account_file_path, scopes=self.scopes
            )
        else:
            # https://stackoverflow.com/a/57092533
            # https://github.com/GoogleCloudPlatform/professional-services/tree/main/examples/gce-to-adminsdk
            request = requests.Request()
            source_credentials, _ = default()

            source_credentials = check.inst(obj=source_credentials, ttype=Credentials)

            # Refresh the default credentials. This ensures that the information about
            # this account, notably the email, is populated.
            source_credentials.refresh(request)

            # Create OAuth 2.0 Service Account credentials using the IAM-based signer
            # and the bootstrap credential's service account email.
            credentials = service_account.Credentials(
                signer=Signer(
                    request=request,
                    credentials=source_credentials,
                    service_account_email=source_credentials.service_account_email,
                ),
                service_account_email=source_credentials.service_account_email,
                # trunk-ignore(bandit/B106)
                token_uri="https://accounts.google.com/o/oauth2/token",
                scopes=self.scopes,
            )

        self._resource = discovery.build(
            serviceName="admin",
            version=f"directory_{self.version}",
            credentials=credentials,
        )
        # Group memberships go through Cloud Identity: the service account is a
        # Manager of the groups it fills, so it needs no Groups admin privilege.
        self._identity = discovery.build(
            serviceName="cloudidentity", version="v1", credentials=credentials
        )

    def _list(self, api_name: str, **kwargs) -> list[dict]:
        """Paginate through all pages of a Directory API list endpoint.

        Each page request retries through googleapiclient's ``num_retries``.

        Args:
            api_name: Resource name on the Directory API client (e.g.
                ``"users"``, ``"groups"``).
            **kwargs: Forwarded to the API's ``list()`` call. ``response_data_key``
                (default: ``api_name``) and ``max_results`` (default:
                ``self.max_results``) are consumed locally.

        Returns:
            Flat list of all records across all pages.

        Raises:
            HttpError: If all retry attempts are exhausted.
        """
        data = []
        next_page_token = None

        response_data_key = kwargs.pop("response_data_key", api_name)
        max_results = kwargs.pop("max_results", self.max_results)

        while True:
            response = (
                getattr(self._resource, api_name)()
                .list(pageToken=next_page_token, maxResults=max_results, **kwargs)
                .execute(num_retries=_NUM_RETRIES)
            )

            next_page_token = response.get("nextPageToken")
            data.extend(response.get(response_data_key, []))

            self._log.debug(f"Retrieved {len(data)} records")

            if next_page_token is None:
                break

        return data

    def list_orgunits(
        self,
        org_unit_path: str | None = None,
        org_unit_type: str | None = None,
        customer_id: str | None = None,
        **kwargs,
    ) -> dict:
        """Retrieves a list of all organizational units for an account.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/orgunits/list)

        Args:
            org_unit_path: Full path or unique ID; returns children of that unit.
            org_unit_type: ``"all"`` or ``"children"`` (immediate only).
            customer_id: Defaults to ``self.customer_id``.

        Returns:
            OrgUnits response dict.

        Raises:
            HttpError: If the API request fails.
        """
        if customer_id is None:
            customer_id = self.customer_id

        return (
            # trunk-ignore(pyright/reportAttributeAccessIssue)
            self._resource.orgunits()
            .list(
                customerId=customer_id,
                orgUnitPath=org_unit_path,
                type=org_unit_type,
                **kwargs,
            )
            .execute()
        )

    def get_orgunit(
        self, org_unit_path: str, customer_id: str | None = None, **kwargs
    ) -> dict:
        """Retrieves an organizational unit.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/orgunits/get)

        Args:
            org_unit_path: Full path or unique ID of the org unit.
            customer_id: Defaults to ``self.customer_id``.

        Returns:
            OrganizationalUnit resource dict.

        Raises:
            HttpError: If the API request fails.
        """
        if customer_id is None:
            customer_id = self.customer_id

        return (
            # trunk-ignore(pyright/reportAttributeAccessIssue)
            self._resource.orgunits()
            .get(customerId=customer_id, orgUnitPath=org_unit_path, **kwargs)
            .execute()
        )

    def list_users(self, **kwargs) -> list[dict]:
        """Retrieves a paginated list of either deleted users or all users in a domain.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/users/list)

        Args:
            **kwargs: Forwarded to ``_list``. ``customer`` defaults to
                ``self.customer_id``.

        Returns:
            List of user resource dicts.

        Raises:
            HttpError: If all retry attempts are exhausted.
        """
        customer = kwargs.pop("customer", self.customer_id)
        return self._list(api_name="users", customer=customer, **kwargs)

    def get_user(self, user_key: str, **kwargs) -> dict:
        """Retrieves a user.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/users/get)

        Args:
            user_key: Primary email, alias, or unique user ID.

        Returns:
            User resource dict.

        Raises:
            HttpError: If the API request fails.
        """
        # trunk-ignore(pyright/reportAttributeAccessIssue)
        return self._resource.users().get(userKey=user_key, **kwargs).execute()

    def list_groups(self, **kwargs) -> list[dict]:
        """Retrieves all groups of a domain or of a user given a userKey.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/groups/list)

        Args:
            **kwargs: Forwarded to ``_list``. ``customer`` defaults to
                ``self.customer_id``. Page size defaults to 200 (API maximum).

        Returns:
            List of group resource dicts.

        Raises:
            HttpError: If all retry attempts are exhausted.
        """
        customer = kwargs.pop("customer", self.customer_id)
        max_results = kwargs.pop("max_results", 200)
        return self._list(
            api_name="groups",
            customer=customer,
            max_results=max_results,
            **kwargs,
        )

    def list_members(self, group_key: str, **kwargs) -> list[dict]:
        """Retrieves a paginated list of all members in a group.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/members/list)

        Args:
            group_key: Group email, alias, or unique ID.

        Returns:
            List of member resource dicts.

        Raises:
            HttpError: If all retry attempts are exhausted.
        """
        return self._list(api_name="members", groupKey=group_key, **kwargs)

    def list_group_memberships(self, group_key: str) -> list[dict]:
        """List every membership of a group through the Cloud Identity Groups API.

        Uses Cloud Identity rather than Directory ``members.list`` because the
        service account is a Manager of the group, not a Groups admin.

        https://cloud.google.com/identity/docs/reference/rest/v1/groups.memberships/list

        Args:
            group_key: Group email address.

        Returns:
            Membership dicts with ``name``, ``preferredMemberKey``, and
            ``roles``.

        Raises:
            HttpError: If the group lookup or a page fails after retries.
        """
        parent = (
            # trunk-ignore(pyright/reportAttributeAccessIssue)
            self._identity.groups()
            .lookup(groupKey_id=group_key)
            .execute(num_retries=_NUM_RETRIES)["name"]
        )

        memberships: list[dict] = []
        page_token = None

        while True:
            response = (
                # trunk-ignore(pyright/reportAttributeAccessIssue)
                self._identity.groups()
                .memberships()
                .list(parent=parent, pageSize=200, pageToken=page_token)
                .execute(num_retries=_NUM_RETRIES)
            )
            memberships.extend(response.get("memberships", []))
            page_token = response.get("nextPageToken")

            if not page_token:
                return memberships

    def insert_user(self, body: dict) -> dict:
        """Creates a user.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/users/insert)

        Args:
            body: User resource dict.

        Returns:
            Created user resource dict.

        Raises:
            HttpError: If the API request fails.
        """
        # trunk-ignore(pyright/reportAttributeAccessIssue)
        return self._resource.users().insert(body=body).execute()

    def update_user(self, user_key: str, body: dict) -> dict:
        """Updates a user.

        [API reference](https://developers.google.com/admin-sdk/directory/reference/rest/v1/users/update)

        Args:
            user_key: Primary email, alias, or unique user ID.
            body: User resource dict with the fields to update.

        Returns:
            Updated user resource dict.

        Raises:
            HttpError: If the API request fails.
        """
        # trunk-ignore(pyright/reportAttributeAccessIssue)
        return self._resource.users().update(userKey=user_key, body=body).execute()

    def callback(
        self, id: str, response: dict | None, exception: Exception | None
    ) -> None:
        """Callback for batch HTTP requests.

        Called once per request by the batch executor. Logs the response or
        exception; exceptions are appended to ``self._exceptions`` for later
        inspection by the caller. The list must be reset by the caller before
        each batch (not here — resetting in the callback would wipe earlier
        results within the same batch).

        Args:
            id: 1-based string index of the request within the batch.
            response: Response body dict; ``None`` when ``exception`` is set.
            exception: Raised exception; ``None`` on success.
        """
        if exception is not None:
            # WARNING, not exception: batch sub-request failures are retried by
            # _execute_batch_with_retry, so logging a traceback at ERROR here
            # would file false-positive GCP Error Reporting groups for transient
            # failures the retry layer recovers from.
            self._log.warning(msg=f"batch sub-request {id} failed: {exception}")
            self._exceptions.append((int(id) - 1, exception))
        else:
            self._log.info(
                msg=" ".join([f"{k}={v}" for k, v in check.not_none(response).items()])
            )

    def _execute_batch_with_retry(
        self,
        items: Sequence[dict],
        request_factory: Callable[[dict], object],
        service: discovery.Resource | None = None,
    ) -> list[tuple[dict, Exception]]:
        """Execute one batch, retrying only sub-requests that fail transiently.

        A ``BatchHttpRequest`` never raises for an individual sub-request
        failure — the result is delivered to :meth:`callback` and ``execute()``
        returns normally — so :func:`_execute_batch_envelope` retries only a
        failure of the whole batch envelope, not a per-sub-request 5xx.
        This helper adds sub-request-level retry: after each batch, sub-requests
        that failed with a transient code (429, 5xx) are re-submitted in a
        follow-up batch with exponential backoff, up to ``_MAX_BATCH_ATTEMPTS``
        total attempts. Already-succeeded sub-requests are not re-sent.

        Args:
            items: Resource dicts for the batch.
            request_factory: Builds the API request object for a single item.
            service: Root API client that builds the batch; it must be the
                client the requests come from. Defaults to the Directory client.

        Returns:
            ``(item, exception)`` for each sub-request that ultimately failed —
            either non-transient, or transient after exhausting retries.
        """
        pending = list(items)
        failures: list[tuple[dict, Exception]] = []

        for attempt in range(1, _MAX_BATCH_ATTEMPTS + 1):
            self._exceptions = []

            # trunk-ignore(pyright/reportAttributeAccessIssue)
            batch_request = (service or self._resource).new_batch_http_request(
                callback=self.callback
            )

            for item in pending:
                batch_request.add(request_factory(item))

            # Retries a transient failure of the whole batch envelope; individual
            # sub-request failures come back through self._exceptions below.
            _execute_batch_envelope(batch_request)

            if not self._exceptions:
                return failures

            retryable = []
            for ix, exc in self._exceptions:
                item = pending[ix]

                if (
                    attempt < _MAX_BATCH_ATTEMPTS
                    and isinstance(exc, errors.HttpError)
                    and exc.resp.status in _TRANSIENT_HTTP_CODES
                ):
                    retryable.append(item)
                else:
                    failures.append((item, exc))

            pending = retryable
            if not pending:
                break

            time.sleep(0.1 * 2 ** (attempt - 1))

        return failures

    def batch_insert_users(self, users: list[dict]) -> list[dict]:
        """Create multiple users in batches of 10.

        Respects the 10-users-per-domain-per-second API limit. Each batch — and
        each individual sub-request within it — is retried on transient errors
        (5xx, 429) with backoff.

        Like :meth:`batch_update_users`, and unlike ``batch_insert_members``
        (which returns error strings), this
        returns structured per-user errors. Callers use the returned emails to
        skip follow-on group membership for users that were not created (see
        ``members_for_created_users``), and the structured form keeps the create
        payload — which includes the password hash — out of logs and
        asset-check metadata.

        Args:
            users: User resource dicts to create.

        Returns:
            One ``{"primaryEmail": ..., "error": ...}`` dict per user whose
            creation ultimately failed (empty if all succeeded).
        """
        exceptions = []

        # You cannot create more than 10 users per domain per second using the
        # Directory API
        # developers.google.com/admin-sdk/directory/v1/limits#api-limits-and-quotas
        batches = list(batched(users, 10, strict=False))

        for i, batch in enumerate(batches):
            self._log.info(msg=f"Processing batch {i + 1}")

            failures = self._execute_batch_with_retry(
                items=batch,
                # trunk-ignore(pyright/reportAttributeAccessIssue)
                request_factory=lambda user: self._resource.users().insert(body=user),
            )

            exceptions.extend(
                _user_error(user=item, exception=e) for item, e in failures
            )

            if i < len(batches) - 1:
                time.sleep(1)

        return exceptions

    def _retry_update_user(self, user: dict) -> None:
        """Retry a single user update after a 409 conflict response."""
        self._log.info(msg=f"Retrying 409 conflict for {user['primaryEmail']}")

        time.sleep(1)

        # num_retries handles transient 5xx/429 within this attempt; a second 409
        # is deliberately not retried — it propagates as HttpError to the caller.
        # trunk-ignore(pyright/reportAttributeAccessIssue)
        self._resource.users().update(userKey=user["primaryEmail"], body=user).execute(
            num_retries=_NUM_RETRIES
        )

    def batch_update_users(self, users: list[dict]) -> list[dict]:
        """Update multiple users in batches of 40.

        Like :meth:`batch_insert_users` (and unlike the remaining batch helpers,
        which return error strings), this returns structured per-user errors:
        every update payload carries the password hash, and the structured form
        keeps it out of logs and asset-check metadata.

        Args:
            users: User resource dicts to update; each must include
                ``primaryEmail``.

        Returns:
            One ``{"primaryEmail": ..., "error": ...}`` dict per user whose
            update ultimately failed (empty if all succeeded).
        """
        exceptions = []

        # Queries per minute per user == 2400 (40/sec)
        batches = list(batched(users, 40, strict=False))

        for i, batch in enumerate(batches):
            self._log.info(msg=f"Processing batch {i + 1}")

            failures = self._execute_batch_with_retry(
                items=batch,
                request_factory=lambda user: (
                    # trunk-ignore(pyright/reportAttributeAccessIssue)
                    self._resource.users().update(
                        userKey=user["primaryEmail"], body=user
                    )
                ),
            )

            for user, e in failures:
                if isinstance(e, errors.HttpError) and e.resp.status == 409:
                    try:
                        self._retry_update_user(user)
                    except errors.HttpError as retry_e:
                        exceptions.append(_user_error(user=user, exception=retry_e))
                else:
                    exceptions.append(_user_error(user=user, exception=e))

            if i < len(batches) - 1:
                time.sleep(1)

        return exceptions

    def batch_insert_members(self, members: list[dict]) -> list[str]:
        """Add multiple members to groups in batches of 40.

        Calls the Cloud Identity Groups API (``groups.memberships.create``), not
        the Directory API, so the service account needs only to be a Manager of
        each group, not a Groups admin privilege. Each group's resource name is
        looked up once by email first. Each batch — and each individual
        sub-request within it — is retried on transient errors (5xx, 429) with
        backoff.

        https://cloud.google.com/identity/docs/reference/rest/v1/groups.memberships/create

        Args:
            members: Member resource dicts; each must include ``groupKey`` and
                ``email``.

        Returns:
            Error strings for any failed requests, including every member of a
            group whose lookup failed.
        """
        exceptions = []
        group_names = {}

        for group_key in {m["groupKey"] for m in members}:
            try:
                group_names[group_key] = (
                    # trunk-ignore(pyright/reportAttributeAccessIssue)
                    self._identity.groups()
                    .lookup(groupKey_id=group_key)
                    .execute(num_retries=_NUM_RETRIES)["name"]
                )
            except errors.HttpError as e:
                exceptions.extend(
                    f"{m} {e}" for m in members if m["groupKey"] == group_key
                )

        members = [m for m in members if m["groupKey"] in group_names]

        # Queries per minute per user == 2400 (40/sec)
        batches = list(batched(members, 40, strict=False))

        for i, batch in enumerate(batches):
            self._log.info(msg=f"Processing batch {i + 1}")

            failures = self._execute_batch_with_retry(
                items=batch,
                request_factory=lambda member: (
                    # trunk-ignore(pyright/reportAttributeAccessIssue)
                    self._identity.groups()
                    .memberships()
                    .create(
                        parent=group_names[member["groupKey"]],
                        body={
                            "preferredMemberKey": {"id": member["email"]},
                            "roles": [{"name": "MEMBER"}],
                        },
                    )
                ),
                service=self._identity,
            )

            exceptions.extend(f"{item} {e}" for item, e in failures)

            if i < len(batches) - 1:
                time.sleep(1)

        return exceptions

    def batch_delete_members(self, members: list[dict]) -> list[str]:
        """Remove group memberships in batches of 40.

        Calls the Cloud Identity Groups API (``groups.memberships.delete``),
        which a group Manager may call. Each batch, and each sub-request in it,
        is retried on transient errors.

        https://cloud.google.com/identity/docs/reference/rest/v1/groups.memberships/delete

        Args:
            members: Dicts carrying the membership resource ``name``.

        Returns:
            Error strings for any failed requests.
        """
        exceptions = []
        batches = list(batched(members, 40, strict=False))

        for i, batch in enumerate(batches):
            self._log.info(msg=f"Processing batch {i + 1}")

            failures = self._execute_batch_with_retry(
                items=batch,
                request_factory=lambda member: (
                    # trunk-ignore(pyright/reportAttributeAccessIssue)
                    self._identity.groups().memberships().delete(name=member["name"])
                ),
                service=self._identity,
            )

            exceptions.extend(f"{item} {e}" for item, e in failures)

            if i < len(batches) - 1:
                time.sleep(1)

        return exceptions


def members_for_created_users(
    users: list[dict], create_errors: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Build group-membership payloads for users whose creation did not fail.

    A user's group membership can only be added once the account exists, so a
    user whose ``batch_insert_users`` call failed must be excluded — otherwise
    the membership insert is guaranteed to fail with "resource not found".

    A user whose ``groupKey`` is null is excluded for a different reason: the
    extract resolves ``groupKey`` against the groups Google actually has, so
    null means the students group for that region does not exist. Attempting the
    add would fail with "404 Resource Not Found: groupKey" once per user, so the
    membership is skipped and reported once for the whole run instead.

    Args:
        users: The users passed to
            :meth:`GoogleDirectoryResource.batch_insert_users`.
        create_errors: The ``{"primaryEmail", "error"}`` dicts it returned for
            users whose creation ultimately failed.

    Returns:
        A two-tuple. The first element holds
        :meth:`GoogleDirectoryResource.batch_insert_members` payloads
        (``groupKey`` / ``email``) for created users
        whose ``groupKey`` resolved. The second holds at most one aggregated
        ``{"error", "count", "orgUnitPaths"}`` dict describing the created users
        whose group could not be resolved, and is empty when every group
        resolved.
    """
    failed_emails = {e["primaryEmail"] for e in create_errors}

    created = [u for u in users if u["primaryEmail"] not in failed_emails]

    members = [
        {
            "groupKey": u["groupKey"],
            "email": u["primaryEmail"],
        }
        for u in created
        if u["groupKey"] is not None
    ]

    unresolved = [u for u in created if u["groupKey"] is None]

    if not unresolved:
        return members, []

    count = len(unresolved)
    return members, [
        {
            "error": (
                f"{count} created {'user' if count == 1 else 'users'} "
                f"{'has' if count == 1 else 'have'} no resolvable students"
                " group; membership skipped"
            ),
            "count": count,
            "orgUnitPaths": sorted({u["orgUnitPath"] for u in unresolved}),
        }
    ]


class MemberRemovalLimitError(Exception):
    """A membership sync would remove too large a share of a group's members."""


def _is_removable(membership: dict) -> bool:
    """Return False for Owners, Managers, and service accounts.

    Removing the Dagster service account (a Manager) would lock the sync out of
    the group.
    """
    roles = {r["name"] for r in membership.get("roles", [])}
    email = membership["preferredMemberKey"]["id"].lower()
    return not (roles & {"OWNER", "MANAGER"}) and not email.endswith(
        ".gserviceaccount.com"
    )


def plan_member_changes(
    desired: dict[str, set[str]],
    current: dict[str, list[dict]],
    max_remove_fraction: float = 0.25,
) -> tuple[list[dict], list[dict]]:
    """Work out the membership adds and removes that make each group match.

    Emails compare case-insensitively. A group whose desired set is empty gets
    no removals: an empty set more likely means an upstream failure than a
    school with no staff. Owners, Managers, and service accounts are never
    removed.

    Args:
        desired: Group key to the member emails it should hold.
        current: Group key to its Cloud Identity membership dicts
            (``name``, ``preferredMemberKey.id``, ``roles``).
        max_remove_fraction: Largest share of a group's removable members one
            run may remove.

    Returns:
        A two-tuple ``(adds, removes)``. ``adds`` holds
        :meth:`GoogleDirectoryResource.batch_insert_members` payloads
        (``groupKey`` / ``email``); ``removes`` holds ``groupKey`` / ``email`` /
        ``name`` dicts. Both are sorted by group key, then email.

    Raises:
        MemberRemovalLimitError: If any group would lose more than
            ``max_remove_fraction`` of its removable members. Raised before the
            caller writes anything.
    """
    adds: list[dict] = []
    removes: list[dict] = []
    over_limit: list[str] = []

    for group_key, emails in desired.items():
        memberships = current.get(group_key, [])
        wanted = {e.lower() for e in emails}
        present = {mb["preferredMemberKey"]["id"].lower() for mb in memberships}

        adds.extend({"groupKey": group_key, "email": e} for e in wanted - present)

        if not wanted:
            continue

        removable = [mb for mb in memberships if _is_removable(mb)]
        group_removes = [
            {
                "groupKey": group_key,
                "email": mb["preferredMemberKey"]["id"].lower(),
                "name": mb["name"],
            }
            for mb in removable
            if mb["preferredMemberKey"]["id"].lower() not in wanted
        ]

        if group_removes and len(group_removes) > max_remove_fraction * len(removable):
            over_limit.append(f"{group_key} ({len(group_removes)}/{len(removable)})")

        removes.extend(group_removes)

    if over_limit:
        raise MemberRemovalLimitError(
            "Refusing to sync: removals over the limit for " + ", ".join(over_limit)
        )

    def by_group_email(d: dict) -> tuple[str, str]:
        return d["groupKey"], d["email"]

    return sorted(adds, key=by_group_email), sorted(removes, key=by_group_email)


def desired_members_from_rows(rows: list[dict]) -> dict[str, set[str]]:
    """Group roster rows into each group's desired member emails.

    Each group's role is scoped to one org unit, so a group key fed by two org
    units would give one school's staff access to another school's students.

    Args:
        rows: Dicts with ``group_key``, ``email`` and ``org_unit_path``.

    Returns:
        Group key to the member emails it should hold.

    Raises:
        ValueError: If a group key maps to more than one org unit path.
    """
    desired: dict[str, set[str]] = {}
    org_units: dict[str, set[str]] = {}

    for row in rows:
        desired.setdefault(row["group_key"], set()).add(row["email"])
        org_units.setdefault(row["group_key"], set()).add(row["org_unit_path"])

    collisions = sorted(k for k, v in org_units.items() if len(v) > 1)
    if collisions:
        raise ValueError(f"Group keys span more than one org unit: {collisions}")

    return desired


def unsynced_groups(group_emails: list[str], desired: dict[str, set[str]]) -> list[str]:
    """List ``rspw-*`` groups that the roster no longer feeds.

    The sync only visits groups in ``desired``, so a group whose slug changed
    or whose school left the roster keeps its members, and their admin role,
    until someone removes them.

    Args:
        group_emails: Email of every group in the domain.
        desired: Group key to the member emails it should hold.

    Returns:
        Sorted lowercased emails of ``rspw-*`` groups absent from ``desired``.
    """
    synced = {k.lower() for k in desired}

    return sorted(
        e.lower()
        for e in group_emails
        if e.lower().startswith("rspw-") and e.lower() not in synced
    )


def sync_group_members(
    google_directory: GoogleDirectoryResource,
    desired: dict[str, set[str]],
    max_remove_fraction: float = 0.25,
) -> tuple[list[dict], list[dict], list[str]]:
    """Make each group's members match ``desired``.

    A group whose memberships cannot be listed (for example, one not created
    yet) is reported and left alone; the other groups still sync. The removal
    limit is checked for every group before anything is written.

    Args:
        google_directory: Initialized resource.
        desired: Group key to the member emails it should hold.
        max_remove_fraction: Forwarded to :func:`plan_member_changes`.

    Returns:
        A three-tuple ``(adds, removes, errors)``.

    Raises:
        MemberRemovalLimitError: Propagated from :func:`plan_member_changes`.
    """
    errors_: list[str] = []
    current: dict[str, list[dict]] = {}

    for group_key in desired:
        try:
            current[group_key] = google_directory.list_group_memberships(group_key)
        except errors.HttpError as e:
            errors_.append(f"{group_key} {e}")

    adds, removes = plan_member_changes(
        {k: v for k, v in desired.items() if k in current},
        current,
        max_remove_fraction=max_remove_fraction,
    )

    if adds:
        errors_.extend(google_directory.batch_insert_members(adds))
    if removes:
        errors_.extend(google_directory.batch_delete_members(removes))

    return adds, removes, errors_
