@echo off
setlocal
cd /d "%~dp0\.."
set "PY="
for %%V in (3.13 3.12 3.14 3.11 3.10) do (
  if not defined PY (py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V")
)
if not defined PY (python -c "import sys; sys.exit(sys.version_info<(3,10))" >nul 2>&1 && set "PY=python")
if not defined PY (
  echo [ERROR] Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/
  echo         and tick "Add python.exe to PATH".
  exit /b 1
)
echo Using: %PY%
if not exist .venv\Scripts\python.exe (
  %PY% -m venv .venv || (echo [ERROR] Could not create the virtual environment. & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip || (echo [ERROR] pip upgrade failed. & exit /b 1)
python -m pip install -r requirements.txt || (echo [ERROR] Installing requirements failed - see the messages above. & exit /b 1)
python main.py --check || (echo [ERROR] Dependency check failed - see the messages above. & exit /b 1)
echo.
echo [OK] Installation finished. Start the app with scripts\run_windows.bat
endlocal
