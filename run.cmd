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

rem 结束占用 5010 的旧进程
rem 改了代码却还跑旧进程时，症状是「功能明明做了，页面却报旧错」——
rem 2026-11-29 学习记录作业状态、自招续报接口两次故障都是这个原因，故启动前先清端口。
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
