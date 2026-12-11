FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt ./backend-requirements.txt
COPY bot/requirements.txt ./bot-requirements.txt

RUN pip install --no-cache-dir --disable-pip-version-check \
    -r backend-requirements.txt \
    -r bot-requirements.txt

COPY backend/app ./app
COPY bot ./bot
COPY web ./web

RUN mkdir -p /app/uploads

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]