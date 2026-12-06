@echo off
title Content Hub v3 - Windows Local Agent Installer
setlocal

set "SCRIPT_DIR=%~dp0"
set "BRIDGE_DIR=%USERPROFILE%\.contenthub_bridge"
set "EXT_DIR=%USERPROFILE%\ContentHub_Chrome_Extension"
set "STARTUP_VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ContentHubLocalAgent.vbs"

echo =============================================
echo   Content Hub v3 - Windows Local Agent Setup
echo =============================================
set /p SERVER_IP="Nhap IP Server Content Hub (mac dinh 192.168.1.102): "
if "%SERVER_IP%"=="" set "SERVER_IP=192.168.1.102"

if not exist "%BRIDGE_DIR%" mkdir "%BRIDGE_DIR%"
if not exist "%EXT_DIR%" mkdir "%EXT_DIR%"

copy /Y "%SCRIPT_DIR%local_bridge_8896.py" "%BRIDGE_DIR%\" >nul
copy /Y "%SCRIPT_DIR%local_replica.py" "%BRIDGE_DIR%\" >nul
(
  echo {
  echo   "target_host": "%SERVER_IP%",
  echo   "target_port": 8896
  echo }
) > "%BRIDGE_DIR%\bridge_config.json"

xcopy /E /I /Y "%SCRIPT_DIR%..\chrome_sidepanel\*" "%EXT_DIR%\" >nul

(
  echo Set WshShell = CreateObject("WScript.Shell"^)
  echo WshShell.Run "pythonw ""%BRIDGE_DIR%\local_bridge_8896.py""", 0, False
) > "%STARTUP_VBS%"

start "" pythonw "%BRIDGE_DIR%\local_bridge_8896.py"

echo.
echo [OK] Da cai xong Local Agent + Shadow DB va Extension tai: %EXT_DIR%
echo -^> Mo Chrome -^> chrome://extensions/ -^> Developer mode -^> Load unpacked -^> chon: %EXT_DIR%
pause
