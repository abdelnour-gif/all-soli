FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt "psycopg[binary]>=3.1"
COPY backend ./backend
COPY frontend ./frontend
RUN mkdir -p data && useradd -m dzi && chown -R dzi /app
USER dzi
WORKDIR /app/backend
EXPOSE 8000
# --proxy-headers: real client IPs behind nginx/Traefik (rate limits are per IP)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
