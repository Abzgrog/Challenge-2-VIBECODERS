@echo off
setlocal
cd /d "%~dp0"
title Dr. House - Local workspace
"runtime\python.exe" -B -s local_workspace.py
if errorlevel 1 pause
