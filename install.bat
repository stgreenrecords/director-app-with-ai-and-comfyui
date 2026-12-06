@echo off
rem Installs Director (double-click). Runs install.ps1 with the execution policy relaxed for this one script only.
title Director installer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 pause
