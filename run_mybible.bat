@echo off
setlocal

rem Run MyBible from this repository without requiring PowerShell activation.
cd /d "%~dp0"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python virtual environment was not found: %PYTHON_EXE%
    echo Create .venv and install requirements before running this file.
    pause
    exit /b 1
)

rem The source package is used directly, so setuptools and network access are unnecessary.
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
"%PYTHON_EXE%" -m mybible
set "APP_EXIT_CODE=%ERRORLEVEL%"

if not "%APP_EXIT_CODE%"=="0" (
    echo [ERROR] MyBible closed with exit code %APP_EXIT_CODE%.
    pause
)
exit /b %APP_EXIT_CODE%
