@echo off
chcp 65001 >nul
echo ========================================================
echo  LAB 12 - AI SERVICE (OpenAI) en http://localhost:8004
echo ========================================================
cd /d "%~dp0"
if not exist ai_service\.env (
  echo [!] No existe ai_service\.env
  echo     Copia ai_service\.env.example como ai_service\.env y coloca tu OPENAI_API_KEY
  echo.
)
python -m pip install -q -r ai_service\requirements.txt
start "" http://localhost:8004
python -m uvicorn ai_service.main:app --port 8004 --reload
pause
