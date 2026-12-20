@echo off
cd /d "%~dp0"
set FRESHDOCS_DEMO=1
set DATABASE_URL=sqlite:///freshdocs-demo.db
set EMBEDDED_WORKER=1
python -m uvicorn freshdocs.main:app --host 127.0.0.1 --port 8000
