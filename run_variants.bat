@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo Rendering 7 versions: 4 Mandelbrot x 20s + 3 three-body x 60s...
python render_variants.py %*
if errorlevel 1 pause
exit /b %errorlevel%
