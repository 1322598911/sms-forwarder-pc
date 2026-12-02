@echo off
cd /d "%~dp0"
if exist "SmsReceiver.exe" (
    echo This build has no console output. See data\app.log for errors.
    start "" "SmsReceiver.exe"
    exit /b
)
python "%~dp0app.py"
echo.
echo ---- server stopped, press any key ----
pause >nul
