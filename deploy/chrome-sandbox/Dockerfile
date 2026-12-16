FROM khaihoan-content-hub-content-hub:latest

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    xvfb \
    fluxbox \
    x11vnc \
    novnc \
    websockify \
    python3 \
    fonts-noto-core \
    fonts-noto-color-emoji \
    ca-certificates \
    procps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY deploy/chrome-sandbox/start-sandbox.sh /app/start-sandbox.sh
RUN sed -i 's/\r$//' /app/start-sandbox.sh && chmod +x /app/start-sandbox.sh

EXPOSE 6080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6080/vnc.html', timeout=3)" || exit 1

CMD ["/app/start-sandbox.sh"]
