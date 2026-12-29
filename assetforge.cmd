@echo off
setlocal DisableDelayedExpansion
set "ROOT=%~dp0"
if exist "%ROOT%.venv\Scripts\python.exe" (
  "%ROOT%.venv\Scripts\python.exe" -P -m assetforge %*
) else (
  set "PYTHONPATH=%ROOT%src;%PYTHONPATH%"
  python -P -m assetforge %*
)
exit /b %ERRORLEVEL%
