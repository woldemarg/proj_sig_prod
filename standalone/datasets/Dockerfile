# The datasets service's image, on the parser's Python. The parser's repository is private, so its wheel is built on the
# host first, with the host's own access, and no credential enters the build:
#   uvx --python 3.14 pip wheel --no-deps --wheel-dir wheels "git+https://github.com/a1-team-gh/knowledge-extraction@v0.5.1"
# Everything else comes from the lock. The models are mounted, never downloaded.
FROM python:3.14.10-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-install-package knowledge-extraction
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --no-deps wheels/knowledge_extraction-0.5.1-*.whl .

FROM python:3.14.10-slim-trixie
# The models are mounted where the libraries look for them; EasyOCR also wants a folder of its own beside its models.
RUN useradd --system --uid 10001 --home-dir /home/app app \
    && install -d -o app /home/app /home/app/.cache /home/app/.EasyOCR /home/app/.EasyOCR/user_network
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/home/app
USER app
CMD ["python", "-m", "ig_datasets"]
