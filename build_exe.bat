@echo off
rem Builds DeskNote.exe (needs Python installed on THIS PC only).
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller pillow
if errorlevel 1 goto fail
python -m PyInstaller --noconfirm --onefile --windowed --name DeskNote desknote.pyw
if errorlevel 1 goto fail
echo.
echo Done. Your program is:  %~dp0dist\DeskNote.exe
echo Copy that single file to any Windows PC and double-click it.
pause
exit /b 0
:fail
echo.
echo Something went wrong. Make sure Python is installed and on PATH.
pause
exit /b 1
