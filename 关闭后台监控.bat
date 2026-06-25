@echo off
echo Stopping CYMP 103C vacuum bake monitor...
wmic process where "name='pythonw.exe' and commandline like '%%lab_monitor_master.py%%'" call terminate >nul 2>&1
wmic process where "name='python.exe' and commandline like '%%lab_monitor_master.py%%'" call terminate >nul 2>&1
wmic process where "name='py.exe' and commandline like '%%lab_monitor_master.py%%'" call terminate >nul 2>&1
echo Done.
timeout /t 2 /nobreak >nul
