@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Перегенерировать неудачные: арбалет, молот, коса (по 4 варианта, старые v1-v4 перезаписываются).
set IDS=weapon_crossbow,weapon_hammer,weapon_scythe
where python >nul 2>nul
if %errorlevel%==0 (set PY=python) else (set PY=py -3)
%PY% generate_art.py --id %IDS% --variants 4 --force
echo.
echo Готово. Смотри out\items\weapon_*_v1..v4.png
pause
