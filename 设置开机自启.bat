@echo off
cd /d "%~dp0"
if exist "SmsReceiverSetup.exe" (
    "SmsReceiverSetup.exe" autostart %*
    exit /b
)
python "%~dp0syssetup.py" autostart %*
