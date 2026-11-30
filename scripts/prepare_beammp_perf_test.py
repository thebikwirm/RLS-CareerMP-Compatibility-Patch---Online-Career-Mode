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

def resolve_client_zip(source: Path) -> Path:
    """Accept a ZIP or a directory; identify the client by its Lua entries."""
    def is_client(path: Path) -> bool:
        try:
            with zipfile.ZipFile(path) as archive:
                return FILES <= set(archive.namelist())
        except (OSError, zipfile.BadZipFile):
            return False

    if source.is_file():
        if not is_client(source):
            raise RuntimeError(f"Not a BeamMP client ZIP: {source}")
        return source
    if not source.is_dir():
        raise RuntimeError(f"Path does not exist: {source}")
    matches = [p for p in source.rglob("*")
               if p.is_file() and p.suffix.lower() == ".zip" and is_client(p)]
    if not matches:
        raise RuntimeError(f"No ZIP containing both BeamMP Lua modules found in {source}. "
                           "Check the launcher installation or start BeamMP once.")
    if len(matches) != 1:
        raise RuntimeError("Multiple BeamMP client ZIPs found; specify the exact stock archive:\n"
                           + "\n".join(str(p) for p in matches))
    return matches[0]

def prepare(source: Path, out: Path) -> None:
    source = resolve_client_zip(source)
    print(f"Detected BeamMP client: {source.resolve()}", flush=True)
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
    print("No installed files were changed. Close BeamNG before replacing the original archive.")
    print(f"Install the generated ZIP under the EXACT original filename: {source.name}")
    print(f"Original destination: {source.resolve()}")
    print("Back up the stock ZIP outside mods; launcher updates may overwrite the test ZIP.")

def with_resources_ready_hook(built: Path) -> Path:
    """Upgrade existing experimental builds without reapplying upstream PRs."""
    import os
    manager_path = "lua/ge/extensions/MPModManager.lua"
    marker = 'extensions.hook("onCareerMP040ResourcesReady")'
    anchor = "        MPCoreNetwork.requestMap()"
    if not built.is_file():
        raise RuntimeError("Build the performance test ZIP before installing.")
    with zipfile.ZipFile(built) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Test ZIP failed CRC verification.")
        source = archive.read(manager_path).decode("utf-8")
        if marker in source:
            return built
        if ("stopDeferringModManagerState()" not in source or
                "alreadyLoaded" not in source or source.count(anchor) != 1):
            raise RuntimeError("Unexpected performance client layout; refusing hook injection.")
        source = source.replace(anchor, '''        -- CareerMP040: all mod activation/deactivation is complete.
        local ok, err = pcall(function()
            extensions.hook("onCareerMP040ResourcesReady")
        end)
        if not ok then log('E', 'CareerMP040', 'Resources-ready hook failed: '..tostring(err)) end
''' + anchor, 1)
        target = built.with_name(built.stem + "-resources-ready.zip")
        # Reuse our previous derived archive only if it is exactly the expected
        # upgrade of this build. Never overwrite an unrelated existing file.
        if target.exists():
            with zipfile.ZipFile(target) as previous:
                if (previous.namelist() == archive.namelist() and
                    previous.testzip() is None and
                    all(previous.read(n) == (source.encode("utf-8") if n == manager_path
                                             else archive.read(n)) for n in archive.namelist())):
                    return target
            raise RuntimeError(f"Stale derived archive: {target}. Move it aside before installing.")
        fd, temp_name = tempfile.mkstemp(prefix=".resources-ready-", suffix=".tmp", dir=built.parent)
        os.close(fd)
        temporary = Path(temp_name)
        try:
            with zipfile.ZipFile(temporary, "w") as output:
                for entry in archive.infolist():
                    output.writestr(entry, source.encode("utf-8") if entry.filename == manager_path
                                    else archive.read(entry))
            with zipfile.ZipFile(temporary) as check:
                if check.testzip() is not None or check.read(manager_path) != source.encode("utf-8"):
                    raise RuntimeError("Resources-ready ZIP verification failed.")
            # Exclusive creation: do not overwrite an existing derived archive.
            import shutil
            with target.open("xb") as out, temporary.open("rb") as inp:
                shutil.copyfileobj(inp, out)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"Prepared resource-ready client: {target}")
    return target

