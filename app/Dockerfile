FROM python:3.12-slim

ARG APP_VERSION=v1
ENV APP_VERSION=${APP_VERSION}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY static ./static

# non-root user; /data PVC mount hoga
RUN useradd -u 1000 -m appuser && mkdir -p /data && chown appuser /data
USER 1000

EXPOSE 5000
# 1 worker + threads => "requests" counter poore pod ka ek hi rahe
CMD ["gunicorn", "-b", "0.0.0.0:5000", "-w", "1", "--threads", "8", "--timeout", "60", "app:app"]
