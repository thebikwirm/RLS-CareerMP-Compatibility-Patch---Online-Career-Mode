"""Prepare a separate BeamMP test ZIP with upstream loading-performance PRs.
Fetches the exact reviewed commits, applies their diffs to the installed client
ZIP, and leaves the installed ZIP and server untouched. Requires Git and Python.
"""
from __future__ import annotations
import argparse
import subprocess
import tempfile
import zipfile
from pathlib import Path

UPSTREAM = "https://github.com/BeamMP/BeamMP.git"
PRS = (
    (1026, "7d9e4327df374e2f0f693d25c70a4a74fbe97d4a"),
    (1027, "b0fa99158d9c118565be8991d33f22869052571d"),
    (1028, "8e9d735624fe37cdeeb21338fd66143a7638bc08"),
)
FILES = {"lua/ge/extensions/MPModManager.lua",
         "lua/ge/extensions/MPCoreNetwork.lua"}
LAUNCHER = "https://github.com/awagoner2019/BeamMP-Launcher.git"

def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])

def prepare(source: Path, out: Path) -> None:
    if source.resolve() == out.resolve() or out.exists():
        raise RuntimeError("Output must be a new ZIP; existing files are not overwritten.")
    with tempfile.TemporaryDirectory(prefix="beammp-perf-") as tmp:
        root = Path(tmp)
        fetch = root / "upstream"
        fetch.mkdir()
        git(fetch, "init", "--quiet")
        work = root / "client"
        work.mkdir()
        git(work, "init", "--quiet")
        with zipfile.ZipFile(source) as original:
            if len(original.namelist()) != len(set(original.namelist())):
                raise RuntimeError("Input ZIP contains duplicate entries.")
            for name in FILES:
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                data = original.read(name)
                path.write_bytes(data.replace(b"\r\n", b"\n"))
            for number, sha in PRS:
                print(f"Fetching PR #{number} ({sha[:12]})", flush=True)
                git(fetch, "fetch", "--quiet", "--no-tags", "--depth=2", UPSTREAM,
                    f"refs/pull/{number}/head")
                git(fetch, "cat-file", "-e", sha + "^{commit}")
                if git(fetch, "rev-parse", "FETCH_HEAD").decode().strip() != sha:
                    raise RuntimeError(f"PR #{number} changed; refusing unreviewed revision")
                changed = set(git(fetch, "diff-tree", "--no-commit-id", "--name-only",
                                  "-r", sha).decode().splitlines())
                if not changed or not changed <= FILES:
                    raise RuntimeError(f"Unexpected files changed in PR #{number}: {changed}")
                patch = root / f"pr-{number}.patch"
                patch.write_bytes(git(fetch, "show", "--format=", "--no-ext-diff",
                                      "--binary", sha))
                git(work, "apply", "--check", str(patch))
                git(work, "apply", str(patch))
                print(f"Applied PR #{number}", flush=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            staged = root / "BeamMP.zip"
            with zipfile.ZipFile(staged, "w") as archive:
                for entry in original.infolist():
                    data = ((work / entry.filename).read_bytes()
                            if entry.filename in FILES else original.read(entry))
                    archive.writestr(entry, data)
            with zipfile.ZipFile(staged) as check:
                if check.testzip():
                    raise RuntimeError("Output ZIP failed CRC validation.")
                for name in FILES:
                    if check.read(name) != (work / name).read_bytes():
                        raise RuntimeError(f"Output verification failed for {name}")
            import shutil
            with out.open("xb") as target, staged.open("rb") as stream:
                shutil.copyfileobj(stream, target)
    print(f"Test ZIP: {out.resolve()}")
    print("No installed files were changed. Close the game before replacing BeamMP.zip.")
    print("Back up the stock ZIP outside mods; launcher updates may overwrite the test ZIP.")

def launcher_source(out: Path) -> None:
    if out.exists():
        raise RuntimeError("Launcher checkout already exists; not overwriting.")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(["git", "clone", "--branch", "faster-cached-mod-sync",
                           "--single-branch", "--recurse-submodules", LAUNCHER, str(out)])
    sha = git(out, "rev-parse", "HEAD").decode().strip()
    print(f"Launcher source: {out.resolve()}")
    print(f"Launcher revision: {sha}")
    print("Source only: review and compile separately before using it.")

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--client-zip", type=Path,
                   default=Path(r"D:\beamng stuff\current\mods\BeamMP.zip"))
    p.add_argument("--output", type=Path,
                   default=Path("built-beammp-perf/BeamMP.zip"))
    p.add_argument("--launcher-source", action="store_true",
                   help="Clone the optional upstream launcher experiment instead")
    p.add_argument("--launcher-dir", type=Path,
                   default=Path("built-beammp-perf/BeamMP-Launcher"))
    a = p.parse_args()
    if a.launcher_source:
        launcher_source(a.launcher_dir)
    else:
        prepare(a.client_zip, a.output)

if __name__ == "__main__":
    main()
