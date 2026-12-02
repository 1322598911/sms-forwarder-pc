@echo off
cd /d "%~dp0"
if exist "SmsReceiverSetup.exe" (
    "SmsReceiverSetup.exe" firewall
    exit /b
)
python "%~dp0syssetup.py" firewall
