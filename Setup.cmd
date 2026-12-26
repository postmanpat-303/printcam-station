@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto fail
"%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /out:PrintCamStation.exe /r:System.Security.dll /r:System.Web.Extensions.dll Station.cs || goto fail
start "" "%~dp0PrintCamStation.exe"
exit /b
:fail
echo Setup failed. Check that Python 3.13 is on PATH and close any running copy before rebuilding.
pause
exit /b 1
