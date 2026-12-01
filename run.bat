@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set PY=R:\python\python.exe
if not exist "%PY%" set PY=python

%PY% -c "import requests, lxml, rich" >nul 2>nul
if errorlevel 1 (
    echo [install] installing dependencies...
    %PY% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)

if "%~1"=="" (
    echo Usage: run.bat [run^|login^|courses^|chapters^|probe^|show-config^|quiz] [args...]
    echo Press Enter to start the default: run
    echo.
    %PY% -m superstar run
    echo.
    pause
    exit /b %errorlevel%
)

%PY% -m superstar %*
exit /b %errorlevel%
