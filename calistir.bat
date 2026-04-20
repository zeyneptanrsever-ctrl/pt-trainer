@echo off
chcp 65001 >nul
echo ============================================================
echo   PT Yönetim Sistemi
echo ============================================================
echo.
echo   Adres: http://localhost:5000
echo   Durdurmak icin: Ctrl+C
echo.

call venv\Scripts\activate.bat
python app.py

pause
