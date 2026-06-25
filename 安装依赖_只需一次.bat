@echo off
cd /d "%~dp0"
echo Installing CYMP 103C monitor dependencies for Python 3.11...
py -3.11 -m pip install flask pymodbus opencv-python pytesseract numpy pyserial
echo.
echo Done. Press any key to close this window.
pause >nul
