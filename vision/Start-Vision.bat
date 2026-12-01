@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run Setup-Vision.bat first.
 pause
 exit /b 1
)
if not exist "..\LumenBridge.exe" (
 echo Extract the Windows Vision artifact with LumenBridge.exe in the parent folder.
 pause
 exit /b 1
)
if not exist "..\LumenGPU.exe" (
 echo LumenGPU.exe missing.
 pause
 exit /b 1
)
echo Close all previous Lumen bridge and renderer instances first.
echo Keep the source monitor free of Lumen windows. Use a second monitor or --crop.
echo For offline reconstruction use .venv\Scripts\python.exe vision.py --offline --video recording.mp4 --export scene.ply
start "Lumen Vision Bridge" /D "%~dp0.." "%~dp0..\LumenBridge.exe" --vision
timeout /t 2 /nobreak >nul
start "Lumen DXR" /D "%~dp0.." "%~dp0..\LumenGPU.exe" 1280 720
".venv\Scripts\python.exe" vision.py %*
echo Close the bridge and DXR renderer when done.
pause
