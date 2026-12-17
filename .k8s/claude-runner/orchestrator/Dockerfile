# Orchestrator image for `claude self-hosted-runner orchestrator` (pilot). Build
# context is the repo root:
# docker build -f .k8s/claude-runner/orchestrator/Dockerfile .
# The hook shells out to kubectl; the Job template is baked in so the template
# the tests check is the one that runs.

# debian:bookworm-slim
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

# https://code.claude.com/docs/en/self-hosted-environments-deploy.md
# The orchestrator needs v2.1.328 or later. The checksum is linux-x64's entry in
# https://downloads.claude.ai/claude-code-releases/<version>/manifest.json
ARG CLAUDE_CODE_VERSION=2.1.345
ARG CLAUDE_CODE_SHA256=ae700e8ead0ca546017716bb07d708b13647de63e0cb9218eed14f3ec59139d6
# the checksum is the sha256 file dl.k8s.io publishes beside the binary,
# copied here so the build does not trust the host that serves the binary
ARG KUBECTL_VERSION=v1.38.0
ARG KUBECTL_SHA256=1926169e7cc6b4db41157ea544fb523ef2bf610602d2685839e5628fea9c6cdd

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# trunk-ignore(hadolint/DL3008): the base is pinned by digest
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://downloads.claude.ai/claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude" \
      -o /usr/local/bin/claude \
    && echo "${CLAUDE_CODE_SHA256}  /usr/local/bin/claude" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/claude

WORKDIR /tmp/kubectl
RUN curl -fsSLO "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    && echo "${KUBECTL_SHA256}  kubectl" | sha256sum -c - \
    && install -m 0755 kubectl /usr/local/bin/kubectl \
    && rm -rf /tmp/kubectl
WORKDIR /

# the orchestrator writes ~/.claude
RUN useradd --create-home --uid 1000 orchestrator

COPY --chmod=0555 .k8s/claude-runner/orchestrator/spawn-runner /etc/claude/hooks/spawn-runner
COPY --chmod=0444 .k8s/claude-runner/runner/job-template.yaml /etc/claude/job-template.yaml

USER 1000
WORKDIR /home/orchestrator

ENTRYPOINT ["claude"]
