FROM python:3.11-slim

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev git curl \
    && rm -rf /var/lib/apt/lists/*

# Non-root user
RUN groupadd -r appuser && useradd -r -g appuser -m appuser

WORKDIR /app

ENV PYTHONPATH=/app

# Install Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Ownership
RUN chown -R appuser:appuser /app && chmod +x /app/start.sh

USER appuser

EXPOSE 8000

CMD ["/bin/bash", "/app/start.sh"]
