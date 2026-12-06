# todosmith in a container: the web app, its API and mcplate on port 8769, the list's folder mounted at /data.
#
# The list's folder is a git repository on the host; the container commits every change there and, if the
# repository has a remote, pushes with the key in the mounted ssh folder. See compose.yaml.

FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv

# git for the commits, ssh for pushing them to a remote (a NAS, a private GitHub repository), tzdata for the day
# stamped on done items (set TZ). The list's folder belongs to the host's user, not to the container's: git would
# refuse it as "dubious ownership" without the safe.directory line.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*' \
    && useradd --uid 1000 --create-home --shell /usr/sbin/nologin todosmith

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    TODOSMITH_DATA=/data \
    TODOSMITH_PORT=8769

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

RUN mkdir -p /data && chown todosmith:todosmith /data
USER todosmith

# The port comes from TODOSMITH_PORT, for `serve` and the health check alike. /healthz answers 503 while the list
# can't be read, which makes the container unhealthy.
EXPOSE 8769
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"TODOSMITH_PORT\"]}/healthz', timeout=4)"]

ENTRYPOINT ["todosmith"]
CMD ["serve", "--host", "0.0.0.0"]
