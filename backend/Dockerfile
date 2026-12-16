# Hugging Face Spaces (Docker SDK) image for the Gulmarg backend.
# The Space expects the app on port 7860.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY engine.py main.py ./
COPY artifacts ./artifacts

# Run as an unprivileged user (Hugging Face Spaces recommendation).
RUN useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 7860

# One worker: the engine loads ~10 s of arrays and the model once and holds no
# per-user state, so a single process is enough for this demonstrator.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
