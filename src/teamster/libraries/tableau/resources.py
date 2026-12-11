from dagster import ConfigurableResource, InitResourceContext
from pydantic import Field, PrivateAttr
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout
from tableauserverclient.models.tableau_auth import PersonalAccessTokenAuth
from tableauserverclient.server.endpoint.exceptions import (
    FailedSignInError,
    InternalServerError,
)
from tableauserverclient.server.server import Server
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)


class StaleSessionError(Exception):
    """Tableau rejected the session it issued a moment earlier."""


class TableauServerResource(ConfigurableResource):
    server_address: str
    token_name: str
    personal_access_token: str = Field(repr=False)
    site_id: str
    api_version: str = "3.25"

    _server: Server = PrivateAttr()

    def setup_for_execution(self, context: InitResourceContext) -> None:
        self._server = Server(server_address=self.server_address)
        self._server.version = self.api_version

        self._sign_in()

    @retry(
        retry=retry_if_exception_type(
            (RequestsConnectionError, Timeout, InternalServerError, StaleSessionError)
        ),
        stop=stop_after_attempt(5),
        wait=wait_exponential_jitter(multiplier=2, max=60),
        reraise=True,
    )
    def _sign_in(self) -> None:
        """Sign in to Tableau Server with the PAT, retrying transient faults.

        Regression for prod run 136d2259: the server dropped the TCP connection
        mid-TLS-handshake during sign-in, raising a
        ``requests.exceptions.ConnectionError``. Resource init has no other retry
        layer, so a single blip failed the step and the run.

        ``tableauserverclient`` raises its own errors, not ``requests.HTTPError``:
        a 5xx becomes ``InternalServerError`` (transient, retried alongside the
        transport-level ``ConnectionError`` / ``Timeout``), while a
        ``FailedSignInError`` (401) or ``ServerResponseError`` (other 4xx) is a
        deterministic credential/request failure left to fail fast.

        Regression for prod runs afa747ef, 1de7236e, dd451efd: sign-in succeeded
        and the first request 0.2-0.4s later returned ``401002``. A fresh sign-in
        always recovered, so a self-lookup probes the new session and a rejected
        probe (``StaleSessionError``) re-enters the same retry loop.
        """
        self._server.auth.sign_in(
            PersonalAccessTokenAuth(
                token_name=self.token_name,
                personal_access_token=self.personal_access_token,
                site_id=self.site_id,
            )
        )

        try:
            self._server.users.get_by_id(self._server.user_id)
        except FailedSignInError as e:
            raise StaleSessionError(str(e)) from e
