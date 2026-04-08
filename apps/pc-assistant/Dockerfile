FROM python:3.11-slim

WORKDIR /app

# 시스템 의존성
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# requirements만 먼저 복사 → 코드 변경 시 pip 캐시 재사용
COPY requirements/base.txt requirements/base.txt
COPY requirements/docker.txt requirements/docker.txt

RUN pip install --no-cache-dir -r requirements/docker.txt

# 소스 복사
COPY . .

EXPOSE 8000

CMD ["uvicorn", "web_app:app", "--host", "0.0.0.0", "--port", "8000"]
