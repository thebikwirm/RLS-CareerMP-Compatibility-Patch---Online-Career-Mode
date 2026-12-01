@echo off
setlocal
cd /d "%~dp0"

rem BeamNG 0.40 / RLS 2.8.1 + CareerMP experimental builder.
rem Server deployment backs up replaced files; installed BeamMP remains untouched.
set "BUILDROOT=%~dp0built-040-rls281"
set "SERVER=D:\beamng_server_west"
set "SERVER_EAST=D:\beamng_server_east"
rem Set this to your LAN IP or DNS name for players on other computers.
if not defined CAREERMP_SERVER_ADDRESS set "CAREERMP_SERVER_ADDRESS=127.0.0.1"
set "RLS=%~dp0Resources\Client\rls_career_overhaul_v2.8.1.zip"
set "CAREERMP=%~dp0Resources\Client\CareerMP.zip"
set "SERVER_LUA=%~dp0Resources\Server\CareerMP\careerMP.lua"

rem Prefer the committed Resources source tree; accept old root inputs as fallback.
if not exist "%RLS%" if exist "%~dp0rls_career_overhaul_v2.8.1.zip" set "RLS=%~dp0rls_career_overhaul_v2.8.1.zip"
if not exist "%CAREERMP%" if exist "%~dp0CareerMP.zip" set "CAREERMP=%~dp0CareerMP.zip"
if not exist "%SERVER_LUA%" if exist "%~dp0careerMP.lua" set "SERVER_LUA=%~dp0careerMP.lua"

rem Also accept original inputs in the builds folder for convenience.
if not exist "%RLS%" if exist "%BUILDROOT%\rls_career_overhaul_v2.8.1.zip" set "RLS=%BUILDROOT%\rls_career_overhaul_v2.8.1.zip"

rem Preserve a pristine version-specific source for repeat builds.
rem If no explicit original is provided, snapshot the full server archive
rem once. The Python builder rejects archives that already contain our patches.
if not exist "%RLS%" set "RLS=%BUILDROOT%\original\rls_career_overhaul_v2.8.1.zip"
if not exist "%RLS%" if exist "%SERVER%\Resources\Client\rls_career_overhaul_v2.8.1.zip" (
  echo Preserving original RLS 2.8.1 server archive for future builds...
  python -c "import pathlib,shutil,sys; src,dst=map(pathlib.Path,sys.argv[1:]); dst.parent.mkdir(parents=True,exist_ok=True); temp=dst.with_suffix('.tmp'); shutil.copy2(src,temp); temp.replace(dst)" "%SERVER%\Resources\Client\rls_career_overhaul_v2.8.1.zip" "%RLS%"
  if errorlevel 1 goto :fail
)
if not exist "%CAREERMP%" if exist "%BUILDROOT%\CareerMP.zip" set "CAREERMP=%BUILDROOT%\CareerMP.zip"
if not exist "%SERVER_LUA%" if exist "%BUILDROOT%\careerMP.lua" set "SERVER_LUA=%BUILDROOT%\careerMP.lua"
rem Prefer a local mirror of the BeamMP server resources.
if exist "%~dp0resources\Server\CareerMP\careerMP.lua" set "SERVER_LUA=%~dp0resources\Server\CareerMP\careerMP.lua"
if exist "%~dp0Resources\Server\CareerMP\careerMP.lua" set "SERVER_LUA=%~dp0Resources\Server\CareerMP\careerMP.lua"

rem Check the original CareerMP repository structure if present.
if not exist "%SERVER_LUA%" if exist "%~dp0Resources\Server\CareerMP\careerMP.lua" set "SERVER_LUA=%~dp0Resources\Server\CareerMP\careerMP.lua"
if not exist "%SERVER_LUA%" if exist "%~dp0upstream\CareerMP-0.39\Resources\Server\CareerMP\careerMP.lua" set "SERVER_LUA=%~dp0upstream\CareerMP-0.39\Resources\Server\CareerMP\careerMP.lua"

