@echo off
setlocal
cd /d "%~dp0"
set "PY=%LNR_PYTHON%"
if defined PROXY_PYTHON set "PY=%PROXY_PYTHON%"
if not defined PY if exist "..\vision\.venv\Scripts\python.exe" set "PY=%~dp0..\vision\.venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY (
 echo Extract proxy beside your existing vision folder, keeping vision\.venv.
 echo Or set PROXY_PYTHON to the Python executable in your existing Vision environment.
 pause
 exit /b 1
)
"%PY%" -c "import torch,cv2,numpy,transformers,windows_capture,mss; print('CUDA available:',torch.cuda.is_available())" || (
 echo Missing dependency. Use the existing Vision Setup or Update script.
 pause
 exit /b 1
)
"%PY%" runtime.py %*
pause
