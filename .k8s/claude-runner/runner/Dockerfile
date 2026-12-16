# Runner image for `claude self-hosted-runner` (pilot). Build context is the repo
# root: docker build -f .k8s/claude-runner/runner/Dockerfile .
# The checkout and .dbt/profiles.yml are not baked in: the runner clones the repo
# into /workspaces/teamster at session time.

# https://docs.astral.sh/uv/guides/integration/docker/
# named stage so Dependabot's docker ecosystem can bump the pin
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS uv

# same base as .devcontainer/devcontainer.json
FROM mcr.microsoft.com/devcontainers/python:3.14@sha256:80dc8003934b4b734ae187a979a357a1985bf95e2ea2ec23ae39006679e5882f

# https://code.claude.com/docs/en/self-hosted-environments-deploy.md
# The runner needs v2.1.328 or later.
ARG CLAUDE_CODE_VERSION=2.1.345

ENV DBT_ENGINE_SEND_ANONYMOUS_USAGE_STATS=false \
    DBT_PROFILES_DIR=/workspaces/teamster/.dbt \
    PATH=/opt/teamster-venv/bin:${PATH} \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/teamster-venv \
    UV_PYTHON_DOWNLOADS=never

USER root

# sessions get no root: no sudo, and no op, gcloud, or gh in this image
RUN rm -f /etc/sudoers.d/* \
    && apt-get purge -y sudo \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://downloads.claude.ai/claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude" \
      -o /usr/local/bin/claude \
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

# dbt packages: deps run in a copy at the real checkout path so local-package
# symlinks resolve there, then are made absolute (dbt writes them relative). Each project's packages move to a root-owned,
# read-only /opt/dbt-packages/<project>; the wrapper links them into the session
# checkout. Needs github.com and hub.getdbt.com at build time only.
COPY src/dbt /workspaces/teamster/src/dbt
# trunk-ignore(hadolint/DL3003): dbt deps must run inside each project folder
RUN set -eux; \
    mkdir /opt/dbt-packages; \
    for dir in /workspaces/teamster/src/dbt/*/; do \
      [ -f "${dir}packages.yml" ] || continue; \
      (cd "${dir}" && dbt deps); \
      find "${dir}dbt_packages" -maxdepth 1 -type l \
        -exec sh -c 'ln -sfn "$(readlink -f "$1")" "$1"' _ {} \; ; \
      mv "${dir}dbt_packages" "/opt/dbt-packages/$(basename "${dir}")"; \
    done; \
    chmod -R a-w /opt/dbt-packages; \
    rm -rf /workspaces/teamster

COPY --chmod=0755 .k8s/claude-runner/runner/session-wrapper.sh /usr/local/bin/claude-session-wrapper

# trunk-ignore(hadolint/DL3066): the wrapper and Job template name the user
USER vscode
WORKDIR /workspaces

ENTRYPOINT ["claude"]
