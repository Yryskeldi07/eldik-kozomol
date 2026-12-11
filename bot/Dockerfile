# ИШЕНИМ — Telegram Bot
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY bot/requirements.txt ./requirements.txt

RUN pip install --no-cache-dir --disable-pip-version-check -r ./requirements.txt

COPY bot/main.py ./main.py

# Запуск без прав root
RUN addgroup --system bot && adduser --system --ingroup bot bot \
    && chown -R bot:bot /app

USER bot

STOPSIGNAL SIGTERM

CMD ["python", "-u", "main.py"]