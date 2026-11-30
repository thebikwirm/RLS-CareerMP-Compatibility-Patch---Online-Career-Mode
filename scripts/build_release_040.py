"""Build **experimental only** BeamNG 0.40 / RLS 2.8 CareerMP artifacts.

Do not replace vanilla RLS/BeamMP files, and do not ship without the explicit
--experimental flag. Not validated against BeamNG 0.40 runtime.
"""
from __future__ import annotations
import argparse
import shutil
import hashlib
import json
import zipfile
import re
from pathlib import Path
from build_release import read_careermp_entries
from zip_utils import write_zip
from rls_280_careermp import patch_rls_280_multiplayer
from rls_280_vehicle_safety import patch_overhaul_mp_vehicle_safety
from rls_280_start_diagnostics import patch_start_diagnostics
from rls_280_profile_diagnostics import patch_rls_profile_diagnostics
from rls_280_delivery_poi import patch_delivery_poi
from rls_280_ui_loading import patch_ui_loading
from rls_280_phone_marketplace import patch_phone_marketplace
from rls_280_careermp_phone import patch_careermp_phone
from rls_280_careermp_save import patch_pause_save
from careermp_040_paint import patch_legacy_paint
from careermp_040 import stage_careermp_040, patch_careermp_040_overhaul_adapter, verify_rls_280_mode
from careermp_040_handshake import patch_client_handshake
from careermp_040_profiles import patch_careermp_overhaul_profiles
from careermp_040_enabler import patch_overhaul_activation_flow
from careermp_040_payments import patch_overhaul_payments
from careermp_040_runtime import patch_overhaul_only_runtime
from careermp_040_server import patch_server

RLS_NAME = "rls_career_overhaul_v2.8.1.zip"
BASE_RLS = re.compile(r"^rls_career_overhaul_v\d.*\.zip$", re.I)
PHONE_FILES = {"gameplay/overhaul/phone/apps/careermp-online.json",
               "ui/ui-vue/mods/careermp/phone/CareerMPHome.vue"}

def read_rls_source(path: Path) -> dict[str, bytes]:
    # Only load the Lua sources and two generated phone paths. The full
    # distribution can be large; its assets stay in the original ZIP.
    if path.name.lower() != RLS_NAME.lower():
        raise RuntimeError("Expected original RLS 2.8.1 archive: " + RLS_NAME)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise RuntimeError("Duplicate entries in RLS source")
        entries = {n: archive.read(n) for n in names
                   if n.startswith("lua/") and n.endswith(".lua") or n in PHONE_FILES}
    if any(b"CareerMP040" in data for data in entries.values()) or PHONE_FILES.intersection(entries):
        raise RuntimeError("RLS source already contains CareerMP patches. Restore a pristine 2.8.1 ZIP.")
    return entries

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rls-original", type=Path, required=True, help="Original RLS v2.8.1 ZIP")
    parser.add_argument("--careermp-client", type=Path, required=True, help="CareerMP 0.39 client ZIP (port source)")
    parser.add_argument("--careermp-server", type=Path, required=True, help="CareerMP 0.39 server careerMP.lua")
    parser.add_argument("--output", type=Path, default=Path("built-040-rls281"))
    parser.add_argument("--resources-root", type=Path, help="Original Resources folder, staged without modifying originals")
    parser.add_argument("--experimental", action="store_true")
    args = parser.parse_args()
    if not args.experimental:
        parser.error("0.40 integration is untested: --experimental is required; no production build supported")
    for file in (args.rls_original, args.careermp_client, args.careermp_server):
        if not file.is_file():
            parser.error(f"Missing input: {file}")
    rls = read_rls_source(args.rls_original)
    original_rls = dict(rls)
    client = read_careermp_entries(args.careermp_client)
    verify_rls_280_mode(rls)
    patch_rls_280_multiplayer(rls)
    patch_overhaul_mp_vehicle_safety(rls)
    patch_start_diagnostics(rls)
    patch_rls_profile_diagnostics(rls)
    patch_delivery_poi(rls)
    patch_ui_loading(rls)
    patch_phone_marketplace(rls)
    patch_careermp_phone(rls)
    patch_pause_save(rls)
    stage_careermp_040(client)
    patch_careermp_040_overhaul_adapter(client)
    patch_careermp_overhaul_profiles(client)
    patch_overhaul_activation_flow(client)
    patch_overhaul_payments(client, rls)
    patch_overhaul_only_runtime(client)
    patch_legacy_paint(client)
    patch_client_handshake(client)
    server = patch_server(args.careermp_server.read_text(encoding="utf-8-sig"))
    assert "careerModeHello" in server and "careerModeReady" in server
    args.output.mkdir(parents=True, exist_ok=True)
    if args.resources_root:
        if not (args.resources_root / "Client").is_dir() or not (args.resources_root / "Server").is_dir():
            parser.error("--resources-root must contain Client and Server")
        staged = args.output / "Resources"
        if staged.resolve() == args.resources_root.resolve() or args.resources_root.resolve() in staged.resolve().parents:
            parser.error("Output must not be inside original Resources")
        shutil.copytree(args.resources_root, staged, dirs_exist_ok=True,
                        ignore=lambda directory, names: [n for n in names if BASE_RLS.fullmatch(n)])
        write_zip(staged / "Client" / "CareerMP.zip", client, engine="python")
        target = staged / "Server" / "CareerMP" / "careerMP.lua"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(server, encoding="utf-8")
        # Never stage a base RLS ZIP, including stale files from older builds.
        for candidate in (staged / "Client").rglob("*.zip"):
            if BASE_RLS.fullmatch(candidate.name):
                candidate.unlink()
    changed_rls = {name: data for name, data in rls.items() if original_rls.get(name) != data}
    if not changed_rls:
        raise RuntimeError("No RLS source changes found; patch output would be empty")
    overlay = args.output / "RLS-OVERLAY-ONLY"
    if overlay.is_symlink():
        raise RuntimeError("Refusing symlink overlay directory")
    if overlay.exists():
        shutil.rmtree(overlay)
    for name, data in changed_rls.items():
        target = overlay / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    write_zip(args.output / "rls_2.8.1_careermp_040_PATCH_ONLY.zip", changed_rls, engine="python")
    manifest = {"rls_archive": RLS_NAME, "files": {
        name: {"original_sha256": hashlib.sha256(original_rls[name]).hexdigest() if name in original_rls else None,
               "patched_sha256": hashlib.sha256(data).hexdigest()}
        for name, data in changed_rls.items()}}
    (args.output / "rls-overlay-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    write_zip(args.output / "careermp_040_rls281_EXPERIMENTAL.zip", client, engine="python")
    (args.output / "careerMP_040_EXPERIMENTAL.lua").write_text(server, encoding="utf-8")
    print("Created staged Resources and RLS patch-only overlay; no originals were modified.")
    print("DO NOT install RLS patch-only ZIP as if it were a complete RLS mod.")

if __name__ == "__main__":
    main()
