@echo off
chcp 65001 >nul
cd /d "%~dp0"
"C:\Users\AI\miniconda3\envs\crawler\python.exe" update.py
echo.
pause
