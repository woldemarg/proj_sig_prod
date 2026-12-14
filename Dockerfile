# One image per service: docker build --build-arg PACKAGE=<workspace package> -t <name> .
# The model image holds both model processes, two packages with their model extras (11 §2.1, PL-96):
#   --build-arg PACKAGE="ig-llm-gateway ig-entity" --build-arg EXTRAS="local model"
# The command comes from Compose (python -m <module>); the container runs as a non-root user and suits a read-only
# root file system. A build downloads wheels from the lock, kept in a cache across builds, and never a model.
FROM python:3.12.16-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY . .
ARG PACKAGE
ARG EXTRAS=""
RUN --mount=type=cache,target=/root/.cache/uv \
    test -n "$PACKAGE" && uv sync --locked --no-dev --no-editable \
    $(for p in $PACKAGE; do echo --package "$p"; done) $(for e in $EXTRAS; do echo --extra "$e"; done)

FROM python:3.12.16-slim-trixie
# A new named volume takes the owner of the directory it is mounted on: the uploads' and the model files' (11 §5.4).
RUN useradd --system --uid 10001 --no-create-home app \
    && install -d -o app /var/lib/insightgraph/blobs /var/lib/insightgraph/models
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# The latent engine's results depend on the BLAS thread count and kernel: one thread (OpenBLAS caps any larger count
# at the cores present) and the Haswell kernels (also on AVX-512 machines). docs/reports/stage0-parity-spike.md
# Every service image gets them; only graph computes with BLAS.
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_CORETYPE=Haswell
USER app
WORKDIR /app
