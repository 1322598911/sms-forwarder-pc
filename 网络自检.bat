@echo off
cd /d "%~dp0"
if exist "SmsReceiverSetup.exe" (
    "SmsReceiverSetup.exe" check
    exit /b
)
python "%~dp0netcheck.py"
