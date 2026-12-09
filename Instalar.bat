@echo off
title Telios v3.0 - Instalacion
cd /d "%~dp0"
echo Creando entorno virtual .venv ...
python -m venv .venv
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Descargando modelos de Ollama (Ollama debe estar instalado y abierto)...
ollama pull llama3.2:3b
ollama pull nomic-embed-text
echo.
echo Listo. Siguiente paso: python tests\test_unitarios.py  y luego  python evaluacion\bateria.py
pause
