@echo off
REM MeManga setup for Windows
REM Wrapper that calls the cross-platform Python setup
REM bootstrap.py switches to the project root itself; the caller's
REM working directory is left unchanged.

setlocal

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if %errorlevel% equ 0 goto run_py

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if %errorlevel% equ 0 goto run_python

echo Error: Python 3.10+ not found. Please install Python 3.10+ from python.org.
exit /b 1

:run_py
py -3 "%~dp0..\bootstrap.py"
exit /b %errorlevel%

:run_python
python "%~dp0..\bootstrap.py"
exit /b %errorlevel%
