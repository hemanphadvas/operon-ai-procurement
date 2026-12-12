# Backend only. Build from the repo root:  docker build -t operon-backend backend
# Run:  docker run -p 8001:8001 --env-file backend/.env operon-backend
ARG BASE=python:3.12-slim
FROM ${BASE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8001
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8001'),timeout=4)"
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT}"]
