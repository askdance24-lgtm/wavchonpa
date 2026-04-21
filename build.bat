@echo off

pip show pyinstaller > nul 2>&1
if %errorlevel% neq 0 (
    pip install pyinstaller
    if %errorlevel% neq 0 (
        echo [ERROR] PyInstaller install failed.
        pause
        exit /b 1
    )
)

pip show tkinterdnd2 > nul 2>&1
if %errorlevel% neq 0 (
    pip install tkinterdnd2
)

for /f "delims=" %%i in ('python -c "import tkinterdnd2, os; print(os.path.dirname(tkinterdnd2.__file__))"') do set DND_PATH=%%i

pyinstaller --onefile --windowed --name "wavchonpa" --clean ^
    --add-data "%DND_PATH%;tkinterdnd2" ^
    "wavchonpa.py"

if %errorlevel% neq 0 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)

echo.
echo Build complete! See: dist\wavchonpa.exe
echo.
pause
