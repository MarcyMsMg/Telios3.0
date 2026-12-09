@echo off
title Telios v3.0 - App de escritorio
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python app_escritorio.py
pause
