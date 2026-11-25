@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Content Hub (Windows Edition)

echo ==========================================================
echo   CONTENT HUB (WEB WORKSPACE + RBAC + MCP SERVER)
echo ==========================================================
echo.

python -c "import uvicorn, starlette, mcp, multipart" 2>nul
if %errorlevel% neq 0 (
    echo [i] Dang cai dat thu vien tu requirements.txt...
    pip install -r requirements.txt
)

echo [OK] Web Workspace: http://127.0.0.1:8896/
echo [OK] MCP Endpoint:  http://127.0.0.1:8896/mcp
start "" "http://127.0.0.1:8896/"

echo.
python mcp_server.py
pause
