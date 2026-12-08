@echo off
chcp 65001 >nul
cd /d "%~dp0"
"C:\Users\AI\miniconda3\envs\crawler\python.exe" "%~dp0scripts\update.py"
echo.
pause