def install(source: Path, built: Path) -> None:
    """Install an already-built test ZIP, backing up the exact current client."""
    import hashlib
    import os
    import shutil
    import csv

    source = resolve_client_zip(source).resolve()
    built = built.resolve()
    if source == built or not built.is_file():
        raise RuntimeError("The separate built test ZIP must exist before installation.")
    if any(p.name.lower() == "mods" for p in built.parents):
        raise RuntimeError("Keep the build and backups outside the game's mods folder.")
    if os.name == "nt":
        rows = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"],
                                       text=True, errors="replace")
        if any(row and row[0].lower().startswith("beamng") and
               row[0].lower().endswith(".exe") for row in csv.reader(rows.splitlines())):
            raise RuntimeError("Close BeamNG (and its launcher) before installing.")

    def digest(path: Path) -> str:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    built = with_resources_ready_hook(built)
    before = digest(source)
    expected = digest(built)
    if before == expected:
        print(f"Already installed: {source}")
        return
    with zipfile.ZipFile(source) as stock, zipfile.ZipFile(built) as test:
        if test.testzip() is not None:
            raise RuntimeError("Built ZIP failed CRC verification.")
        names = set(stock.namelist())
        if (names != set(test.namelist()) or
                len(names) != len(stock.namelist()) or
                len(names) != len(test.namelist()) or not FILES <= names):
            raise RuntimeError("Client archive entries differ from the build; rebuild against this client.")
        for name in names - FILES:
            if stock.read(name) != test.read(name):
                raise RuntimeError(f"Stock version differs at {name}; rebuild before installation.")
        manager = test.read("lua/ge/extensions/MPModManager.lua")
        network = test.read("lua/ge/extensions/MPCoreNetwork.lua")
        if (b"alreadyLoaded" not in manager or
                b"startDeferringModManagerState" not in manager or
                b"updateUiTimer >= 0.016" not in network):
            raise RuntimeError("Test ZIP lacks the expected upstream performance changes.")
    backup_root = built.parent / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="stock-", dir=backup_root)) / source.name
    shutil.copy2(source, backup)
    if digest(backup) != before:
        raise RuntimeError("Backup verification failed; installed client unchanged.")
    print(f"Verified backup: {backup}", flush=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".beammp-perf-", suffix=".tmp", dir=source.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(built, tmp)
        if digest(tmp) != expected or digest(source) != before:
            raise RuntimeError("Archive changed during staging; installation cancelled.")
        os.replace(tmp, source)
        if digest(source) != expected:
            raise RuntimeError(f"Installed file verification failed. Restore from {backup}")
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Installed verified test ZIP: {source}")
    print(f"SHA-256: {expected}")
    print("To restore, close BeamNG and copy the backup over the installed ZIP.")
    print("Launch BeamMP with --no-download to retain the modified client.")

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
                   default=Path(r"D:\beamng stuff\current\mods"),
                   help="BeamMP client ZIP or folder to search recursively")
    p.add_argument("--output", type=Path,
                   default=Path("built-beammp-perf/BeamMP.zip"))
    p.add_argument("--launcher-source", action="store_true",
                   help="Clone the optional upstream launcher experiment instead")
    p.add_argument("--launcher-dir", type=Path,
                   default=Path("built-beammp-perf/BeamMP-Launcher"))
    p.add_argument("--install-existing", action="store_true",
                   help="Back up and install an existing verified test ZIP")
    a = p.parse_args()
    if a.launcher_source:
        launcher_source(a.launcher_dir)
    else:
        try:
            if a.install_existing:
                install(a.client_zip, a.output)
            else:
                prepare(a.client_zip, a.output)
        except (RuntimeError, OSError, zipfile.BadZipFile) as exc:
            p.exit(1, f"ERROR: {exc}\n")

if __name__ == "__main__":
    main()
