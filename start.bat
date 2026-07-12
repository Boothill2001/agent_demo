@echo off
echo ============================================================
echo   TeenCare AI Support Agent - Starting...
echo ============================================================
echo.
echo   Dashboard:  http://localhost:8000/dashboard
echo   API Docs:   http://localhost:8000/docs
echo.
echo   Press Ctrl+C to stop the server
echo ============================================================
echo.
cd /d "%~dp0"
if exist .env (
    for /f "tokens=1,2 delims==" %%A in (.env) do set %%A=%%B
)
pip install fastapi uvicorn openai pydantic -q
python main.py
pause
