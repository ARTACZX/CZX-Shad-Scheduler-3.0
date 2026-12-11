@echo off
cd /d "%~dp0\.."
if not exist .venv\Scripts\python.exe (echo [ERROR] Run scripts\install_windows.bat first. & exit /b 1)
if exist .git (git pull --ff-only) else (echo Not a git checkout: download the new ZIP and copy over it. Your data\ folder is kept.)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt || (echo [ERROR] Update failed. & exit /b 1)
.venv\Scripts\python.exe main.py --check && echo [OK] Updated. Database migrations run automatically on start; a backup of data\scheduler.db is made first.
