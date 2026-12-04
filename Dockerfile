# One image per service: docker build --build-arg PACKAGE=<workspace package> -t <name> .
# The command comes from Compose (python -m <module>); the container runs as a non-root user and suits a read-only
# root file system.
FROM python:3.12.16-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY . .
ARG PACKAGE
RUN --mount=type=cache,target=/root/.cache/uv \
    test -n "$PACKAGE" && uv sync --locked --no-dev --no-editable --package "$PACKAGE"

FROM python:3.12.16-slim-trixie
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER app
WORKDIR /app
