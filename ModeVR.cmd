@echo off
setlocal
set "MODEVR=%~dp0mode_vr.py"
pushd "%SystemRoot%\System32" || exit /b 1
where.exe py.exe >nul 2>nul
if errorlevel 1 goto python_missing
py.exe -3 -I -B -c "import sys,struct,tkinter;sys.exit(0 if sys.version_info>=(3,11) and struct.calcsize('P')==8 else 1)"
if errorlevel 1 goto python_missing
py.exe -3 -I -B "%MODEVR%" menu
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" pause
exit /b %RESULT%

:python_missing
popd
echo Python 3.11+ x64, py.exe and Tk required. See README.md.
echo Python 3.11+ x64, py.exe et Tk requis. Voir README.md.
pause
exit /b 1
