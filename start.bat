@echo off
rem Starts Director. Runs start.ps1 with the execution policy relaxed for this one script only.
title Director
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
