# https://hub.docker.com/_/debian
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# no_configuration: skip the package's default mdb database; slapd runs only
# the rendered back-ldap config. ca-certificates: AD's certificate is
# publicly issued, so the system bundle verifies it, as certifi does for prod.
# trunk-ignore(hadolint/DL3008): Debian drops superseded versions, so a pin breaks the build
RUN echo "slapd slapd/no_configuration boolean true" | debconf-set-selections \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates slapd \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g 10001 ldapproxy \
    && useradd -M -d /nonexistent -s /usr/sbin/nologin -u 10001 -g ldapproxy ldapproxy

COPY slapd.conf.tpl /usr/local/share/ldap-proxy/slapd.conf.tpl
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh

USER 10001:10001
EXPOSE 1389

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
