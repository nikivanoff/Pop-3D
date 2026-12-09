@echo off
rem Double-click to open Pop 3D, or drag video files onto this icon.
rem The first run sets up the app window (about a minute); after that this window closes by itself.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 "%~dp0pop3d_app.py" %* & goto done)
where python >nul 2>nul && (python "%~dp0pop3d_app.py" %* & goto done)
echo Pop 3D needs Python 3.9 or newer, and it was not found on this computer.
echo Install it with:   winget install Python.Python.3.12
echo or from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run this again.
pause
exit /b 1
:done
if errorlevel 1 pause
