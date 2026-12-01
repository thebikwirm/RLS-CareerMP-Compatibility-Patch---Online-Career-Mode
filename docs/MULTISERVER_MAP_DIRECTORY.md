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

This is directory discovery only. It does not prove a destination is
online, start another BeamMP instance, change its Map or Port, connect
automatically, transfer saves/vehicles, or synchronize the economy.
The safe departure and transfer protocol must be tested and implemented
before enabling automatic map travel.
