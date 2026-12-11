@echo off
setlocal
cd /d "%~dp0"
title Build X-Plane 12 AIRAC Manager

echo ==================================================
echo  X-Plane 12 AIRAC Manager - Windows build
echo ==================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo ERROR: python was not found on PATH.
    echo Install Python 3.10 or newer and tick "Add python.exe to PATH".
    goto :halt
)
python -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo ERROR: this Python has no tkinter module.
    echo Reinstall Python and enable "tcl/tk and IDLE".
    goto :halt
)

echo [1/4] Checking PyInstaller...
python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo       not found, installing...
    python -m pip install --upgrade pip
    python -m pip install --upgrade pyinstaller
)
python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo ERROR: PyInstaller is still missing.
    echo Try: python -m pip install pyinstaller
    goto :halt
)

echo [2/4] Checking drag-and-drop support...
python -c "import tkinterdnd2" >nul 2>&1
if errorlevel 1 (
    echo       tkinterdnd2 not found, trying pip install...
    python -m pip install --quiet tkinterdnd2
)
set "DND="
python -c "import tkinterdnd2" >nul 2>&1
if not errorlevel 1 set "DND=--collect-all tkinterdnd2"
if not defined DND echo       tkinterdnd2 unavailable - drag and drop is off, browsing still works.

echo [3/4] Preparing icon...
if not exist "app_icon.ico" (
    if exist "make_icon.py" (
        echo       creating app_icon.ico
        python make_icon.py
    )
)
set "ICON="
if exist "app_icon.ico" set "ICON=--icon=app_icon.ico"

echo [4/4] Running PyInstaller...
python -m PyInstaller --noconfirm --onefile --windowed --clean --name "XP12-AIRAC-Manager" %DND% %ICON% XP12-AIRAC-Manager.py
if errorlevel 1 goto :failed
if not exist "dist\XP12-AIRAC-Manager.exe" goto :failed

rem Remove temporary build folders and the spec file, keep dist\ only.
if exist "build" rmdir /s /q "build"
if exist "*.spec" del /q "*.spec" >nul 2>&1

echo.
echo Build OK: dist\XP12-AIRAC-Manager.exe
echo Send that one file. Each user selects their own X-Plane 12 folder.
echo Optional: put a targets.json next to the .exe to add aircraft rules.
goto :halt

:failed
echo.
echo Build FAILED - no .exe was created.
echo 1. Check that the file name is spelled exactly: XP12-AIRAC-Manager.py
echo 2. Try again with: python -m PyInstaller --onefile --windowed --name "XP12-AIRAC-Manager" XP12-AIRAC-Manager.py
echo 3. If antivirus blocks the build, allow this folder and run again.

:halt
echo.
pause
endlocal
