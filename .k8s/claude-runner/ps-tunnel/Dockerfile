# https://hub.docker.com/_/debian
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

# trunk-ignore(hadolint/DL3008): Debian drops superseded versions, so a pin breaks the build
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-client sshpass \
    && rm -rf /var/lib/apt/lists/*

# ssh refuses to run for a UID with no passwd entry
RUN groupadd -g 10001 tunnel \
    && useradd -M -d /nonexistent -s /usr/sbin/nologin -u 10001 -g tunnel tunnel

COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh

USER 10001:10001
EXPOSE 1521

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
