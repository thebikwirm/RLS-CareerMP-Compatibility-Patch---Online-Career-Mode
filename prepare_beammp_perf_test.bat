@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo BEAMMP EXPERIMENTAL LOAD PERFORMANCE TEST
echo ==========================================
echo.
echo 1. Prepare client BeamMP.zip with PRs 1026, 1027 and 1028
echo 2. Fetch optional experimental launcher source (requires compilation)
echo 3. Exit
choice /C 123 /N /M "Select [1/2/3]: "
if errorlevel 3 exit /b 0
if errorlevel 2 goto launcher
set "CLIENT=D:\beamng stuff\current\mods"
if not exist "%CLIENT%" (
    echo Enter the path to the stock BeamMP ZIP or its containing folder:
    set /p "CLIENT=ZIP or folder path: "
)
set "CLIENT=%CLIENT:"=%"
python "%~dp0scripts\prepare_beammp_perf_test.py" --client-zip "%CLIENT%" --output "%~dp0built-beammp-perf\BeamMP.zip"
if errorlevel 1 goto fail
echo.
echo Test ZIP prepared. Existing game and server files remain unchanged.
echo Back up the detected stock ZIP outside the mods folder before testing.
echo Use the original filename and destination printed above.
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
echo Preparation failed. Do not install an incomplete output.
pause
exit /b 1
