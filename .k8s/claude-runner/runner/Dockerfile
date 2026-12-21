# Runner image for `claude self-hosted-runner` (pilot). Build context is the repo
# root: docker build -f .k8s/claude-runner/runner/Dockerfile .
# /workspaces/teamster is a full clone of the repo (see below); a session checks
# out its branch there.

# https://docs.astral.sh/uv/guides/integration/docker/
# named stage so Dependabot's docker ecosystem can bump the pin
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS uv

# same base as .devcontainer/devcontainer.json
FROM mcr.microsoft.com/devcontainers/python:3.14@sha256:80dc8003934b4b734ae187a979a357a1985bf95e2ea2ec23ae39006679e5882f

# https://code.claude.com/docs/en/self-hosted-environments-deploy.md
# The runner needs v2.1.328 or later.
ARG CLAUDE_CODE_VERSION=2.1.345
# linux-x64's entry in
# https://downloads.claude.ai/claude-code-releases/<version>/manifest.json
ARG CLAUDE_CODE_SHA256=ae700e8ead0ca546017716bb07d708b13647de63e0cb9218eed14f3ec59139d6

# The session's egress allows no dbt host, so dbt must not send usage stats or
# check for updates; either call hangs until it times out. Both stats names are
# set: a session showed the pair works, not which name dbt reads.
ENV DBT_DISABLE_VERSION_CHECK=true \
    DBT_ENGINE_SEND_ANONYMOUS_USAGE_STATS=false \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false \
    DBT_PROFILES_DIR=/workspaces/teamster/.dbt \
    PATH=/opt/teamster-venv/bin:${PATH} \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/teamster-venv \
    UV_PYTHON_DOWNLOADS=never

USER root

# sessions get no root: no sudo, and no op, gcloud, or gh in this image. sudo's
# pre-removal script refuses when root has no password unless SUDO_FORCE_REMOVE
# is set, so the build would otherwise fail here.
RUN rm -f /etc/sudoers.d/* \
    && SUDO_FORCE_REMOVE=yes apt-get purge -y sudo \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/* \
    && ! command -v sudo

# trunk-ignore(hadolint/DL4006): the pipe ends in sha256sum, whose status is the check
RUN curl -fsSL "https://downloads.claude.ai/claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude" \
      -o /usr/local/bin/claude \
    && echo "${CLAUDE_CODE_SHA256}  /usr/local/bin/claude" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/claude

# the Anthropic git proxy replaces ~/.gitconfig, so identity lives in system config
RUN git config --system user.name "Claude" \
    && git config --system user.email "noreply@anthropic.com" \
    && git config --system --add safe.directory '*'

COPY --from=uv /uv /uvx /usr/local/bin/

# writable by the session user: the checkout, the runner's work dir, and the venv
RUN install -d -o vscode -g vscode /workspaces /var/lib/claude-runner /opt/teamster-venv /tmp/venv-build

# the venv lives outside the checkout, so it is prebuilt here
USER vscode
WORKDIR /tmp/venv-build
COPY --chown=vscode:vscode pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# dbt downloads its BigQuery driver on first connect, from a host the session
# cannot reach; bake it into the session user's cache. install-drivers fetches
# every warehouse's driver, so keep only ours (as in the root Dockerfile).
RUN dbt system install-drivers \
    && find "${HOME}/.cache/com.getdbt/adbc" -name 'libadbc_driver_*' \
    ! -name 'libadbc_driver_bigquery-*' -delete

USER root
WORKDIR /
RUN rm -rf /tmp/venv-build

# managed settings: root-owned, so the session user cannot edit them. The script
# runs from the repo root.
WORKDIR /tmp/managed
COPY .claude/managed .claude/managed
COPY .claude/hooks/check-sensitive.sh .claude/hooks/check-output.sh .claude/hooks/
COPY scripts/install-claude-managed-settings.sh scripts/
RUN bash scripts/install-claude-managed-settings.sh
WORKDIR /
RUN rm -rf /tmp/managed

# dbt packages: deps run in a scratch copy of the build's own source, then local
# package links are made absolute at the real checkout path (dbt writes them
# relative). Each project's packages move to a root-owned, read-only
# /opt/dbt-packages/<project>; the wrapper links them into the session checkout.
# Needs github.com and hub.getdbt.com at build time only.
COPY src/dbt /tmp/teamster-build/src/dbt
# trunk-ignore(hadolint/DL3003): dbt deps must run inside each project folder
RUN set -eux; \
    mkdir /opt/dbt-packages; \
    for dir in /tmp/teamster-build/src/dbt/*/; do \
      [ -f "${dir}packages.yml" ] || continue; \
      (cd "${dir}" && dbt deps); \
      find "${dir}dbt_packages" -maxdepth 1 -type l \
        -exec sh -c 'ln -sfn "$(readlink -f "$1" | sed "s#^/tmp/teamster-build#/workspaces/teamster#")" "$1"' _ {} \; ; \
      mv "${dir}dbt_packages" "/opt/dbt-packages/$(basename "${dir}")"; \
    done; \
    test -d /opt/dbt-packages/kipptaf; \
    chmod -R a-w /opt/dbt-packages; \
    rm -rf /tmp/teamster-build

# The runner's --repository-folder needs an existing clone, owned by the runner
# user, with an origin remote (self-hosted deploy docs, "Reuse a pre-warmed
# checkout"). Full history, so a session can check out any branch.
RUN git clone https://github.com/TEAMSchools/teamster.git /workspaces/teamster \
    && chown -R vscode:vscode /workspaces/teamster

COPY --chmod=0755 .k8s/claude-runner/runner/session-wrapper.sh /usr/local/bin/claude-session-wrapper

# User settings, seeded into every session with ~/.claude (self-hosted
# configuration docs): a Stop hook that tells the session to commit and push
# after each turn (a released session's workspace is deleted, and
# --push-outcome-on-release is off), and the repo's MCP servers turned off,
# since the runner's egress reaches none of them.
RUN install -d -o vscode -g vscode /home/vscode/.claude /home/vscode/.claude/hooks
COPY --chown=vscode:vscode .k8s/claude-runner/runner/user-settings.json /home/vscode/.claude/settings.json
COPY --chown=vscode:vscode --chmod=0755 .k8s/claude-runner/runner/stop-hook-nudge.sh /home/vscode/.claude/hooks/stop-hook-nudge.sh

# trunk-ignore(hadolint/DL3066): the wrapper and Job template name the user
USER vscode
WORKDIR /workspaces

ENTRYPOINT ["claude"]
