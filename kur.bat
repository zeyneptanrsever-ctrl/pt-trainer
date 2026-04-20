@echo off
chcp 65001 >nul
echo ============================================================
echo   PT Yönetim Sistemi — Kurulum
echo ============================================================
echo.

:: Python kontrolü
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi!
    echo Python'u https://www.python.org/downloads/ adresinden indirin.
    echo Kurulum sirasinda "Add Python to PATH" secenegini isaretleyin.
    pause
    exit /b 1
)

echo [OK] Python bulundu.

:: Sanal ortam oluştur
if not exist "venv" (
    echo Sanal ortam olusturuluyor...
    python -m venv venv
)

:: Aktivasyon ve paket kurulumu
echo Bagimliliklar yukleniyor...
call venv\Scripts\activate.bat
pip install -r requirements.txt --quiet

echo.
echo ============================================================
echo   Kurulum tamamlandi!
echo   Uygulamayi baslatmak icin: calistir.bat
echo ============================================================
pause
