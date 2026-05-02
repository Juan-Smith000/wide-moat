FROM python:3.11-slim

WORKDIR /app

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Create results directory
RUN mkdir -p /app/results

# Default: run once and exit (for Lambda / Cloud Run)
# Override CMD to use scheduler.py for persistent/scheduled runs
ENV RUN_ONCE=1
ENV SAVE_DIR=/app/results
ENV SCANNER_OUTPUT_FORMAT=json

CMD ["python", "scheduler.py", "--once"]
