# 콕알림 백엔드 이미지 (4단계: 배포)
# 비유: '이삿짐 상자' — 파이썬·패키지·코드를 한 상자에 넣어 어느 서버에서든 똑같이 돌아가게
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY monitor ./monitor
COPY frontend ./frontend
COPY docs ./docs

# 관리자 권한(root) 대신 일반 사용자로 실행 → 뚫려도 피해를 줄임
RUN useradd --create-home kokalim && mkdir -p /app/uploads && chown kokalim /app/uploads
USER kokalim

EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
