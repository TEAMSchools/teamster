from dagster import ConfigurableResource, InitResourceContext
from ldap3 import ALL, NTLM, Connection, Server
from pydantic import Field, PrivateAttr


class LdapResource(ConfigurableResource):
    host: str
    port: str
    user: str | None = None
    password: str | None = Field(default=None, repr=False)
    use_ssl: bool = True

    _server: Server = PrivateAttr()
    _connection: Connection = PrivateAttr()

    def setup_for_execution(self, context: InitResourceContext) -> None:
        self._server = Server(
            host=self.host, port=int(self.port), use_ssl=self.use_ssl, get_info=ALL
        )
        # No user: bind anonymously (the runner's proxy holds the credentials).
        self._connection = Connection(
            server=self._server,
            user=self.user,
            password=self.password,
            **({"authentication": NTLM} if self.user else {}),
        )

        self._connection.bind()
