@echo off
chcp 65001 >nul
setlocal
for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias 'WLAN' -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '169.254*'} | Select-Object -First 1 -ExpandProperty IPAddress)"`) do set "IP=%%I"
if not defined IP (
  echo No WLAN IPv4 address found. Connect to Wi-Fi first.
  pause
  exit /b 1
)
echo DSH Web will listen on %IP%:50437
echo If Windows Firewall asks, allow it on the private network.
echo.
"C:\Users\Lenovo\AppData\Local\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd" web --host %IP% --port 50437 --no-open
echo.
echo DSH Web stopped. Press any key to close.
pause >nul
