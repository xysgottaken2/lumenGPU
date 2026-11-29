@echo off
cd /d "%~dp0"
start "" LumenCaptureLab.exe
start "" LumenGPU.exe --capture-lab
