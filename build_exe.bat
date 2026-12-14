@echo off
rem Builds the folder dist\DeskNote (DeskNote.exe and its _internal folder).
rem A folder, not one file: one file unpacks itself at every start and took about 12 s to open.
rem Needs Python on THIS PC only. The build tools go into build\env, not into your own Python.
cd /d "%~dp0"
if not exist build\env\Scripts\python.exe python -m venv build\env
if errorlevel 1 goto fail
build\env\Scripts\python.exe -m pip install pillow==11.1.0 pyinstaller==6.22.3
if errorlevel 1 goto fail
rem the program's icon is the note with a pin that the New menu shows
build\env\Scripts\python.exe -c "import runpy; runpy.run_path('desknote.pyw', run_name='icon')['menu_icon']().save('build/desknote.ico', sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 256)])"
if errorlevel 1 goto fail
build\env\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name DeskNote --icon "%~dp0build\desknote.ico" --specpath build desknote.pyw
if errorlevel 1 goto fail
copy /y "packaging\README.txt" "dist\DeskNote\" >nul
if errorlevel 1 goto fail
echo.
echo Done. Your program is in the folder:  %~dp0dist\DeskNote
echo Zip the whole folder to share it. On the other PC, unzip it and double-click DeskNote.exe.
pause
exit /b 0
:fail
echo.
echo Something went wrong. Make sure Python is installed and on PATH.
pause
exit /b 1
