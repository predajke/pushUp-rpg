@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Пробный прогон: 4 разных ассета по одному варианту, чтобы проверить стиль до большой генерации.
where python >nul 2>nul
if %errorlevel%==0 (
  python generate_art.py --id app_icon,weapon_crossbow,bg_daily_spin,item_cell_bg --variants 1
) else (
  py -3 generate_art.py --id app_icon,weapon_crossbow,bg_daily_spin,item_cell_bg --variants 1
)
echo.
pause
