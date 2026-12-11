@echo off
rem PATH launcher for cmd and PowerShell (Install.ps1 -AddToPath puts this folder on the user PATH).
setlocal DisableDelayedExpansion
call "%~dp0..\assetforge.cmd" %*
exit /b %ERRORLEVEL%
