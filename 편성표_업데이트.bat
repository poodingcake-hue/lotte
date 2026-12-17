@echo off
chcp 65001 >nul
cd /d "%~dp0"
python scripts\run_local.py %*
if "%~1"=="" pause
