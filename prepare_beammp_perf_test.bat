@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo BEAMMP EXPERIMENTAL LOAD PERFORMANCE TEST
echo ==========================================
echo.
echo 1. Prepare and optionally install client performance PRs
echo 2. Fetch optional experimental launcher source (requires compilation)
echo 3. Install previously built test ZIP
echo 4. Exit
choice /C 1234 /N /M "Select [1/2/3/4]: "
if errorlevel 4 exit /b 0
if errorlevel 3 goto install_existing
if errorlevel 2 goto launcher
set "INSTALL_ONLY=0"
goto client_path
:install_existing
set "INSTALL_ONLY=1"
:client_path
set "CLIENT=D:\beamng stuff\current\mods"
set "OUTPUT=%~dp0built-beammp-perf\BeamMP.zip"
if not exist "%CLIENT%" (
    echo Enter the path to the stock BeamMP ZIP or its containing folder:
    set /p "CLIENT=ZIP or folder path: "
)
set "CLIENT=%CLIENT:"=%"
if "%INSTALL_ONLY%"=="1" goto install_prompt
if exist "%OUTPUT%" (
    echo A test ZIP already exists. Use option 3 to install it.
    echo Move it outside the output folder before rebuilding.
    pause
    exit /b 0
)
python "%~dp0scripts\prepare_beammp_perf_test.py" --client-zip "%CLIENT%" --output "%OUTPUT%"
if errorlevel 1 goto fail
:install_prompt
echo.
echo Close BeamNG and BeamMP Launcher before installing.
echo The original client will be backed up outside the mods folder.
choice /C YN /N /M "Install the prepared ZIP now? [Y/N]: "
if errorlevel 2 (
    echo No installed files changed.
    pause
    exit /b 0
)
python "%~dp0scripts\prepare_beammp_perf_test.py" --client-zip "%CLIENT%" --output "%OUTPUT%" --install-existing
if errorlevel 1 goto fail
echo.
echo Installation complete. Launch BeamMP with --no-download.
pause
exit /b 0
:launcher
python "%~dp0scripts\prepare_beammp_perf_test.py" --launcher-source --launcher-dir "%~dp0built-beammp-perf\BeamMP-Launcher"
if errorlevel 1 goto fail
echo.
echo Launcher source fetched. Compile and review separately before testing.
pause
exit /b 0
:fail
echo.
echo Operation failed. Check the error and any backup path above.
pause
exit /b 1
