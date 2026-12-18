# Build from repo root:  docker build -f ai-engine/Dockerfile .
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/srv/ai-engine:/srv
COPY ai-engine/requirements.txt ai-engine/requirements.txt
RUN pip install --no-cache-dir -r ai-engine/requirements.txt
COPY ai-engine ai-engine
COPY workers workers
COPY shared shared
RUN useradd -m app && mkdir -p /srv/ai-engine/data && chown -R app /srv/ai-engine/data
USER app
WORKDIR /srv/ai-engine
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