rem Fetch the upstream SOURCE only if no local copy exists.
rem Never fetch directly into a deployed server or overwrite its configuration.
if not exist "%SERVER_LUA%" (
  if not exist "%BUILDROOT%" mkdir "%BUILDROOT%"
  echo Original CareerMP server Lua not found. Fetching source from GitHub...
  curl.exe -fL --retry 2 --connect-timeout 15 ^
    "https://raw.githubusercontent.com/vladmaksimenko-0/CareerMP-0.39/main/Resources/Server/CareerMP/careerMP.lua" ^
    -o "%BUILDROOT%\careerMP_upstream.lua"
  if errorlevel 1 goto :server_fetch_fail
  if not exist "%BUILDROOT%\careerMP_upstream.lua" goto :server_fetch_fail
  set "SERVER_LUA=%BUILDROOT%\careerMP_upstream.lua"
)

if not exist "%RLS%" (
  echo Missing original RLS 2.8.1 ZIP:
  echo   %RLS%
  goto :fail
)
if not exist "%CAREERMP%" (
  echo Missing original CareerMP client ZIP:
  echo   %CAREERMP%
  goto :fail
)
if not exist "%SERVER_LUA%" (
  echo Missing CareerMP server Lua after local search and attempted download.
  goto :fail
)

echo.
echo RLS source:       %RLS%
echo CareerMP client:  %CAREERMP%
echo CareerMP server:  %SERVER_LUA%
echo Output directory: %BUILDROOT%
echo.
echo This is a source-validated but NOT in-game-tested experimental build.
echo Server deployment follows only if build succeeds.
echo.

rem The old reference tree is not the build input. Validate the actual
rem original 2.8.1 ZIP rather than copying any old 2.8.0 Lua source.
rem The build_release_040.py process strictly checks and patches the input
rem RLS ZIP itself; a changed or unsupported guard will still fail safely.
echo Validating the selected Resources input archives...
python scripts\check_careermp_040.py "%CAREERMP%"
if errorlevel 1 goto :fail
python scripts\verify_careermp_040_server.py "%SERVER_LUA%"
if errorlevel 1 goto :fail

python scripts\build_release_040.py ^
  --rls-original "%RLS%" ^
  --careermp-client "%CAREERMP%" ^
  --careermp-server "%SERVER_LUA%" ^
  --output "%BUILDROOT%" ^
  --resources-root "%~dp0Resources" ^
  --experimental
if errorlevel 1 goto :fail

echo.
echo ==========================================
echo  DEPLOYING TO WEST AND EAST
echo ==========================================
echo   %SERVER%
echo   %SERVER_EAST%
python scripts\deploy_multiserver_040.py ^
  --build-root "%BUILDROOT%" ^
  --address "%CAREERMP_SERVER_ADDRESS%"
if errorlevel 1 goto :deploy_fail

echo.
echo ==========================================
echo  EXPERIMENTAL 0.40 BUILD COMPLETE
echo ==========================================
echo.
echo Outputs:
echo   %BUILDROOT%\rls_2.8.1_careermp_040_PATCH_ONLY.zip
echo   %BUILDROOT%\RLS-OVERLAY-ONLY\
echo   %BUILDROOT%\Resources\Client\
echo   %BUILDROOT%\Resources\Server\
echo   %BUILDROOT%\careermp_040_rls281_EXPERIMENTAL.zip
echo   %BUILDROOT%\careerMP_040_EXPERIMENTAL.lua
echo.
echo IMPORTANT: RLS PATCH_ONLY is NOT a complete RLS mod.
echo Deployment patches the existing FULL server RLS 2.8.1 ZIP after preflight.
echo Back up your BeamNG and server saves before any testing.
echo Both servers installed; backups and manifests saved in %BUILDROOT%\deployment-backups.
echo.
pause
exit /b 0

:deploy_fail
echo.
echo ==========================================
echo  DEPLOYMENT FAILED - CHECK BOTH SERVERS AND BACKUPS
echo ==========================================
pause
exit /b 1

:server_fetch_fail
echo.
echo Download failed. Check network access or place the original careerMP.lua
echo in the repository root, then run build.bat again.
goto :fail

:fail
echo.
echo ==========================================
echo  BUILD FAILED - NOTHING INSTALLED
echo ==========================================
echo.
pause
exit /b 1
