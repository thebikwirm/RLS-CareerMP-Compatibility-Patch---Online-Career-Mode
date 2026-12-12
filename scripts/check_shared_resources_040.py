"""Compare server resource pools; optionally share explicitly approved map ZIPs."""
from __future__ import annotations
import argparse
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

def manifest(root: Path) -> dict[str, tuple[str, int, str]]:
    folder = root / "Resources" / "Client"
    if not folder.is_dir():
        raise RuntimeError(f"Missing resource directory: {folder}")
    result = {}
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() != ".zip":
            continue
        if not path.is_file():
            raise RuntimeError(f"Not a regular ZIP file: {path}")
        name = path.name.lower()
        if name in result or name == "beammp.zip":
            raise RuntimeError(f"Duplicate or reserved client archive: {path}")
        print(f"Hashing {path.name} ({root.name})", flush=True)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result[name] = (path.name, path.stat().st_size, digest)
    return result

def differences(west, east):
    messages = []
    for name in sorted(west.keys() | east.keys()):
        if name not in west:
            messages.append(f"East only: {east[name][0]}")
        elif name not in east:
            messages.append(f"West only: {west[name][0]}")
        elif west[name][1:] != east[name][1:]:
            messages.append(f"Different bytes: {name}")
    return messages

# Map packages approved for initial-session preload. Do not infer map
# archives from arbitrary filenames or merge unrelated gameplay mods.
SHARED_MAP_ZIPS = frozenset({
    "rls_compatible_east_coast_usa_v5.4.zip",
    "rls_west_coast_info.zip",
})


def map_copy_plan(west, east, west_root, east_root):
    """Only missing approved map ZIPs may be copied; never replace files."""
    plan = []
    for name in sorted(west.keys() | east.keys()):
        if name in west and name in east:
            if west[name][1:] != east[name][1:]:
                raise RuntimeError(f"Different bytes: {name}; resolve manually before sharing maps.")
            continue
        if name not in SHARED_MAP_ZIPS:
            raise RuntimeError(f"Unapproved resource difference: {name}; resolve manually.")
        source_root, target_root, entry = (
            (west_root, east_root, west[name]) if name in west
            else (east_root, west_root, east[name])
        )
        plan.append((source_root / "Resources/Client" / entry[0],
                     target_root / "Resources/Client" / entry[0], entry))
    return plan


def verify_archive(path, entry):
    if path.stat().st_size != entry[1]:
        raise RuntimeError(f"Map archive size changed: {path}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != entry[2]:
            raise RuntimeError(f"Map archive bytes changed: {path}")


def share_maps(plan):
    # Stage and verify every copy before publishing any destination file.
    # Publish with no-overwrite semantics; the source archives remain intact.
    staged = []
    published = []
    try:
        for source, target, entry in plan:
            if target.exists() or target.is_symlink():
                raise RuntimeError(f"Destination already exists: {target}")
            fd, name = tempfile.mkstemp(prefix=".map-preload-", suffix=".tmp",
                                        dir=target.parent)
            os.close(fd)
            temp = Path(name)
            staged.append((temp, target))
            print(f"Staging shared map: {source.name} -> {target.parent}", flush=True)
            shutil.copyfile(source, temp)
            verify_archive(temp, entry)
        for temp, target in staged:
            # Same-directory link publishes the verified file exclusively.
            # On Windows a rename also fails rather than overwriting a file.
            if os.name == "nt":
                temp.rename(target)
            else:
                os.link(temp, target)
            published.append(target)
            print(f"Shared map installed: {target}", flush=True)
    except BaseException:
        for target in published:
            target.unlink()
        raise
    finally:
        for temp, _ in staged:
            temp.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--west", type=Path, default=Path(r"D:\beamng_server_west"))
    p.add_argument("--east", type=Path, default=Path(r"D:\beamng_server_east"))
    p.add_argument("--sync-map-resources", action="store_true",
                   help="Copy missing approved map ZIPs to both pools; stop servers first. Never overwrite.")
    args = p.parse_args()
    try:
        west, east = manifest(args.west), manifest(args.east)
        if not west or not east:
            raise RuntimeError("Empty resource pool; cannot verify RLS/CareerMP travel.")
        if args.sync_map_resources:
            if args.west.resolve() == args.east.resolve():
                raise RuntimeError("West and East must be different server roots.")
            plan = map_copy_plan(west, east, args.west, args.east)
            if plan:
                share_maps(plan)
                west, east = manifest(args.west), manifest(args.east)
            else:
                print("Map resources already shared.")
        mismatches = differences(west, east)
        if mismatches:
            print("\nRESOURCE POOLS DIFFER:")
            for line in mismatches:
                print("  " + line)
            print("Warm travel requires identical resource pools. Check mode does not change files.")
            try:
                plan = map_copy_plan(west, east, args.west, args.east)
                if plan:
                    print("Only approved map ZIPs are missing. Stop both servers and use Sync_Shared_Map_Resources.")
            except RuntimeError:
                pass
            return 1
        print(f"\nPASS: {len(west)} identical archives; {sum(v[1] for v in west.values()) / (1024**3):.2f} GiB per server.")
        return 0
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
