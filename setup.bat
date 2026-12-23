@echo off
setlocal
chcp 932 >nul
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 の py が見つかりません。Python 3.11 を入れてください。
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv
  if errorlevel 1 (
    echo 仮想環境を作れませんでした。
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m pip install -U pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依存関係のインストールに失敗しました。
  pause
  exit /b 1
)
echo Whisperモデルを準備しています。初回は時間がかかります。
".venv\Scripts\python.exe" -c "from app.cuda_paths import add_cuda_dll_dirs; add_cuda_dll_dirs(); from app.transcribe import _load_model; _load_model(model_name='large-v3-turbo')"
if errorlevel 1 (
  echo モデル準備に失敗しました。あとから start.bat 実行時に再試行できます。
)
echo セットアップが完了しました。start.bat で起動できます。
pause
