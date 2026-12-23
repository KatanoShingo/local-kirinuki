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
netstat -ano | findstr /C:"127.0.0.1:8765" | findstr /C:"LISTENING" >nul
if not errorlevel 1 (
  echo すでに起動しています。ブラウザを開きます。
  start "" "http://127.0.0.1:8765"
  pause
  exit /b 0
)
start "" "http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765
if errorlevel 1 (
  echo 起動に失敗しました。上の表示を確認してください。
) else (
  echo サーバーを終了しました。
)
pause
