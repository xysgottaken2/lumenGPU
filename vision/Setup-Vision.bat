@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul || (echo Install Python 3.11 x64 from python.org first.& pause & exit /b 1)
py -3.11 -m venv .venv || goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
".venv\Scripts\python.exe" -m pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124 || goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
".venv\Scripts\python.exe" -c "import torch; print('CUDA available:',torch.cuda.is_available())" || goto fail
echo Setup complete. First run downloads the public Depth Anything V2 Small model.
pause
exit /b 0
:fail
echo Setup failed. Read the error above.
pause
exit /b 1
