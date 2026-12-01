@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Extract V0.2 over the old folder, keeping vision\.venv.
 echo Otherwise use Setup-Vision.bat for a new installation.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install --no-cache-dir --no-deps windows-capture==2.0.1 || goto fail
".venv\Scripts\python.exe" -c "import torch,cv2,requests,transformers,windows_capture; print('CUDA available:',torch.cuda.is_available())" || goto fail
echo Vision 0.2 dependencies ready. No PyTorch reinstall required.
pause
exit /b 0
:fail
echo Update failed. Check the error above.
pause
exit /b 1
