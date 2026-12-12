"""Read-only comparison of the two BeamMP server resource pools."""
from __future__ import annotations
import argparse
import hashlib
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

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--west", type=Path, default=Path(r"D:\beamng_server_west"))
    p.add_argument("--east", type=Path, default=Path(r"D:\beamng_server_east"))
    args = p.parse_args()
    try:
        west, east = manifest(args.west), manifest(args.east)
        if not west or not east:
            raise RuntimeError("Empty resource pool; cannot verify RLS/CareerMP travel.")
        mismatches = differences(west, east)
        if mismatches:
            print("\nRESOURCE POOLS DIFFER:")
            for line in mismatches:
                print("  " + line)
            print("Warm travel requires identical resource pools. No files changed.")
            return 1
        print(f"\nPASS: {len(west)} identical archives; {sum(v[1] for v in west.values()) / (1024**3):.2f} GiB per server.")
        return 0
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
