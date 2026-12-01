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

If the saved map differs, the patched BeamMP client leaves the wrong server
without starting the career, ends the game mode, cleans resources and reloads
Lua. It then connects once to the configured destination with the ordinary
mod security prompt still enabled. On arrival the same selected profile and
saved map must match; automatic redirect loops are refused.

Use the same serverSaveName (if using server-selected profiles) on every
participating server, or select the same existing local profile on the client.
Do not create separate East and West career profiles for the same character.
Keep the map directory consistent across servers and use reachable endpoints.
If the saved map is missing/disabled, the patched client is absent, or the
destination disagrees, career activation is blocked rather than writing a
new save. Manual connection remains possible.

After git pull, build.bat updates both servers, and
prepare_beammp_perf_test.bat option 3 installs the required v7 client.
Test first with a disposable profile: save on West, leave safely, join East,
check it redirects to West and loads the exact same profile; then test in
the other direction once a valid East save exists. A clean Lua reload and
successful destination handshake are required. In-game testing is pending.

This does not yet implement intentional RLS map travel, destination
availability checks, vehicle transfer, a server-authoritative location
database, or shared economy synchronization. Saved-map admission is
client-side and intended for ordinary players on trusted servers, not an
anti-cheat or account-wide authority.
