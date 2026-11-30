@echo off
rem Run the lathe_rpi unit tests on Windows (mock hardware - no Pi needed).
rem
rem   run_tests.bat                   all unit tests
rem   run_tests.bat -k thread         extra arguments go to pytest (here: only threading tests)
rem   run_tests.bat -x -v             stop at first failure, verbose
rem   run_tests.bat ui                Qt UI tests only (crash Python 3.14 + PyQt5 on Windows)
setlocal
cd /d "%~dp0"

set "PY=python"
if exist "env\Scripts\python.exe" set "PY=env\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

if /i "%~1"=="ui" (
    "%PY%" -m pytest tests\test_ui_visual.py -v -p no:cacheprovider
) else (
    "%PY%" -m pytest tests -q -p no:cacheprovider --ignore=tests\test_ui_visual.py %*
)
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (echo ALL TESTS PASSED) else (echo TESTS FAILED - exit code %RC%)
echo Report: %CD%\logs\test_report.html
if not "%RC%"=="0" if exist "logs\test_report.html" start "" "logs\test_report.html"
exit /b %RC%
