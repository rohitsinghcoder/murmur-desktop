@echo off
setlocal
cd /d "%~dp0"
title Murmur Desktop setup
echo.
echo  === Murmur Desktop setup ===
echo  This installs what Murmur needs, about 1 GB of downloads.
echo.

rem The Python environment lives at a short path: some packages nest files so deep that
rem inside a long folder path they'd pass Windows' 260-character limit. Not in AppData:
rem Microsoft Store Python silently redirects AppData writes into its sandbox.
set "VENV=%USERPROFILE%\.murmur\venv"

rem --- Find Python 3.11 or newer --------------------------------------------
set "PY="
where py >nul 2>nul && py -3 -c "import sys; import struct; sys.exit(0 if sys.version_info >= (3, 11) and struct.calcsize('P') == 8 else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && python -c "import sys; import struct; sys.exit(0 if sys.version_info >= (3, 11) and struct.calcsize('P') == 8 else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo  64-bit Python 3.11 or newer was not found.
    echo.
    echo  Install Python 3.12 from https://www.python.org/downloads/
    echo  and tick "Add python.exe to PATH" in the installer, or run this in a terminal:
    echo.
    echo      winget install -e --id Python.Python.3.12
    echo.
    echo  Then run setup.bat again.
    goto :fail
)
for /f "delims=" %%v in ('%PY% -c "import sys; print(sys.version.split()[0])"') do echo  Using Python %%v

rem --- Virtual environment and packages -------------------------------------
if not exist "%VENV%\Scripts\python.exe" (
    echo  Creating a private Python environment in %VENV% ...
    %PY% -m venv "%VENV%" || goto :fail
)
echo  Installing packages ...
"%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade pip || goto :fail
rem Native ARM64 Python gets PyQt6 (PySide6 has no Qt WebEngine there); see requirements.txt.
set "REQS=requirements.txt"
"%VENV%\Scripts\python.exe" -c "import sys, sysconfig; sys.exit(sysconfig.get_platform() != 'win-arm64')" && set "REQS=requirements-arm64.txt"
"%VENV%\Scripts\python.exe" -m pip install --quiet -r %REQS% || goto :pipfail
"%VENV%\Scripts\python.exe" -c "import qtpy.QtWebEngineWidgets" >nul 2>nul || goto :nowebengine

rem --- Speech model ------------------------------------------------------------
"%VENV%\Scripts\python.exe" scripts\fetch_model.py || goto :fail

rem --- Shortcuts ---------------------------------------------------------------
echo.
choice /c YN /n /m " Start Murmur automatically when Windows starts? [Y/N] "
if errorlevel 2 (set "STARTUP=0") else (set "STARTUP=1")
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\shortcuts.ps1 -Python "%VENV%\Scripts\pythonw.exe" -Startup %STARTUP% || goto :fail

echo.
echo  === Done ===
echo  Murmur is in your Start menu. Starting it now...
echo  When the Murmur icon in the tray turns from grey to colour, click into any text box,
echo  hold RIGHT CTRL, speak, and let go.
echo.
start "" "%VENV%\Scripts\pythonw.exe" -m murmur
pause
exit /b 0

:pipfail
echo.
echo  Installing packages failed. If you have a very new Python version, some packages may
echo  not support it yet: install Python 3.12 (winget install -e --id Python.Python.3.12),
echo  delete the folder %VENV%, and run setup.bat again.
goto :fail

:nowebengine
echo.
echo  Qt WebEngine, which Murmur's window needs, didn't install. Delete the folder
echo  %VENV% and run setup.bat again.
:fail
echo.
echo  Setup did not finish. See the message above.
pause
exit /b 1
