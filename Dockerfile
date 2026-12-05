# The app in one image: the backend, the built app and the Claude CLI that the Agent SDK bundles.
# Build: docker build -t run .   (compose.yml builds it with `docker compose up -d --build`)

# The Node version of .node-version.
FROM node:24.18.1-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
COPY web/package.json web/
RUN npm ci
COPY web/ web/
RUN npm -w web run build

# The Python version of .python-version and the uv version that CI pins.
FROM python:3.13-slim-trixie AS python
COPY --from=ghcr.io/astral-sh/uv:0.11.18 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable

# The same base as the python stage, so that the links of the virtual environment resolve.
FROM python:3.13-slim-trixie
ARG RUN_UID=1000
ARG RUN_GID=1000
RUN groupadd -g "$RUN_GID" run && useradd -m -d /home/run -u "$RUN_UID" -g run run
COPY --from=python /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web
# The SDK's own CLI, so that its version stays locked by uv.lock. The build fails if it moves.
RUN ln -s /app/.venv/lib/python3.13/site-packages/claude_agent_sdk/_bundled/claude \
        /usr/local/bin/claude \
    && test -x /usr/local/bin/claude \
    && mkdir -p /data /claude \
    && chown run:run /data /claude
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HOME=/home/run \
    RUN_DATABASE_URL=sqlite:////data/run.db \
    RUN_GARMIN_TOKEN_CACHE=/data/garmin-token.json \
    RUN_CLAUDE_DIR=/data/claude \
    RUN_WEB_DIR=/app/web \
    RUN_CLAUDE_CLI=/usr/local/bin/claude \
    CLAUDE_CONFIG_DIR=/claude \
    DISABLE_AUTOUPDATER=1
USER run
WORKDIR /data
EXPOSE 8000
CMD ["uvicorn", "--factory", "run_app.app:build_app", "--host", "0.0.0.0", "--port", "8000"]
