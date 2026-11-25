#!/bin/bash
cd "$(dirname "$0")"

echo "=========================================================="
echo "  🚀 CONTENT HUB (REAL CHROME + NOTION BOARD + MCP)"
echo "=========================================================="

python3 -c "import uvicorn, starlette, mcp, multipart" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "📦 Cài thư viện từ requirements.txt..."
    python3 -m pip install -r requirements.txt --break-system-packages 2>/dev/null || python3 -m pip install -r requirements.txt
fi

echo "📋 Web Dashboard: http://127.0.0.1:8896/"
echo "🔌 MCP Endpoint:  http://127.0.0.1:8896/mcp"
open "http://127.0.0.1:8896/" 2>/dev/null || true
python3 mcp_server.py
