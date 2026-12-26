# syntax=docker/dockerfile:1
FROM python:3.13-slim-bookworm

# uv is only needed to install the locked serving dependencies at build time.
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install only the serving dependencies (no notebook/test tools), exactly as locked.
# The uv cache lives in a BuildKit cache mount, so it never ends up in the image layer.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY common.py predict.py app.py model.bin model_metadata.json ./
COPY static ./static

# Run as an unprivileged user. The application only reads /app at runtime, so no
# ownership change is needed (and chowning the virtual environment would create
# a large extra image layer for no benefit).
USER 10001:10001

EXPOSE 9696
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9696"]
