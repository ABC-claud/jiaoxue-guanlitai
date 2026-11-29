@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem probe interpreters, pick the first one with flask + Pillow installed
set "PY="

python -c "import flask, PIL" >nul 2>&1
if not errorlevel 1 set "PY=python"

if not defined PY (
  py -3 -c "import flask, PIL" >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)

if not defined PY (
  if exist "%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe" call :probe_wb
)

if not defined PY goto nodeps

echo Using interpreter: %PY%
echo Serving at: http://127.0.0.1:5010
%PY% app.py
goto end

:probe_wb
"%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe" -c "import flask, PIL" >nul 2>&1
if not errorlevel 1 set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
goto :eof

:nodeps
echo.
echo [ERROR] No Python with flask and Pillow found.
echo.
echo Install dependencies, then run run.cmd again:
echo.
echo     py -3 -m pip install -r requirements.txt
echo.
pause

:end
