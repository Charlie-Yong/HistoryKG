@echo off
setlocal
pushd "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto check
echo Preparing the local demo. First setup needs Python 3.11.5+ and internet access.
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" -m venv .venv
) else (
    py -3.11 -m venv .venv
)
if errorlevel 1 goto failed
:check
".venv\Scripts\python.exe" -c "import historykg, streamlit, neo4j, psycopg, sqlalchemy, pydantic, httpx" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt pypdf
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m streamlit run app/public_demo.py --server.address 127.0.0.1 --browser.gatherUsageStats false
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo Setup or startup failed. See README.md for the manual commands.
popd
pause
exit /b 1
