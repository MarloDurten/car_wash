@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\publish.ps1"
if errorlevel 1 echo.& echo ERROR. See the message above.
echo.
pause
