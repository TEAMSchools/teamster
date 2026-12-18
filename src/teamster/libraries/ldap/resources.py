import ssl

import certifi
from dagster import ConfigurableResource, InitResourceContext
from ldap3 import ALL, NTLM, Connection, Server, Tls
from pydantic import Field, PrivateAttr


class LdapResource(ConfigurableResource):
    host: str
    port: str
    user: str | None = None
    password: str | None = Field(default=None, repr=False)
    use_ssl: bool = True
    # A DNS name on the AD certificate. ldap3 matches only DNS names, so a host
    # given as an IP needs this or the handshake fails.
    server_name: str | None = None

    _server: Server = PrivateAttr()
    _connection: Connection = PrivateAttr()

    def setup_for_execution(self, context: InitResourceContext) -> None:
        tls = None
        if self.use_ssl:
            # AD presents a publicly issued certificate, so certifi's bundle trusts it
            tls = Tls(
                validate=ssl.CERT_REQUIRED,
                ca_certs_file=certifi.where(),
                valid_names=[self.server_name] if self.server_name else None,
            )

        self._server = Server(
            host=self.host,
            port=int(self.port),
            use_ssl=self.use_ssl,
            tls=tls,
            get_info=ALL,
        )
        # No user: bind anonymously (the runner's proxy holds the credentials).
        self._connection = Connection(
            server=self._server,
            user=self.user,
            password=self.password,
            authentication=NTLM if self.user else None,
        )

        self._connection.bind()
