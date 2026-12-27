@echo off
rem Python 3.11以上を探して PYTHON_EXE に入れます。見つからなければ空のままです。
set "PYTHON_EXE="

call :consider_cmd py -3
call :consider_cmd py -3.15
call :consider_cmd py -3.14
call :consider_cmd py -3.13
call :consider_cmd py -3.12
call :consider_cmd py -3.11
call :consider_cmd python
call :consider_cmd python3

call :consider_exe "%LocalAppData%\Python\bin\python.exe"
call :consider_exe "%LocalAppData%\Programs\Python\Python315\python.exe"
call :consider_exe "%LocalAppData%\Programs\Python\Python314\python.exe"
call :consider_exe "%LocalAppData%\Programs\Python\Python313\python.exe"
call :consider_exe "%LocalAppData%\Programs\Python\Python312\python.exe"
call :consider_exe "%LocalAppData%\Programs\Python\Python311\python.exe"
call :consider_exe "%ProgramFiles%\Python315\python.exe"
call :consider_exe "%ProgramFiles%\Python314\python.exe"
call :consider_exe "%ProgramFiles%\Python313\python.exe"
call :consider_exe "%ProgramFiles%\Python312\python.exe"
call :consider_exe "%ProgramFiles%\Python311\python.exe"

for /d %%D in ("%LocalAppData%\Python\pythoncore-3.*") do call :consider_exe "%%D\python.exe"

exit /b 0

:consider_cmd
if defined PYTHON_EXE exit /b 0
for /f "delims=" %%I in ('%* -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2^>nul') do (
  if exist "%%~I" set "PYTHON_EXE=%%~I"
)
exit /b 0

:consider_exe
if defined PYTHON_EXE exit /b 0
if not exist "%~1" exit /b 0
for /f "delims=" %%I in ('"%~1" -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2^>nul') do (
  if exist "%%~I" set "PYTHON_EXE=%%~I"
)
exit /b 0
