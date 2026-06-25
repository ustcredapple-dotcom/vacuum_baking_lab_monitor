@echo off
cd /d "%~dp0"
echo Starting CYMP 103C vacuum bake monitor...
echo.
echo Dashboard: http://127.0.0.1:5000
echo Keep this window open. Closing it stops the monitor.
echo.
py -3.11 -c "import flask,pymodbus,cv2,pytesseract,serial,numpy" >nul 2>nul
if errorlevel 1 (
  echo First run: installing required Python packages for Python 3.11...
  py -3.11 -m pip install flask pymodbus opencv-python pytesseract numpy pyserial
  echo.
)
start "" "http://127.0.0.1:5000"
py -3.11 lab_monitor_master.py
echo.
echo Monitor stopped. Press any key to close this window.
pause >nul
