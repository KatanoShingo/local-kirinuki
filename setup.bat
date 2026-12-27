@echo off
setlocal
chcp 932 >nul
cd /d "%~dp0"
call "%~dp0prepare-env.bat"
call "%~dp0find-python.bat"

if not defined PYTHON_EXE (
  echo Python 3.11以上が見つからないので入れます。
  where pymanager >nul 2>nul
  if not errorlevel 1 (
    pymanager install -y 3
    call "%~dp0prepare-env.bat"
    call "%~dp0find-python.bat"
  )
)
if not defined PYTHON_EXE (
  where winget >nul 2>nul
  if errorlevel 1 (
    echo winget が見つかりません。Microsoft Store のアプリ インストーラーを入れてから、もう一度 setup.bat を実行してください。
    pause
    exit /b 1
  )
  winget install --id Python.Python.3.11 -e --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
  if errorlevel 1 (
    winget install --id Python.Python.3.11 -e --accept-package-agreements --accept-source-agreements --disable-interactivity
  )
  call "%~dp0prepare-env.bat"
  call "%~dp0find-python.bat"
  if not defined PYTHON_EXE (
    echo Python を入れられませんでした。
    pause
    exit /b 1
  )
)

where ffmpeg >nul 2>nul
if errorlevel 1 goto install_ffmpeg
where ffprobe >nul 2>nul
if errorlevel 1 goto install_ffmpeg
goto ffmpeg_ready

:install_ffmpeg
echo FFmpeg が見つからないので入れます。
where winget >nul 2>nul
if errorlevel 1 (
  echo winget が見つかりません。Microsoft Store のアプリ インストーラーを入れてから、もう一度 setup.bat を実行してください。
  pause
  exit /b 1
)
winget install --id Gyan.FFmpeg -e --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
if errorlevel 1 (
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements --disable-interactivity
)
call "%~dp0prepare-env.bat"
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo FFmpeg を入れられませんでした。
  pause
  exit /b 1
)
where ffprobe >nul 2>nul
if errorlevel 1 (
  echo FFmpeg を入れられませんでした。
  pause
  exit /b 1
)

:ffmpeg_ready
if not exist ".venv\Scripts\python.exe" (
  "%PYTHON_EXE%" -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo 仮想環境を作れませんでした。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -U pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依存関係のインストールに失敗しました。
  pause
  exit /b 1
)
echo Whisperモデルを準備しています。初回は時間がかかります。
".venv\Scripts\python.exe" -c "from app.hardware import _cuda_device_count, _list_video_controllers, _run_nvidia_smi, parse_nvidia_smi, parse_radeon_adapter; nvidia=bool(parse_nvidia_smi(_run_nvidia_smi() or '') and _cuda_device_count()>0); radeon=any(parse_radeon_adapter(item) for item in _list_video_controllers()); import sys; sys.exit(0 if radeon and not nvidia else 1)"
if not errorlevel 1 (
  echo ラデオン向けの Whisper を準備しています。
  ".venv\Scripts\python.exe" -c "from app.whisper_cpp import setup_radeon_runtime; setup_radeon_runtime()"
  if errorlevel 1 (
    echo ラデオン向けの準備に失敗しました。CPUでの処理を試します。
  )
)
".venv\Scripts\python.exe" -c "from app.hardware import detect_runtime; runtime=detect_runtime(); import sys; sys.exit(0 if runtime.get('backend')=='whisper-cpp' else 1)"
if errorlevel 1 (
  ".venv\Scripts\python.exe" -c "from app.cuda_paths import add_cuda_dll_dirs; add_cuda_dll_dirs(); from app.transcribe import _load_model; _load_model(model_name='large-v3-turbo')"
  if errorlevel 1 (
    echo モデル準備に失敗しました。あとから start.bat 実行時に再試行できます。
  )
)
echo セットアップが完了しました。start.bat で起動できます。
pause
