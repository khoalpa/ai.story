@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
set "STUDIO_PYTHON=py"
if exist ".venv\Scripts\python.exe" set "STUDIO_PYTHON=.venv\Scripts\python.exe"
"%STUDIO_PYTHON%" "scripts\check_runtime.py"
if errorlevel 1 (
  pause
  exit /b 1
)
if not defined STREAMLIT_SERVER_FILE_WATCHER_TYPE set "STREAMLIT_SERVER_FILE_WATCHER_TYPE=none"
"%STUDIO_PYTHON%" -m streamlit run "studio\gui_entry.py" --server.fileWatcherType=%STREAMLIT_SERVER_FILE_WATCHER_TYPE% %*
endlocal
