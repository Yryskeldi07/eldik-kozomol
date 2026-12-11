# ИШЕНИМ — Backend API
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Установка зависимостей
COPY backend/requirements.txt ./requirements.txt

RUN pip install --no-cache-dir --disable-pip-version-check \
    -r requirements.txt

# Копирование backend
COPY backend/app ./app

# Копирование публичного сайта и ресурсов
COPY web ./web

# Каталог для загружаемых файлов
RUN mkdir -p /app/uploads

EXPOSE 8000

# Поддержка динамического порта Hostless
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]