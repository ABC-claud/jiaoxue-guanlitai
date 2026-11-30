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

rem Kill stale process on 5010 before start.
rem Reason: if code changed but the old process keeps running, the page reports
rem stale errors. Two failures on 2026-11-29 (homework status, self-recruit
rem renewals) were both caused by this, so clear the port on every start.
rem NOTE: keep this block ASCII-only. cmd parses .cmd bytes with the console
rem code page, and full-width Chinese punctuation can be split into command
rem separators, which prints a spurious "is not recognized" line at startup.
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5010" ^| findstr /i "LISTENING"') do (
  echo Stopping stale process on port 5010: PID %%p
  taskkill /f /pid %%p >nul 2>&1
)
rem 等端口真正释放，避免新进程 bind 失败
ping -n 2 127.0.0.1 >nul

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
