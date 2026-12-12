# Multi-server map directory (protocol v1)

Each BeamMP server hosts one map. Configure
`Resources/Server/CareerMP/config/mapServers.json` on every server.
The build deploys a disabled template only if this file does not already
exist. Rebuilds preserve the operator's copy.

Example (the second map ID and port are illustrative; use the actual
level ID and endpoint of your installed second server):

```json
{
    "version": 1,
    "enabled": true,
    "currentMap": "rls_west_coast",
    "maps": {
        "rls_west_coast": {
            "name": "West Coast",
            "address": "192.168.1.10",
            "port": 30814,
            "enabled": true
        },
        "east_coast_usa": {
            "name": "East Coast",
            "address": "192.168.1.10",
            "port": 30815,
            "enabled": true
        }
    }
}
```

- Use the same maps table on each participating server, but set currentMap
  to the exact level directory in that server's ServerConfig.toml Map path.
- Use the server's client-reachable IPv4 address or DNS hostname, not
  127.0.0.1 unless every client runs on that host. No URL schemes or
  embedded ports; IPv6 literals are not yet supported.
- Port is the actual BeamMP game port configured for that instance.
  Different hosts may use the same port. Enabled entries must not share
  the same address/port pair.
- Set a destination's enabled flag to false to hide it. The current
  map must be enabled. Set the root enabled flag to false to disable
  the directory entirely.
- Each server reads the file at career negotiation and sends a validated
  public directory to the connecting client. Existing sessions receive
  changes on their next negotiation. Malformed enabled entries disable
  the directory without disabling ordinary career activation.
- The client checks that currentMap matches the connected level and exposes
  a snapshot through careerMPEnabler.getMapServers(). It returns nil when
  unavailable and clears the directory on disconnect. GE Lua diagnostic:
  `dump(careerMPEnabler.getMapServers())`.
- Addresses and ports are visible to connected players. Never put secrets
  in the directory.

## Saved-map join redirect (experimental)

With the directory enabled, the CareerMP profile selector checks the RLS
newest valid save's career/general.json level before attempting activation.
A new profile without a folder may start on the connected map. An existing
profile with no valid save or no known map is refused rather than recreated.

The v12 patched BeamMP client can redirect an explicitly selected existing
local profile before mounting the wrong server's resources, when the client
has the matching `settings/rls_careermp_map_servers.json` directory. The
installer can provision this directory from the two local server configs.
Late mismatches block career activation and tell the player where to connect;
hot teardown remains disabled because it has caused native engine crashes.

Use the same serverSaveName (if using server-selected profiles) on every
participating server, or select the same existing local profile on the client.
Do not create separate East and West career profiles for the same character.

## Intentional map travel (experimental, restart-based)

1. Back up your entire profile. Use a disposable profile for initial tests.
2. Stop both servers and close BeamNG/BeamMP. Pull, run build.bat, then run
   prepare_beammp_perf_test.bat option 3 to install v12. Start both servers.
3. Finish jobs and return rentals. Save on the current map and wait until the
   save finishes. Stage your vehicle(s) in the RLS travel area, select the
   configured destination, and press Travel.
4. Remain stopped while the native RLS checkpoint is written. The game should
   close only after its destination and staged-vehicle manifest are committed.
5. Relaunch BeamMP with the patched client. Once authenticated, it attempts
   the destination connection once, with normal mod approval intact.
6. Verify the same profile, balance, vehicles, garage/location records and
   arrival placement. Save again and test the return trip.

The player sees a notice that this operation closes BeamNG. This does not
automatically relaunch the executable. Neither the native local map switch
nor the BeamMP hot resource-removal path is used for intentional travel.
The source profile's last good save is retained through RLS's normal save
rotation; a travel checkpoint is a native save, not an edited general.json.

A restart ticket lives at `settings/rls_careermp_pending_travel.json`.
Its source/destination, profile, endpoint and manifest must agree with the
latest committed save. The ticket is retired after destination activation
is acknowledged. If the destination is offline or the connection fails,
launch again or manually connect to that destination with the same profile.
If travel cannot commit, inspect the save error before attempting another
travel. Do not delete a ticket or edit a career save merely to force a
different map. For recovery, back up the profile and ticket, inspect the
latest valid save's general.json and inventory.json, and join the map that
the committed save actually specifies. A missing or corrupt ticket may
require manual recovery; it never changes the career save itself.

Expected log messages:
- Travel prepared: source -> destination
- Travel checkpoint committed: destination
- Travel checkpoint verified; exiting without hot mod cleanup
- Restart travel connecting to destination
- Restart travel arrived on destination

Not yet verified in game. This is a local-profile handoff, not a
server-authoritative location database, shared economy or distributed
transaction. Destination availability is not checked before committing;
seamless reconnect, exact arrival placement, all vehicle relationship cases,
multiplayer ledger consistency and simultaneous login protection remain
to be tested or implemented.


## v15 retained-resource shutdown experiment

The patched client no longer deletes multiplayer ZIPs from its exit hook,
extension-load hook, or normal server leave hook. Explicit Leave Server
still waits for RLS career stop, disconnects and returns through the native
endActiveGameMode continuation, but does not force a subsequent Lua reload.
A process-exit flag prevents normal mission-end from initiating another
leave workflow during native shutdown. RLS retains ownership of exit saving.

