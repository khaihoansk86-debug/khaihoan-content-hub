# syntax=docker/dockerfile:1
# =============================================================================
# Khải Hoàn Content Hub — Multi-Stage Docker Build (24/7 Xeon Windows / Linux)
#   - target `tunnel`: Cloudflare HTTPS Tunnel (auto Named Tunnel OR Quick Tunnel)
#   - target `hub` (default): Content Hub MCP + Dashboard + 60s Auto-Scheduler
# =============================================================================

FROM cloudflare/cloudflared:latest AS cloudflared_bin

FROM alpine:3.20 AS tunnel
RUN apk add --no-cache ca-certificates tzdata
ENV TZ=Asia/Ho_Chi_Minh
COPY --from=cloudflared_bin /usr/local/bin/cloudflared /usr/local/bin/cloudflared
ENTRYPOINT ["/bin/sh", "-c", "if [ -n \"$CLOUDFLARE_TUNNEL_TOKEN\" ]; then echo '[Cloudflare] Starting Named Tunnel (Fixed Domain)...'; exec cloudflared tunnel --no-autoupdate --protocol http2 run --token \"$CLOUDFLARE_TUNNEL_TOKEN\"; else echo '[Cloudflare] CLOUDFLARE_TUNNEL_TOKEN empty -> Starting Quick Tunnel...'; exec cloudflared tunnel --no-autoupdate --protocol http2 --url http://content-hub:8896; fi"]

FROM python:3.12-slim AS hub
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Ho_Chi_Minh \
    CONTENT_HUB_HOST=0.0.0.0 \
    CONTENT_HUB_PORT=8896 \
    CONTENT_HUB_DB=/app/data/content_hub.sqlite \
    CONTENT_HUB_AUTO_SCHEDULER=1

RUN apt-get update && apt-get install -y --no-install-recommends tzdata curl \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY . /app
RUN mkdir -p /app/data /app/data/backups /app/uploads

EXPOSE 8896

HEALTHCHECK --interval=30s --timeout=5s --start-period=8s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8896/health || exit 1

CMD ["python", "mcp_server.py"]
