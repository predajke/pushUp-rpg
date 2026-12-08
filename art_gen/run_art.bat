@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Генерация арта PushUP RPG. ComfyUI должен быть запущен.
rem Параметры передаются дальше, например:  run_art.bat --only items --variants 4
where python >nul 2>nul
if %errorlevel%==0 (
  python generate_art.py %*
) else (
  py -3 generate_art.py %*
)
echo.
pause
