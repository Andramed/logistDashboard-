@echo off
setlocal
set "fw=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
set "md=%WINDIR%\System32\WinMetadata"
if exist "%~dp0ToyotaLocal.exe" (
  echo ToyotaLocal.exe already exists. Keep it or choose a fresh folder.
  exit /b 1
)
"%fw%\csc.exe" /nologo /target:exe /out:"%~dp0ToyotaLocal.exe" /r:"%fw%\System.Runtime.dll" /r:"%fw%\System.Runtime.WindowsRuntime.dll" /r:System.Web.Extensions.dll /r:"%md%\Windows.Foundation.winmd" /r:"%md%\Windows.Data.winmd" /r:"%md%\Windows.Storage.winmd" /r:"%md%\Windows.Graphics.winmd" /r:"%md%\Windows.Media.winmd" /r:"%md%\Windows.Globalization.winmd" "%~dp0ToyotaLocal.cs"
exit /b %errorlevel%
