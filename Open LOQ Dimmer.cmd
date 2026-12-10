@echo off
rem SPDX-License-Identifier: 0BSD
setlocal
cd /d "%~dp0"
where pyw.exe >nul 2>nul
if errorlevel 1 goto pythonw
start "" pyw.exe "%~dp0loq_dimmer.py"
exit /b
:pythonw
where pythonw.exe >nul 2>nul
if errorlevel 1 goto missing
start "" pythonw.exe "%~dp0loq_dimmer.py"
exit /b
:missing
echo Python 3 with Tkinter is required. Install Python and its Windows launcher,
echo or run: python loq_dimmer.py
pause
