@echo off
title Telios v3.0 - Dashboard de observabilidad
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python -m streamlit run dashboard.py
pause
