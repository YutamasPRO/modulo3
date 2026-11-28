@echo off
chcp 65001 >nul
echo ========================================================
echo  LAB 13/14 - Coworking AI Service (OpenAI + Azure)
echo  Interfaz: http://127.0.0.1:8000/taller7   Swagger: /docs
echo ========================================================
cd /d "%~dp0ai_service"
if not exist .env (
  echo [!] No existe ai_service\.env  - se usara el MODO LOCAL
  echo     Copia .env.example como .env y coloca OPENAI_API_KEY, AZURE_ENDPOINT y AZURE_KEY
  echo.
)
python -m pip install -q -r requirements.txt
start "" http://127.0.0.1:8000/taller7
python -m uvicorn main:app --reload --port 8000
pause
