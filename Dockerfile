FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONWARNINGS=ignore::SyntaxWarning \
    HOME=/tmp \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

ARG MODEL_URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
RUN mkdir -p /models \
 && curl -fsSL -o /models/kokoro-v1.0.onnx "$MODEL_URL/kokoro-v1.0.onnx" \
 && curl -fsSL -o /models/voices-v1.0.bin "$MODEL_URL/voices-v1.0.bin" \
 && chmod -R a+r /models

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

COPY app/ /app/

ENV BOOKS_DIR=/books \
    OUTPUT_DIR=/data/output \
    MODEL_FILE=/models/kokoro-v1.0.onnx \
    VOICES_FILE=/models/voices-v1.0.bin

ENTRYPOINT ["python", "/app/audiobook.py"]
