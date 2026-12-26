@echo off
setlocal
chcp 932 >nul
cd /d "%~dp0"
call "%~dp0prepare-env.bat"
if not exist ".venv\Scripts\python.exe" (
  echo 先に setup.bat を実行してください。
  pause
  exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo FFmpeg が見つかりません。setup.bat を実行してください。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m app.main
if errorlevel 1 (
  echo 起動に失敗しました。上の表示を確認してください。
)
pause
