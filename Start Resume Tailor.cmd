@echo off
setlocal
pushd "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto failed
)
if not exist ".venv\Scripts\resume-tailor.exe" (
    echo Installing Resume Tailor for this folder...
    ".venv\Scripts\python.exe" -m pip install -e ".[documents]"
    if errorlevel 1 goto failed
)
".venv\Scripts\resume-tailor.exe"
if errorlevel 1 goto failed
popd
exit /b 0

:failed
echo.
echo Resume Tailor could not start. Confirm Python 3.11 or newer is installed.
pause
popd
exit /b 1
