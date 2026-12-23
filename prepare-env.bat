@echo off
rem 既知の場所を PATH に足し、入っている FFmpeg を探します。
set "PATH=%SystemRoot%\System32;%LocalAppData%\Programs\Python\Launcher;%LocalAppData%\Programs\Python\Python311;%LocalAppData%\Microsoft\WindowsApps;%PATH%"
"%SystemRoot%\System32\where.exe" ffmpeg >nul 2>nul
if not errorlevel 1 (
  "%SystemRoot%\System32\where.exe" ffprobe >nul 2>nul
  if not errorlevel 1 exit /b 0
)
for /d %%A in ("%LocalAppData%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do (
  for /d %%B in ("%%A\ffmpeg*") do (
    if exist "%%B\bin\ffmpeg.exe" if exist "%%B\bin\ffprobe.exe" set "PATH=%%B\bin;%PATH%"
  )
)
exit /b 0
