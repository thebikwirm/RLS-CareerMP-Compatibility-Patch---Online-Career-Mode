# Build from Visual Studio

Open the repository root using File > Open > Folder in Visual Studio 2022
or later (C++ CMake tools installed). Do not open just the generated launcher
subfolder. The root CMakeLists.txt and CMakePresets.json define the project
operations. Python 3.11+, Git, CMake 3.21+ and Ninja are needed; launcher
compilation additionally requires the MSVC toolchain, Windows SDK and vcpkg.

Select Local Machine, the "CareerMP - Windows development" configure
preset, and the desired build preset on the toolbar. Use Build > Build All.
Alternatively switch Solution Explorer to CMake Targets View, right-click
the desired target, and select Build. Build output and errors appear in the
IDE. No batch menu or GitHub Actions workflow is required.

## Build presets

| Preset | Operation |
| --- | --- |
| patch | Build RLS/CareerMP overlay and release artifacts; default target |
| deploy | Rebuild and deploy both server instances |
| client | Prepare current BeamMP client ZIP without installing |
| install-client | Build and install the verified client |
| launcher | Prepare and compile experimental launcher locally |
| update-all | Build launcher and client, build/deploy servers, install client |
| check-resources | Compare both server pools by SHA-256 |
| sync-map-resources | Copy missing approved map ZIPs to the opposite server and recheck both pools |
| audit | Write separate West/East duplicate-mod CSV reports |
| map-check | Check reviewed West Coast metadata |
| map-install | Install metadata ZIP to West server |
| launch | Start compiled launcher with --no-download |
| test | Run Python regression tests |

Only explicit deployment, installation and launch targets change the live
installations or start the game. Close BeamNG, its launcher, and stop both
servers before Update everything or deployment. The process checks are
best-effort (renamed executables may not be recognised). The existing
deployment safety checks and backups are retained. The multi-stage update is
not an atomic transaction across both servers and the client. If a step
fails, inspect the output and backups before restarting servers.

The default paths match the current development machine:
- West: D:/beamng_server_west
- East: D:/beamng_server_east
- Client: D:/beamng stuff/current/mods/multiplayer/BeamMP.zip
- Server address: 127.0.0.1
- RLS source: Resources/Client/rls_career_overhaul_v2.8.1.zip, with the
  existing root/build/original fallback locations
- Map metadata: rls-map-info.json in the repository root

To customize the client path, server address or metadata source, change
CAREERMP_CLIENT_ZIP, CAREERMP_SERVER_ADDRESS or CAREERMP_MAP_INFO in the
CMake cache, or create a local CMakeUserPresets.json inheriting windows-dev.
Set VCPKG_ROOT in the Windows environment if the helper cannot find vcpkg;
restart Visual Studio after changing system/user environment variables.
The server directories currently remain fixed to the existing deployment
script's West/East roots.

The generated launcher stays in built-beammp-perf/BeamMP-Launcher/
build-windows/Release/BeamMP-Launcher.exe (or directly in build-windows
for a single-configuration generator). Launch patched BeamMP selects this
local build, verifies the installed client, and starts it in a new console.
It does not overwrite your original launcher. Build it successfully first.
Check shared resources before attempting warm map transfer.

The original BAT files remain available. The CMake targets call
scripts/studio_build.py, which invokes the existing Python builders directly.
This integration still needs a local Visual Studio build test.

## Shared map preload

The servers can run different maps, but the initial client connection must mount both map packages for verify-only warm travel. With both servers and the game stopped, run `Sync_Shared_Map_Resources` to share missing approved archives (`RLS_compatible_east_coast_usa_v5.4.zip` and `rls_west_coast_info.zip`). This does not change ServerConfig.toml, server save data, or which map is active. It refuses unrelated resource differences or same-name byte mismatches and never overwrites an existing ZIP. No launcher rebuild is needed for this preparation step. The check remains strict because skipping absent map assets could result in a failed destination load.
