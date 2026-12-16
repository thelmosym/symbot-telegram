@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
title SYMBOT - Telegram 5.0 Simples
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "PIP_NO_INPUT=1"
echo ========================================================
echo       SYMBOT - INSTALACAO E INICIO AUTOMATICO
echo ========================================================
if not exist "robo.py" goto missing
if not exist "requirements.txt" goto missing
if not exist "core.py" goto missing
if not exist "api_check.py" goto missing
if not exist "dados" mkdir "dados"
if exist ".venv\Scripts\python.exe" goto check_env
call :find_python
if defined PY_EXE goto make_env
echo.
echo Python 3.10 ou superior nao encontrado.
echo Tentando instalar Python 3.12 pelo Windows Package Manager...
where winget.exe >nul 2>nul
if errorlevel 1 goto manual
winget install --id Python.Python.3.12 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
if errorlevel 1 goto manual
call :find_python
if not defined PY_EXE goto manual
:make_env
echo [1/3] Preparando ambiente privado do robo...
"%PY_EXE%" %PY_ARGS% -m venv .venv
if errorlevel 1 goto error
:check_env
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
if errorlevel 1 goto broken_env
echo [2/3] Conferindo dependencias...
".venv\Scripts\python.exe" -c "import qrcode, telethon; assert telethon.__version__ == '1.45.0'; from telethon import TelegramClient, functions, types" >nul 2>nul
if not errorlevel 1 goto verify
".venv\Scripts\python.exe" -m pip install --timeout 30 --retries 3 -r requirements.txt
if errorlevel 1 goto error
:verify
".venv\Scripts\python.exe" api_check.py
if errorlevel 1 goto error
:run
if /I "%~1"=="janela" goto run_window
echo [3/3] Abrindo o robo...
echo.
".venv\Scripts\python.exe" robo.py
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo Houve um erro. Consulte dados\robo.log e o manual.
echo Pressione qualquer tecla para fechar.
pause >nul
exit /b %RC%
:run_window
if not exist "janela.py" goto missing
if not exist ".venv\Scripts\pythonw.exe" goto missing_tk
".venv\Scripts\python.exe" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto missing_tk
echo [3/3] Abrindo a janela do SYMBOT...
start "" "%~dp0.venv\Scripts\pythonw.exe" -B "%~dp0janela.py"
if errorlevel 1 goto error
exit /b 0
:missing_tk
echo A janela precisa do componente Tcl/Tk do Python. Ative Tcl/Tk no instalador do Python.
echo O terminal continua disponivel em INICIAR.bat.
pause
exit /b 1
:find_python
set "PY_EXE="
set "PY_ARGS="
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
  "%LocalAppData%\Programs\Python\Python312\python.exe" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
  if not errorlevel 1 set "PY_EXE=%LocalAppData%\Programs\Python\Python312\python.exe"
)
if defined PY_EXE exit /b 0
where py.exe >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
  if not errorlevel 1 (
    set "PY_EXE=py"
    set "PY_ARGS=-3"
  )
)
if defined PY_EXE exit /b 0
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /i /v /c:"WindowsApps"') do (
  if not defined PY_EXE (
    "%%P" -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
    if not errorlevel 1 set "PY_EXE=%%P"
  )
)
exit /b 0
:manual
echo.
echo Nao foi possivel instalar ou localizar Python automaticamente.
echo Instale Python 3.12 ou superior no site oficial e abra este BAT novamente.
echo https://www.python.org/downloads/
echo Se o Python acabou de ser instalado, feche esta janela e abra novamente.
start "" "https://www.python.org/downloads/"
pause
exit /b 1
:missing
echo Extraia TODOS os arquivos do ZIP antes de abrir este BAT.
pause
exit /b 1
:broken_env
echo Ambiente virtual incompleto. Tentando recuperar sem mexer em seus dados...
set "OLD_ENV=.venv-antigo-%RANDOM%-%RANDOM%"
ren ".venv" "%OLD_ENV%"
if errorlevel 1 goto error
call :find_python
if not defined PY_EXE goto manual
goto make_env
:error
echo.
echo Falha na preparacao. Confira internet, espaco livre e permissao de escrita nesta pasta.
echo Abra novamente para tentar. Se .venv estiver incompleta, renomeie-a conforme o manual.
pause
exit /b 1