The standard launcher removes stale session ZIPs before launching a fresh
game process (PreGame/CheckMP, including when no_download is set). Local
repository mods are governed by the game's active-mod settings; disable
them separately if a BeamMP-only cold start is desired. No local repository
archives are removed by this change.

Same-process reconnect is intentionally blocked if session archives remain:
the stock launcher's resource sync can overwrite/rename a mounted ZIP even
when its contents match. Warm joining needs a launcher-side verified
name+SHA-256 manifest, retention of matching files without replacement,
and safe reconciliation of changed or extra resources before map load.
Until then, restart using the existing travel ticket path.

Test v15 by joining normally, saving manually, and closing the window.
Look for "Process exit: retaining mounted server resources" and
"Shutdown: skipping multiplayer ZIP deletion". Separately test Leave
Server returning to main menu without "Deleting all multiplayer mods"
or a forced Lua reload, then quit. The first target is a clean native
shutdown, not yet seamless travel. Neither exit nor leave is runtime-tested.


## Warm map transfer: launcher protocol groundwork

Run `python scripts/check_shared_resources_040.py` with both servers
stopped. It compares ZIP filenames, sizes and SHA-256 hashes in the West
and East Resources/Client folders; it does not copy or delete files.
Both servers must supply the same complete pool, including both map
expansions if needed. Differences must be reconciled by the operator.

Performance test BAT option 2 now prepares the launcher with the
verify-only protocol in addition to local archive reuse. The launcher
must be compiled separately. The protocol adds Hprobe / Hsupported:1
capability negotiation and H<address>:<port> for a warm request. It
checks the full authenticated destination JSON resource manifest
against the retained on-disk archives; mismatch, unsupported legacy
format and malformed manifests fail closed. Matching resources are not
downloaded, copied, renamed or linked. Hverified precedes the ordinary
L mod list and Done acknowledgement. The worker guard refuses new
connection requests until TCPGameServer returns.

This is deliberately not activated in v15 Lua. Remaining requirements:
stop old proxy and detached ping workers reliably; validate actual
mounted/active resources on the Lua side; handle capability, busy,
error and timeout responses; bypass loadServerMods only after both
checks pass; wait until the source map and career have stopped; use
the existing committed travel ticket and arrival acknowledgement for
same-process reconnect; keep restart recovery on failure. Test native
shutdown first. No launcher compilation or runtime validation has yet
been performed.


## v16 same-process map travel and local launcher build

The v15 and earlier procedures above are historical. For v16, intentional
travel saves a destination checkpoint, stops RLS, disconnects the source
server while retaining its mounted archives, and requests the destination
using the launcher's warm protocol. The RLS travel hook no longer
automatically quits the process. If the capability probe fails, travel is
blocked before the checkpoint. If a committed transfer fails, the ticket is
retained for manual restart recovery. This is experimental and not yet
validated in game.

### Build locally (Windows)

Requirements: Git, Python 3.11+, CMake, Visual Studio or Visual Studio Build
Tools with Desktop development with C++, an x64 MSVC toolset and Windows
SDK, and vcpkg with its CMake toolchain. The launcher manifest supplies
cpp-httplib, nlohmann-json, zlib, openssl and curl. Use Release and the
x64-windows-static triplet. No GitHub Actions run is required.

Close BeamNG and BeamMP Launcher. From the project root:

    git pull
    prepare_beammp_perf_test.bat

Select option 3 to install v16, then run the BAT again and select option 2.
Option 2 clones the experimental launcher source if needed, applies the
local reuse and warm-transfer patches, checks for the installed build tools,
and configures/builds the executable locally. It keeps the original installed
launcher untouched. Repeated builds reuse the CMake build directory.

If vcpkg is installed in a non-standard directory, set its root in CMD
before running option 2 (substitute your actual folder):

    set "VCPKG_ROOT=C:\vcpkg"
    prepare_beammp_perf_test.bat

CMake is detected on PATH or from the Visual Studio installation.
Use CMAKE_EXE to override its location, and CMAKE_GENERATOR to explicitly
select an installed generator if necessary. For Ninja, run from an x64
Visual Studio developer command prompt.

To build an already patched checkout directly:

    python scripts/build_beammp_launcher.py --vcpkg "C:\vcpkg"

The normal Visual Studio output is:

    built-beammp-perf\BeamMP-Launcher\build-windows\Release\BeamMP-Launcher.exe

Run this exact executable with --no-download, not the regular BeamMP
shortcut. The helper prints the actual path and command after a successful
build. To additionally enable the experimental local archive reuse:

    set "BEAMMP_REUSE_LOCAL_MODS=1"
    "built-beammp-perf\BeamMP-Launcher\build-windows\Release\BeamMP-Launcher.exe" --no-download

Rebuild/deploy the v16 RLS overlay to both servers and check that both
servers' resource pools are byte-identical before testing. Use a backed-up
disposable profile for the first warm transfer. Do not use an old executable
if the build fails; inspect the compiler output. The GitHub Actions build is
an optional alternative, not a dependency of the local workflow.
