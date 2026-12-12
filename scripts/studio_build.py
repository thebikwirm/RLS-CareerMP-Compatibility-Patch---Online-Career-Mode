"""Non-interactive project build entry points for Visual Studio/CMake.

Existing builders and deployment checks remain authoritative. IDE targets
must be explicit about modifying the live game/server installations.
"""
from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "built-040-rls281"
PERF = ROOT / "built-beammp-perf"
LAUNCHER = PERF / "BeamMP-Launcher"
BASE_CLIENT = PERF / "BeamMP.zip"
RLS_NAME = "rls_career_overhaul_v2.8.1.zip"
WEST = Path("D:/beamng_server_west")
EAST = Path("D:/beamng_server_east")


def run(script, *args):
    command = [sys.executable, str(ROOT / "scripts" / script), *map(str, args)]
    print("\n> " + subprocess.list2cmdline(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def processes():
    result = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"],
                                     text=True, errors="replace")
    return [row[0].lower() for row in csv.reader(result.splitlines()) if row]


def require_stopped(*, servers=False, game=False):
    if os.name != "nt":
        raise RuntimeError("Live installation targets require Windows.")
    active = processes()
    blocked = [name for name in active if
               (servers and name.startswith(("beammp-server", "beammp_server"))) or
               (game and (name.startswith("beamng") or name.startswith("beammp-launcher")))]
    if blocked:
        raise RuntimeError("Close the following processes before updating: " + ", ".join(blocked))


def first_file(*paths):
    return next((p for p in paths if p.is_file()), None)


def snapshot(source, target):
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(fd)
    temp = Path(name)
    try:
        shutil.copy2(source, temp)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def build_patches():
    BUILD.mkdir(parents=True, exist_ok=True)
    rls = first_file(ROOT / "Resources/Client" / RLS_NAME, ROOT / RLS_NAME,
                     BUILD / RLS_NAME, BUILD / "original" / RLS_NAME)
    if rls is None:
        source = WEST / "Resources/Client" / RLS_NAME
        if not source.is_file():
            raise RuntimeError("Missing pristine RLS 2.8.1 ZIP. Place it in Resources/Client.")
        require_stopped(servers=True)
        rls = snapshot(source, BUILD / "original" / RLS_NAME)
        print(f"Preserved original RLS candidate: {rls}. Builder must validate it.")
    client = first_file(ROOT / "Resources/Client/CareerMP.zip", ROOT / "CareerMP.zip",
                        BUILD / "CareerMP.zip")
    server = first_file(ROOT / "Resources/Server/CareerMP/careerMP.lua",
                        ROOT / "careerMP.lua", BUILD / "careerMP.lua",
                        ROOT / "upstream/CareerMP-0.39/Resources/Server/CareerMP/careerMP.lua",
                        BUILD / "careerMP_upstream.lua")
    if client is None or server is None:
        raise RuntimeError("Missing original CareerMP client ZIP or server Lua; restore source inputs under Resources.")
    run("check_careermp_040.py", client)
    run("verify_careermp_040_server.py", server)
    run("build_release_040.py", "--rls-original", rls, "--careermp-client", client,
        "--careermp-server", server, "--output", BUILD, "--resources-root",
        ROOT / "Resources", "--experimental")


def deploy():
    require_stopped(servers=True, game=True)
    build_patches()
    run("deploy_multiserver_040.py", "--build-root", BUILD, "--address",
        os.environ.get("CAREERMP_SERVER_ADDRESS", "127.0.0.1"))


def build_client(client_zip):
    # Preserve the separate base performance archive; never reapply PRs
    # to an already patched installed client.
    from prepare_beammp_perf_test import with_resources_ready_hook, verify_retention_client
    if not BASE_CLIENT.is_file():
        require_stopped(game=True)
        run("prepare_beammp_perf_test.py", "--client-zip", client_zip, "--output", BASE_CLIENT)
    built = with_resources_ready_hook(BASE_CLIENT)
    verify_retention_client(built)
    print(f"Prepared client: {built}")


def install_client(client_zip):
    require_stopped(game=True)
    build_client(client_zip)
    run("prepare_beammp_perf_test.py", "--client-zip", client_zip, "--output",
        BASE_CLIENT, "--install-existing")


def build_launcher():
    if not (LAUNCHER / "src/Network/Resources.cpp").is_file():
        run("prepare_beammp_perf_test.py", "--launcher-source", "--launcher-dir", LAUNCHER)
    resources = LAUNCHER / "src/Network/Resources.cpp"
    if "// CareerMP040 local session hardlink reuse" not in resources.read_text(encoding="utf-8"):
        run("patch_beammp_launcher_local_reuse.py", LAUNCHER, "--apply")
    run("patch_beammp_launcher_warm_join.py", LAUNCHER, "--apply")
    run("build_beammp_launcher.py", "--source", LAUNCHER)


def launch(client_zip):
    require_stopped(game=True)
    from prepare_beammp_perf_test import verify_retention_client
    verify_retention_client(client_zip)
    candidates = [LAUNCHER / "build-windows/Release/BeamMP-Launcher.exe",
                  LAUNCHER / "build-windows/BeamMP-Launcher.exe"]
    exe = first_file(*candidates)
    if exe is None:
        raise RuntimeError("Build the experimental launcher first.")
    # Use the executable from the current build, never the stock shortcut.
    print(f"Starting {exe} --no-download", flush=True)
    subprocess.Popen([str(exe), "--no-download"], cwd=exe.parent,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


CLIENT = Path("D:/beamng stuff/current/mods/multiplayer/BeamMP.zip")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("build-patches", "deploy", "build-client", "install-client",
                   "build-launcher", "check-pools", "sync-map-resources", "audit-mods", "check-map-info",
                   "install-map-info", "update-all", "launch", "test"))
    p.add_argument("--client-zip", type=Path, default=Path(os.environ.get("CAREERMP_CLIENT_ZIP", str(CLIENT))))
    p.add_argument("--map-info", type=Path, default=Path(os.environ.get("CAREERMP_MAP_INFO", str(ROOT / "rls-map-info.json"))))
    a = p.parse_args()
    try:
        if a.action == "build-patches":
            build_patches()
        elif a.action == "deploy":
            deploy()
        elif a.action == "build-client":
            build_client(a.client_zip)
        elif a.action == "install-client":
            install_client(a.client_zip)
        elif a.action == "build-launcher":
            build_launcher()
        elif a.action == "check-pools":
            require_stopped(servers=True)
            run("check_shared_resources_040.py", "--west", WEST, "--east", EAST)
        elif a.action == "sync-map-resources":
            require_stopped(servers=True, game=True)
            run("check_shared_resources_040.py", "--west", WEST, "--east", EAST,
                "--sync-map-resources")
        elif a.action == "audit-mods":
            for name, server in (("west", WEST), ("east", EAST)):
                run("audit_beammp_duplicate_mods.py", "--server-root", server,
                    "--client-mods", a.client_zip.parent.parent, "--output",
                    PERF / f"duplicate-mods-{name}.csv")
        elif a.action in ("check-map-info", "install-map-info"):
            install = a.action == "install-map-info"
            if install:
                require_stopped(servers=True, game=True)
            run("split_rls_west_coast_map.py", "--server-root", WEST, "--info-json",
                a.map_info, *(["--install"] if install else []))
        elif a.action == "update-all":
            require_stopped(servers=True, game=True)
            build_launcher()
            build_client(a.client_zip)
            deploy()
            install_client(a.client_zip)
            print("Updates complete. Check shared resource pools before warm travel.")
        elif a.action == "launch":
            launch(a.client_zip)
        elif a.action == "test":
            subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                           cwd=ROOT, check=True)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        p.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
