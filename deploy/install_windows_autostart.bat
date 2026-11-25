@echo off
chcp 65001 >nul
echo ==========================================================
echo   CAI DAT CONTENT HUB CHAY NEN TU DONG KHOI DONG (WINDOWS)
echo ==========================================================
set SCRIPT_DIR=%~dp0..
for %%I in ("%SCRIPT_DIR%") do set HUB_DIR=%%~fI
set TASK_NAME=KhaiHoanContentHubServer

echo Thu muc Server: %HUB_DIR%
schtasks /Create /TN "%TASK_NAME%" /TR "pythonw.exe \"%HUB_DIR%\mcp_server.py\"" /SC ONSTART /RU SYSTEM /RL HIGHEST /F
if %errorlevel% equ 0 (
    echo [OK] Da dang ky tu dong chay ngam khi Windows khoi dong!
    schtasks /Run /TN "%TASK_NAME%"
    echo [OK] Da khoi chay Server tai cong 8896!
) else (
    echo [LOI] Hay chay file nay bang quyen Administrator (Run as Administrator).
)
pause
