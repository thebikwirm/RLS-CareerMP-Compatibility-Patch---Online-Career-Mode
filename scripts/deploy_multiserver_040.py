"""Deploy the shared CareerMP build to West and East without mixing map data."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOTS = (("West Coast", Path("D:/beamng_server_west")),
         ("East Coast", Path("D:/beamng_server_east")))
DIRECTORY = Path("Resources/Server/CareerMP/config/mapServers.json")

def read_instance(name: str, root: Path, address: str) -> tuple[str, dict]:
    config = root / "ServerConfig.toml"
    if not config.is_file():
        raise RuntimeError(f"Missing {config}")
    with config.open("rb") as stream:
        general = tomllib.load(stream).get("General", {})
    level = re.fullmatch(r"/?levels/([A-Za-z0-9_-]+)/info\.json", str(general.get("Map", "")))
    port = general.get("Port")
    if not level or type(port) is not int or not 1 <= port <= 65535:
        raise RuntimeError(f"Configure a valid General.Map and General.Port in {config}")
    if not (root / "Resources/Client/rls_career_overhaul_v2.8.1.zip").is_file():
        raise RuntimeError(f"Full RLS 2.8.1 archive missing from {root}")
    return level.group(1), {"name": name, "address": address, "port": port, "enabled": True}

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build-root", type=Path, required=True)
    p.add_argument("--address", default="127.0.0.1", help="Client-reachable host for both local server instances")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", args.address):
        p.error("Use an IPv4 address or hostname, without a port")
    instances = [(root.resolve(), *read_instance(name, root.resolve(), args.address)) for name, root in ROOTS]
    maps = {level: endpoint for _, level, endpoint in instances}
    if len(maps) != 2:
        p.error("Both servers declare the same map; correct ServerConfig.toml")
    if len({entry["port"] for entry in maps.values()}) != 2:
        p.error("Both servers use the same port; configure distinct ports in ServerConfig.toml")
    print("Map directory:", json.dumps(maps, indent=2), flush=True)
    deploy = Path(__file__).with_name("deploy_server_040.py")
    with tempfile.TemporaryDirectory(prefix="careermp-map-directories-") as temp:
        commands = []
        for i, (root, level, _) in enumerate(instances):
            template = {"version": 1, "enabled": True, "currentMap": level, "maps": maps}
            target = root / DIRECTORY
            if target.exists():
                try:
                    existing = json.loads(target.read_text(encoding="utf-8-sig"))
                    if existing != template:
                        print(f"NOTE: preserving {target}; review its enabled, currentMap, maps and addresses before testing.", flush=True)
                except (ValueError, OSError):
                    print(f"WARNING: existing config unreadable: {target}; repair manually.", flush=True)
            initial = Path(temp) / f"mapServers-{i}.json"
            initial.write_text(json.dumps(template, indent=4) + "\n", encoding="utf-8")
            commands.append([sys.executable, str(deploy), "--server-root", str(root),
                             "--build-root", str(args.build_root.resolve()), "--patch-rls",
                             "--map-directory-template", str(initial),
                             "--previous-server-root", "D:/beamng_server"])
        # Both preflights must succeed before either live installation starts.
        for command in commands:
            subprocess.run(command + ["--dry-run"], check=True)
        if args.dry_run:
            return
        installed = []
        for command, (root, _, _) in zip(commands, instances):
            try:
                subprocess.run(command, check=True)
                installed.append(str(root))
            except subprocess.CalledProcessError as exc:
                raise RuntimeError(f"Deployment failed for {root}. Successfully updated earlier instances: {installed}. Each instance has its own rollback; resolve failure before starting either server.") from exc
        print("Both server deployments completed. Keep each server's own ServerConfig.toml, map resources and saves.", flush=True)

if __name__ == "__main__":
    main()
