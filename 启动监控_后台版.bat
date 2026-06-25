@echo off
cd /d "%~dp0"
echo Starting CYMP 103C vacuum bake monitor in background...
py -3.11 -c "import flask,pymodbus,cv2,pytesseract,serial,numpy" >nul 2>nul
if errorlevel 1 (
  echo First run: installing required Python packages for Python 3.11...
  py -3.11 -m pip install flask pymodbus opencv-python pytesseract numpy pyserial
)
start "" pyw -3.11 "%~dp0lab_monitor_master.py"
timeout /t 4 /nobreak >nul
start "" "http://127.0.0.1:5000"
exit /b
