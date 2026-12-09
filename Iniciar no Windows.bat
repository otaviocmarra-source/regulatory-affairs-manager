@echo off
setlocal
cd /d "%~dp0"
title Regulatory Affairs Manager
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        where python >nul 2>nul
        if errorlevel 1 goto :python_missing
        python -m venv .venv
    ) else (
        py -3.12 -m venv .venv
    )
    if errorlevel 1 goto :python_missing
)
if not exist ".venv\ram-requirements.ok" (
    echo Preparando o aplicativo. A primeira abertura precisa de internet.
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :failed
    type nul > ".venv\ram-requirements.ok"
)
set RAM_DEMO=1
if /i "%~1"=="vazia" (
    set RAM_DEMO=0
    set "RAM_DB_PATH=%~dp0dados\regulatory-vazio.sqlite3"
)
".venv\Scripts\python.exe" iniciar_local.py
if errorlevel 1 goto :failed
exit /b 0
:python_missing
echo A versao local precisa de Python 3.12 ja instalado neste computador.
echo Se voce usa o ambiente online, abra o link do aplicativo no navegador.
pause
exit /b 1
:failed
echo A inicializacao local foi interrompida. Confira as mensagens acima.
pause
exit /b 1
