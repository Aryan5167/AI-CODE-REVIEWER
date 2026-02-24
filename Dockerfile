FROM python:3.12-slim

# Install system dependencies needed by tree-sitter and asyncpg
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer cached until requirements change)
COPY requirements/dev.txt requirements/dev.txt
RUN pip install --no-cache-dir -r requirements/dev.txt

# Copy application code
COPY src/ src/
COPY alembic/ alembic/
COPY alembic.ini .

# Railway injects PORT at runtime; default to 8000 if not set
ENV PORT=8000

EXPOSE $PORT

CMD uvicorn src.main:app --host 0.0.0.0 --port $PORT
