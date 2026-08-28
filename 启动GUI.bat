@echo off
setlocal

cd /d "%~dp0"
set "VENV_PYTHON=%CD%\.venv\Scripts\python.exe"

if exist "%VENV_PYTHON%" goto :check_dependencies

echo [1/3] Creating virtual environment...
where py >nul 2>&1
if errorlevel 1 goto :create_with_python
py -3 -m venv .venv
goto :check_venv

:create_with_python
python -m venv .venv

:check_venv
if exist "%VENV_PYTHON%" goto :check_dependencies
echo Failed to create the virtual environment.
echo Install Python 3 and add it to PATH, then run this script again.
pause
exit /b 1

:check_dependencies
"%VENV_PYTHON%" -c "import PySide6, requests, yaml" >nul 2>&1
if not errorlevel 1 goto :start_gui

echo [2/3] Installing dependencies. This may take a few minutes...
"%VENV_PYTHON%" -m pip install --upgrade pip
if errorlevel 1 goto :install_failed
"%VENV_PYTHON%" -m pip install -r "%CD%\requirements.txt"
if errorlevel 1 goto :install_failed
goto :start_gui

:install_failed
echo Failed to install dependencies. Check your network connection and try again.
pause
exit /b 1

:start_gui
echo [3/3] Starting Douyin Video Tool...
"%VENV_PYTHON%" "%CD%\start_gui.py"
if errorlevel 1 pause
