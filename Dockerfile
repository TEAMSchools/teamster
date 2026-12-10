# https://docs.astral.sh/uv/guides/integration/docker/
# named stage so Dependabot's docker ecosystem can bump the pin
FROM ghcr.io/astral-sh/uv:0.13.14 AS uv

# https://hub.docker.com/_/python
FROM python:3.14-slim
ARG CODE_LOCATION

# set container envs
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/app/.venv/bin:${PATH}"
ENV UV_LINK_MODE=copy
ENV UV_COMPILE_BYTECODE=1
ENV UV_NO_CACHE=1
ENV DBT_ENGINE_SEND_ANONYMOUS_USAGE_STATS=false

# dbt deps clones the dagster dbt package with git
# trunk-ignore(hadolint/DL3008): Debian drops superseded versions, so a pin breaks the build
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# create non-root user
RUN groupadd -g 1234 teamster \
    && useradd -m -u 1234 -g teamster teamster

# switch to the non-root user
USER 1234:1234

# set workdir
WORKDIR /app

# install uv
COPY --from=uv /uv /bin/

# copy & install python deps
COPY --chown=1234:1234 uv.lock pyproject.toml /app/
RUN uv sync --frozen --no-dev --no-install-project --no-editable

# dbt downloads its BigQuery driver on first connect; bake it in so runs need no
# download. install-drivers fetches every warehouse's driver, so keep only ours.
RUN dbt system install-drivers \
    && find "${HOME}/.cache/com.getdbt/adbc" -name 'libadbc_driver_*' \
    ! -name 'libadbc_driver_bigquery-*' -delete

# copy & install dagster project
COPY --chown=1234:1234 src/teamster/ /app/src/teamster/
RUN uv sync --frozen --no-dev --no-editable

# copy & install dbt project
COPY --chown=1234:1234 src/dbt/ /app/src/dbt/
# the import fills the dbt selection cache next to the manifest, so pods skip
# dbt list (src/teamster/libraries/dbt/selection_cache.py)
RUN dagster-dbt project prepare-and-package \
    --file "src/teamster/code_locations/${CODE_LOCATION}/__init__.py" \
    && python -c "import teamster.code_locations.${CODE_LOCATION}.dbt.assets"
