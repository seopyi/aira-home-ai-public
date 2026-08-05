FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Seoul

WORKDIR /app

COPY apps/server/requirements.txt /tmp/requirements-server.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /tmp/requirements-server.txt

COPY apps /app/apps
COPY aria_core /app/aria_core
COPY tools /app/tools

EXPOSE 8000

CMD ["python", "-m", "apps.server.docker_entrypoint"]
