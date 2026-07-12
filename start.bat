@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
echo ============================================================
echo   TeenCare AI Support Agent - Starting...
echo ============================================================
echo.
echo   Dashboard:  http://localhost:8000/dashboard
echo   API Docs:   http://localhost:8000/docs
echo.
echo   Other demos (run in separate terminal):
echo     python debug_runner.py --ticket 2     (debug pipeline trace)
echo     python function_calling_demo.py       (real function calling)
echo     python rag_demo.py                    (RAG pipeline)
echo     python error_scenarios_demo.py        (error handling)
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
