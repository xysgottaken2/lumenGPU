@echo off
setlocal
cd /d "%~dp0"
set "PY=%LNR_PYTHON%"
if not defined PY if exist "..\vision\.venv\Scripts\python.exe" set "PY=%~dp0..\vision\.venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY (
 echo Extract the lnr folder beside your existing vision folder, keeping vision\.venv.
 echo Or set LNR_PYTHON to your existing compatible Python executable.
 pause
 exit /b 1
)
if not exist "%~dp0lnr.pt" (
 echo Trained weights missing. Download the successful Actions artifact, not the source ZIP.
 pause
 exit /b 1
)
"%PY%" -c "import torch,cv2,transformers,windows_capture,mss" || (
 echo Missing runtime dependency. Run the old Vision Setup or Update if necessary.
 pause
 exit /b 1
)
"%PY%" runtime.py %*
pause
